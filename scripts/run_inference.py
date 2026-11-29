"""Production inference runner (protocol proposal docs/12, v1.1). One model per process; resumable; append-only attempt ledger.

Declared recovery policy (fixed before any production run):
  - A job = (lecture, slide, model, task). Its final record is written atomically (tmp file + os.replace) to
    generations/<model>/L<lec>_S<slide>_<task>.json and its SHA-256 is written to the ledger in an `end` event.
  - On (re)start: jobs with a verified `end` are skipped. A `start` without `end` = an INTERRUPTED attempt; it is logged
    (`interrupted_detected`) and the job is re-run as the next attempt number. Outputs written but not ledgered
    (crash between rename and ledger write) are accepted only if their attempt_id matches the open `start` (`recovered_on_resume`).
  - No automatic retry of completed attempts (greedy decoding is deterministic, so a retry reproduces the result); generation
    errors are final records. Any later retry must be a separate, declared experiment.
  - First-attempt and resumed-attempt outcomes are reported separately (attempt_number in every record).

Usage: CUDA_VISIBLE_DEVICES=... python -I scripts/run_inference.py --model M --exp-id E --lectures 12 [--stop-after N]
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
import pilot_infer as P  # noqa: E402  (model runners, preprocessing, decoding config shared with the pilot)
import torch  # noqa: E402
import transformers  # noqa: E402
from PIL import Image  # noqa: E402
from transformers import LogitsProcessorList  # noqa: E402
from slidechain_rev.parser_v2 import PARSER_VERSION, parse_answer  # noqa: E402

RUNNER_VERSION = "run-inference-1.0.0"
TASKS = ("concepts", "triples")


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def git_state():
    try:
        head = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
        dirty = bool(subprocess.check_output(["git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no"], text=True).strip())
        return {"commit": head, "dirty_tracked_files": dirty}
    except Exception as e:
        return {"error": str(e)}


class Ledger:
    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.events = [json.loads(l) for l in open(path)] if os.path.exists(path) else []

    def append(self, ev):
        ev = {"utc": utc(), **ev}
        with open(self.path, "a") as f:
            f.write(json.dumps(ev, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self.events.append(ev)

    def state(self, job):
        evs = [e for e in self.events if e.get("job") == job]
        starts = [e for e in evs if e["event"] == "start"]
        ends = {e["attempt_id"]: e for e in evs if e["event"] in ("end", "recovered_on_resume")}
        handled = {e["attempt_id"] for e in evs if e["event"] == "interrupted_detected"}
        open_starts = [s for s in starts if s["attempt_id"] not in ends and s["attempt_id"] not in handled]
        return starts, ends, open_starts


def jobs_for(lectures):
    out = []
    for lec in lectures:
        d = os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Images")
        slides = sorted(int(m.group(1)) for f in os.listdir(d) if (m := re.match(r"^Slide(\d+)\.jpe?g$", f, re.I)))
        for s in slides:
            for t in TASKS:
                out.append((lec, s, t))
    return out


def file_sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run_job(runner, spec, ck, model, lec, slide, task, mnt, n_gpus):
    img_p = os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Images", f"Slide{slide}.JPG")
    txt_p = os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Texts", f"Slide{slide}.txt")
    transcript = open(txt_p, encoding="utf-8").read().strip()
    image = Image.open(img_p).convert("RGB")
    user = spec["tasks"][task].replace("<<SLIDE_TEXT>>", transcript)
    rec = {"model": model, "revision": ck["revision"], "lecture": lec, "slide": slide, "task": task,
           "image_sha256": P.sha256_file(img_p), "image_size": list(image.size), "transcript_sha256": P.sha256_file(txt_p),
           "max_new_tokens": mnt}
    try:
        tp = time.perf_counter()
        rendered, enc, pv, prep, eos = runner.render(spec["system"], user, image)
        prep_s = time.perf_counter() - tp
        torch.manual_seed(P.SEED)
        torch.cuda.manual_seed_all(P.SEED)
        for i in range(n_gpus):
            torch.cuda.reset_peak_memory_stats(i)
        fc = P.FiniteCheck()
        torch.cuda.synchronize()
        tg = time.perf_counter()
        with torch.inference_mode():
            gen = runner.generate(enc, pv, eos, P.gen_kwargs(mnt), LogitsProcessorList([fc])).cpu()
        torch.cuda.synchronize()
        gen_s = time.perf_counter() - tg
        ids = gen.tolist()
        if len(ids) > mnt:
            raise RuntimeError("generated ids exceed max_new_tokens; answer/input separation failed")
        first_eos = next((i for i, t in enumerate(ids) if t in eos), None)
        answer_ids = ids if first_eos is None else ids[:first_eos + 1]
        stop = "eos" if first_eos is not None else ("length" if len(ids) >= mnt else "other")
        answer = runner.decode(answer_ids, special=False)
        objs = re.findall(r"\{[^{}]*\}", answer)
        rec.update({
            "rendered_prompt": rendered, "preprocessing": prep, "input_token_count": int(enc.input_ids.shape[1]),
            "input_ids_sha256": P.sha256_bytes(json.dumps(enc.input_ids[0].tolist()).encode()),
            "generated_token_count": len(answer_ids), "generated_ids": answer_ids,
            "generated_ids_sha256": P.sha256_bytes(json.dumps(answer_ids).encode()), "stop_reason": stop, "eos_token_ids": eos,
            "raw_generated_text_with_special": runner.decode(answer_ids, special=True), "answer_text": answer,
            "answer_sha256": P.sha256_bytes(answer.encode()), "nonfinite_logit_steps": fc.nonfinite_steps, "decode_steps": fc.steps,
            "preprocess_seconds": round(prep_s, 3), "generate_seconds": round(gen_s, 3),
            "peak_mem_gib_per_gpu": [round(torch.cuda.max_memory_allocated(i) / 2**30, 2) for i in range(n_gpus)],
            "generation_status": "completed_eos" if stop == "eos" else ("hit_token_limit" if stop == "length" else "other_stop"),
            "diag_flat_objects": len(objs), "diag_max_repeat": max((objs.count(o) for o in set(objs)), default=0),
        })
        rec["parse"] = parse_answer(answer, task, transcript, hit_token_limit=(stop == "length"))
    except torch.cuda.OutOfMemoryError as e:
        rec.update({"generation_status": "generation_error", "error_class": "cuda_oom", "error": str(e)[:1500]})
        torch.cuda.empty_cache()
    except Exception as e:
        rec.update({"generation_status": "generation_error", "error_class": type(e).__name__, "error": f"{type(e).__name__}: {e}"[:1500]})
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--exp-id", required=True)
    ap.add_argument("--lectures", type=int, nargs="+", required=True)
    ap.add_argument("--prompt-spec", default=os.path.join(ROOT, "configs/prompt_spec_v1_1.json"))
    ap.add_argument("--max-new-tokens", type=int, default=1536)
    ap.add_argument("--tasks", nargs="+", default=list(TASKS))
    ap.add_argument("--slides", type=int, nargs="*", help="optional subset of slide numbers (tests only)")
    ap.add_argument("--stop-after", type=int, default=0, help="exit after N completed jobs (interruption tests)")
    a = ap.parse_args()

    out = os.path.join(ROOT, "results/runs", a.exp_id)
    msafe = a.model.replace("/", "__")
    gdir = os.path.join(out, "generations", msafe)
    os.makedirs(gdir, exist_ok=True)
    ledger = Ledger(os.path.join(out, "ledger", msafe + ".jsonl"))
    ck = json.load(open(os.path.join(ROOT, "data_manifests/pilot_checkpoints.json")))["models"][a.model]
    spec = json.load(open(a.prompt_spec))
    jobs = [j for j in jobs_for(a.lectures) if j[2] in a.tasks and (not a.slides or j[1] in a.slides)]

    # Resolve resume state before loading the model.
    todo = []
    for lec, s, t in jobs:
        job = f"L{lec}_S{s}_{t}"
        path = os.path.join(gdir, job + ".json")
        starts, ends, open_starts = ledger.state(job)
        done = [e for e in ends.values() if os.path.exists(path) and file_sha(path) == e.get("output_sha256")]
        if done:
            continue
        for st in open_starts:
            rec_ok = False
            if os.path.exists(path):
                try:
                    rec_ok = json.load(open(path)).get("attempt_id") == st["attempt_id"]
                except ValueError:
                    rec_ok = False
            if rec_ok:
                ledger.append({"event": "recovered_on_resume", "job": job, "attempt_id": st["attempt_id"], "output_sha256": file_sha(path)})
            else:
                ledger.append({"event": "interrupted_detected", "job": job, "attempt_id": st["attempt_id"]})
        if not [e for e in ledger.state(job)[1].values() if os.path.exists(path) and file_sha(path) == e.get("output_sha256")]:
            todo.append((lec, s, t, len(starts) + 1, [x["attempt_id"] for x in starts]))
    print(f"{a.model}: {len(jobs)} jobs, {len(jobs) - len(todo)} already complete, {len(todo)} to run", flush=True)
    if not todo:
        return

    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    n_gpus = torch.cuda.device_count()
    t0 = time.perf_counter()
    runner = P.InternVLRunner(ck["snapshot_path"], n_gpus) if "InternVL" in a.model else P.HFRunner(a.model, ck["snapshot_path"])
    session = {"session_id": uuid.uuid4().hex, "runner_version": RUNNER_VERSION, "parser_version": PARSER_VERSION,
               "git": git_state(), "model": a.model, "revision": ck["revision"], "snapshot_path": ck["snapshot_path"],
               "config_files_sha256": {k: v["sha256"] for k, v in ck["files"].items() if not k.endswith(".safetensors")},
               "weights_sha256": {k: v["sha256"] for k, v in ck["files"].items() if k.endswith(".safetensors")},
               "prompt_spec": os.path.relpath(a.prompt_spec, ROOT), "prompt_spec_sha256": P.sha256_file(a.prompt_spec),
               "decoding": P.gen_kwargs(a.max_new_tokens), "seed": P.SEED, "dtype": "bfloat16", "attention": runner.attn,
               "device_map": getattr(runner.model, "hf_device_map", None),
               "processor_class": type(getattr(runner, "proc", getattr(runner, "tok", None))).__name__,
               "env": {"torch": torch.__version__, "cuda": torch.version.cuda, "cudnn": torch.backends.cudnn.version(),
                       "transformers": transformers.__version__, "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
                       "gpus": [torch.cuda.get_device_name(i) for i in range(n_gpus)], "host": os.uname().nodename},
               "model_load_seconds": round(time.perf_counter() - t0, 2), "started_utc": utc(), "argv": sys.argv}
    os.makedirs(os.path.join(out, "sessions"), exist_ok=True)
    json.dump(session, open(os.path.join(out, "sessions", f"{msafe}_{session['session_id']}.json"), "w"), indent=1, default=str)

    completed = 0
    for lec, s, t, attempt, prior in todo:
        job = f"L{lec}_S{s}_{t}"
        aid = uuid.uuid4().hex
        ledger.append({"event": "start", "job": job, "attempt_id": aid, "attempt_number": attempt, "session_id": session["session_id"]})
        rec = run_job(runner, spec, ck, a.model, lec, s, t, a.max_new_tokens, n_gpus)
        rec.update({"exp_id": a.exp_id, "job": job, "attempt_id": aid, "attempt_number": attempt, "prior_attempt_ids": prior,
                    "session_id": session["session_id"], "runner_version": RUNNER_VERSION, "prompt_spec_sha256": session["prompt_spec_sha256"],
                    "finished_utc": utc()})
        path = os.path.join(gdir, job + ".json")
        tmp = path + f".tmp.{aid}"
        with open(tmp, "w") as f:
            json.dump(rec, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        ledger.append({"event": "end", "job": job, "attempt_id": aid, "output_sha256": file_sha(path),
                       "generation_status": rec["generation_status"], "parse_status": rec.get("parse", {}).get("status")})
        p = rec.get("parse", {})
        print(f"{job} a{attempt}: {rec['generation_status']} tok={rec.get('generated_token_count')} "
              f"t={rec.get('generate_seconds')}s parse={p.get('status')} items={p.get('n_items_raw')} {rec.get('error', '')[:150]}", flush=True)
        completed += 1
        if a.stop_after and completed >= a.stop_after:
            print("stop-after reached", flush=True)
            return


if __name__ == "__main__":
    main()
