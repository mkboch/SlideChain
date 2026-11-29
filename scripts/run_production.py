"""Production queue for the remaining 22 lectures under the frozen config (docs/17). Dispatches the unmodified production runner
(scripts/run_inference.py) once per (model, lecture) unit into results/runs/prod_v2/L<lec>/ and gates every unit.

Scheduling (measured in docs/14): InternVL3-14B units run on GPUs 0,1,2 as one process; the other three models run one process per
GPU, starting on GPU 3. When no InternVL unit is left, GPUs 0,1,2 become single-GPU workers. Never two models on one GPU.
Units are dispatched in lecture order; each model's units run in lecture order.

Gates. Before every dispatch: frozen-config code hashes, the HALT file, and the unit's source files against the original
manifest. After every unit: exit status and `check_unit` (ledger/output/record/source consistency, no harness errors). After all
four units of a lecture: lecture summary (summarize_run.py) and ledger audit. Any infrastructure problem writes HALT with its
reason; no new unit is dispatched, running units finish. Model-behaviour failures never halt the queue.
Restart: re-running this script skips units with a passing unit_check file and resumes the rest (runner's resume policy).

Usage:
  python3 -I scripts/run_production.py --plan                  # preflight + schedule only, never launches
  SLIDECHAIN_PRODUCTION_AUTHORIZED=OPERATOR-AUTHORIZED-PRODUCTION-V2 python3 -I scripts/run_production.py
      # requires configs/authorizations/production_v2_operator.json (operator authorization, docs/18)
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import production_checks as C  # noqa: E402

CONFIG = os.path.join(ROOT, "configs/production_v2.json")
AUTH = os.path.join(ROOT, "configs/authorizations/production_v2_operator.json")
SOURCE_ROOT = "/scratch/manikm"
MULTI = "OpenGVLab/InternVL3-14B"
SINGLE_ORDER = ["Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Queue:
    def __init__(self, cfg, digest, lectures, gpus):
        self.cfg, self.digest, self.gpus = cfg, digest, gpus
        self.run_root = os.path.join(ROOT, cfg["production_run_root"])
        self.manifest = C.load_manifest(os.path.join(ROOT, "data_manifests/original_sha256.tsv"))
        self.slides = {lec: self._slides(lec) for lec in lectures}
        self.multi = [(MULTI, lec) for lec in lectures]
        self.single = [(m, lec) for lec in lectures for m in SINGLE_ORDER]
        self.halt_path = os.path.join(self.run_root, "HALT")
        self.events = os.path.join(self.run_root, "scheduler.jsonl")

    def _slides(self, lec):
        import re
        d = os.path.join(SOURCE_ROOT, f"Lecture {lec}", "Images")
        return sorted(int(m.group(1)) for f in os.listdir(d) if (m := re.match(r"^Slide(\d+)\.jpe?g$", f, re.I)))

    def lec_dir(self, lec):
        return os.path.join(self.run_root, f"L{lec}")

    def check_path(self, model, lec):
        return os.path.join(self.lec_dir(lec), "checks", model.replace("/", "__") + ".unit_check.json")

    def passed(self, model, lec):
        p = self.check_path(model, lec)
        return os.path.isfile(p) and json.load(open(p)).get("ok") is True

    def log(self, **ev):
        os.makedirs(self.run_root, exist_ok=True)
        with open(self.events, "a") as f:
            f.write(json.dumps({"utc": utc(), **ev}, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        print(json.dumps(ev), flush=True)

    def halt(self, reason):
        with open(self.halt_path, "a") as f:
            f.write(f"{utc()} {reason}\n")
        self.log(event="HALT", reason=reason)

    def predispatch(self, model, lec):
        probs = [f"code changed: {p}" for p in C.code_mismatches(self.cfg, ROOT)]
        probs += C.source_problems(self.manifest, SOURCE_ROOT, lec, self.slides[lec])
        return probs

    def launch(self, model, lec, gpus):
        d = self.lec_dir(lec)
        os.makedirs(os.path.join(d, "logs"), exist_ok=True)
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=",".join(map(str, gpus)), HF_HOME=self.cfg["environment"]["HF_HOME"],
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONWARNINGS="ignore")
        cmd = [self.cfg["environment"]["python"], "-I", os.path.join(ROOT, "scripts/run_inference.py"), "--model", model,
               "--exp-id", os.path.relpath(d, os.path.join(ROOT, "results/runs")), "--lectures", str(lec)]
        log = open(os.path.join(d, "logs", model.split("/")[-1] + ".log"), "a")
        self.log(event="dispatch", model=model, lecture=lec, gpus=gpus, cmd=cmd)
        return subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)

    def finish(self, model, lec, rc):
        res = C.check_unit(self.lec_dir(lec), model, lec, self.slides[lec], self.cfg, self.manifest)
        res.update({"model": model, "lecture": lec, "exit_code": rc, "config_digest": self.digest, "checked_utc": utc()})
        if rc != 0:
            res["ok"] = False
            res["problems"].insert(0, f"runner exit code {rc}")
        os.makedirs(os.path.dirname(self.check_path(model, lec)), exist_ok=True)
        json.dump(res, open(self.check_path(model, lec), "w"), indent=1)
        self.log(event="unit_checked", model=model, lecture=lec, ok=res["ok"], n_problems=len(res["problems"]), counts=res["counts"])
        if not res["ok"]:
            self.halt(f"unit {model} L{lec} failed integrity check: {res['problems'][:3]}")
        elif all(self.passed(m, lec) for m in [MULTI, *SINGLE_ORDER]):
            self.close_lecture(lec)

    def close_lecture(self, lec):
        d = self.lec_dir(lec)
        py = self.cfg["environment"]["python"]
        s = subprocess.run([py, "-I", os.path.join(ROOT, "scripts/summarize_run.py"), d], cwd=ROOT, capture_output=True, text=True)
        a = subprocess.run([py, "-I", os.path.join(ROOT, "scripts/audit_ledger.py"), d], cwd=ROOT, capture_output=True, text=True)
        open(os.path.join(d, "checks", "ledger_audit.json"), "w").write(a.stdout)
        ok = s.returncode == 0 and a.returncode == 0
        self.log(event="lecture_closed", lecture=lec, summary_rc=s.returncode, audit_rc=a.returncode, ok=ok)
        if not ok:
            self.halt(f"lecture L{lec} summary/audit failed: {s.stderr[-300:]} {a.stdout[-300:]}")

    def run(self):
        multi = [u for u in self.multi if not self.passed(*u)]
        single = [u for u in self.single if not self.passed(*u)]
        free = list(self.gpus)
        running = {}  # Popen -> (model, lec, gpus)
        multi_gpus = [g for g in free if g != 3][:3]
        self.log(event="queue_start", config_digest=self.digest, multi_units=len(multi), single_units=len(single), gpus=free)
        while multi or single or running:
            for p, (m, lec, gp) in list(running.items()):
                rc = p.poll()
                if rc is not None:
                    del running[p]
                    free += gp
                    self.finish(m, lec, rc)
            halted = os.path.exists(self.halt_path)
            if not halted:
                if multi and all(g in free for g in multi_gpus):
                    m, lec = multi.pop(0)
                    probs = self.predispatch(m, lec)
                    if probs:
                        self.halt(f"pre-dispatch {m} L{lec}: {probs[:3]}")
                    else:
                        for g in multi_gpus:
                            free.remove(g)
                        running[self.launch(m, lec, multi_gpus)] = (m, lec, multi_gpus)
                # single-GPU workers: GPU 3 always; GPUs 0-2 only once no InternVL unit remains or runs
                internvl_active = bool(multi) or any(v[0] == MULTI for v in running.values())
                for g in sorted(free):
                    if not single or os.path.exists(self.halt_path):
                        break
                    if internvl_active and g in multi_gpus:
                        continue
                    # a model's units run in lecture order: skip units whose model already has an earlier unit pending/running
                    busy = {v[0] for v in running.values()}
                    pick = next((u for u in single if u[0] not in busy), None)
                    if pick is None:
                        break
                    probs = self.predispatch(*pick)
                    if probs:
                        self.halt(f"pre-dispatch {pick[0]} L{pick[1]}: {probs[:3]}")
                        break
                    single.remove(pick)
                    free.remove(g)
                    running[self.launch(pick[0], pick[1], [g])] = (pick[0], pick[1], [g])
            elif not running:
                break
            time.sleep(10)
        status = "halted" if os.path.exists(self.halt_path) else "complete"
        self.log(event="queue_end", status=status, remaining_multi=len(multi), remaining_single=len(single))
        return status


def preflight(cfg, digest, lectures):
    rep = {"config_digest": digest, "code_mismatches": C.code_mismatches(cfg, ROOT)}
    rep["git_head"] = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    rep["git_porcelain"] = subprocess.run(["git", "-C", ROOT, "status", "--porcelain"], capture_output=True, text=True).stdout.splitlines()
    apps = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader"], capture_output=True, text=True).stdout
    rep["gpu_compute_apps"] = [l for l in apps.splitlines() if l.strip()]
    rep["authorization_problems"] = C.authorization_problems(AUTH, digest, os.environ, lectures=lectures, host=socket.gethostname(),
                                                         run_root=cfg["production_run_root"])
    rep["lectures"] = lectures
    rep["blocking"] = bool(rep["code_mismatches"] or rep["gpu_compute_apps"] or rep["authorization_problems"])
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true", help="preflight and schedule only; never launches inference")
    ap.add_argument("--lectures", type=int, nargs="*", help="subset of the frozen production lectures")
    ap.add_argument("--gpus", type=int, nargs="+", default=[0, 1, 2, 3])
    a = ap.parse_args()
    cfg, digest = C.load_config(CONFIG)
    lectures = a.lectures or cfg["production_lectures"]
    if not set(lectures) <= set(cfg["production_lectures"]):
        sys.exit("lectures outside the frozen production set")
    rep = preflight(cfg, digest, lectures)
    print(json.dumps(rep, indent=1))
    if a.plan:
        q = Queue(cfg, digest, lectures, a.gpus)
        print(f"plan: {len(q.multi)} InternVL units on GPUs 0-2; {len(q.single)} single-GPU units; "
              f"{8 * sum(len(q.slides[l]) for l in lectures)} attempts; already passed: "
              f"{sum(q.passed(*u) for u in q.multi + q.single)}")
        return 0
    if rep["blocking"]:
        sys.exit("preflight blocking; not launching (see report above)")
    return 0 if Queue(cfg, digest, lectures, a.gpus).run() == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
