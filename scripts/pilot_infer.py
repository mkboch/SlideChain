"""Pilot inference harness for the corrected protocol (one model per process).

- Loads the exact verified snapshot (data_manifests/pilot_checkpoints.json) from a local path; HF hub offline.
- One common prompt spec (configs/prompt_spec_v1.json) rendered through each model's official chat template.
- Greedy decoding with vendor sampling defaults explicitly disabled; seed set per generation; bf16.
- Generated tokens are separated from input tokens at the token level (never by searching prompt-echo strings).
  Only special tokens are stripped from the answer; parser-v2 then strips at most one code fence.
- Logs: fully rendered prompt, input/answer token ids (sha256 + ids), stop reason, non-finite logits, timings, per-GPU peak memory.

Usage (myenv): CUDA_VISIBLE_DEVICES=0,1 python -I scripts/pilot_infer.py --model OpenGVLab/InternVL3-14B --exp-id pilot_v1
"""
import argparse
import hashlib
import json
import os
import platform
import sys
import time

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

import torch  # noqa: E402
import transformers  # noqa: E402
from PIL import Image  # noqa: E402
from transformers import LogitsProcessor, LogitsProcessorList  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.parser_v2 import parse_answer  # noqa: E402

SOURCE_ROOT = "/scratch/manikm"
SEED = 20261028
INTERNVL_MAX_TILES = 12


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    return sha256_bytes(open(p, "rb").read())


class FiniteCheck(LogitsProcessor):
    """Pass-through processor counting decoding steps with any non-finite logit (numerical-instability diagnostic)."""

    def __init__(self):
        self.steps = 0
        self.nonfinite_steps = 0

    def __call__(self, input_ids, scores):
        self.steps += 1
        if not torch.isfinite(scores).all():
            self.nonfinite_steps += 1
        return scores


def gen_kwargs(max_new_tokens):
    # Vendor generation_config.json files enable sampling (Qwen3-VL: T=0.7, top_p=0.8, top_k=20); override explicitly.
    return dict(max_new_tokens=max_new_tokens, do_sample=False, num_beams=1, temperature=None, top_p=None, top_k=None,
                repetition_penalty=1.0, use_cache=True)


# ------------------------------------------------------------------ InternVL (official preprocessing from model card)
def internvl_pixel_values(image, input_size=448, max_num=INTERNVL_MAX_TILES):
    import torchvision.transforms as T
    from torchvision.transforms.functional import InterpolationMode
    mean, std = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)
    tf = T.Compose([T.Lambda(lambda im: im.convert("RGB")),
                    T.Resize((input_size, input_size), interpolation=InterpolationMode.BICUBIC),
                    T.ToTensor(), T.Normalize(mean=mean, std=std)])
    w, h = image.size
    ar = w / h
    ratios = sorted({(i, j) for n in range(1, max_num + 1) for i in range(1, n + 1) for j in range(1, n + 1)
                     if 1 <= i * j <= max_num}, key=lambda x: x[0] * x[1])
    best, best_diff = (1, 1), float("inf")
    for r in ratios:
        diff = abs(ar - r[0] / r[1])
        if diff < best_diff:
            best_diff, best = diff, r
        elif diff == best_diff and w * h > 0.5 * input_size * input_size * r[0] * r[1]:
            best = r
    tw, th = input_size * best[0], input_size * best[1]
    resized = image.resize((tw, th))
    tiles = [resized.crop(((i % best[0]) * input_size, (i // best[0]) * input_size,
                           (i % best[0] + 1) * input_size, (i // best[0] + 1) * input_size))
             for i in range(best[0] * best[1])]
    if len(tiles) != 1:
        tiles.append(image.resize((input_size, input_size)))  # thumbnail
    return torch.stack([tf(t) for t in tiles]), {"grid": list(best), "n_tiles_incl_thumbnail": len(tiles),
                                                  "tile_size": input_size, "max_num": max_num, "use_thumbnail": True}


def internvl_device_map(cfg, n_gpus):
    """Official InternVL multi-GPU split: vision + embeddings + head on GPU 0; GPU 0 counts as half a GPU for LLM layers."""
    if n_gpus == 1:
        return {"": 0}
    L = cfg.llm_config.num_hidden_layers
    per = -(-L // (n_gpus - 0.5))
    counts = [int(per)] * n_gpus
    counts[0] = int(per * 0.5)
    dm, li = {}, 0
    for g, c in enumerate(counts):
        for _ in range(c):
            if li < L:
                dm[f"language_model.model.layers.{li}"] = g
                li += 1
    while li < L:
        dm[f"language_model.model.layers.{li}"] = n_gpus - 1
        li += 1
    for k in ("vision_model", "mlp1", "language_model.model.tok_embeddings", "language_model.model.embed_tokens",
              "language_model.output", "language_model.model.norm", "language_model.model.rotary_emb",
              "language_model.lm_head", f"language_model.model.layers.{L - 1}"):
        dm[k] = 0
    return dm


class InternVLRunner:
    def __init__(self, snap, n_gpus):
        from transformers import AutoConfig, AutoModel, AutoTokenizer
        cfg = AutoConfig.from_pretrained(snap, trust_remote_code=True)
        self.model = AutoModel.from_pretrained(snap, dtype=torch.bfloat16, low_cpu_mem_usage=True, use_flash_attn=False,
                                               trust_remote_code=True, device_map=internvl_device_map(cfg, n_gpus)).eval()
        self.tok = AutoTokenizer.from_pretrained(snap, trust_remote_code=True, use_fast=False)
        self.model.img_context_token_id = self.tok.convert_tokens_to_ids("<IMG_CONTEXT>")
        self.attn = "eager (flash_attn not installed; use_flash_attn=False)"

    def render(self, system, user, image):
        from importlib import import_module
        conv = import_module(type(self.model).__module__.rsplit(".", 1)[0] + ".conversation")
        pv, prep = internvl_pixel_values(image)
        tpl = conv.get_conv_template(self.model.template)
        tpl.system_message = system
        tpl.append_message(tpl.roles[0], "<image>\n" + user)
        tpl.append_message(tpl.roles[1], None)
        rendered = tpl.get_prompt()
        n_img = self.model.num_image_token * pv.shape[0]
        query = rendered.replace("<image>", "<img>" + "<IMG_CONTEXT>" * n_img + "</img>", 1)
        enc = self.tok(query, return_tensors="pt")
        prep.update(image_tokens=n_img, pixel_values_shape=list(pv.shape))
        eos = [self.tok.convert_tokens_to_ids(tpl.sep.strip())]
        return rendered, enc, pv, prep, eos

    def generate(self, enc, pv, eos, kw, lp):
        dev = self.model.vision_model.embeddings.patch_embedding.weight.device
        # InternVLChatModel.generate() hard-codes use_cache=True; passing it again raises TypeError (pilot_v1 failure).
        kw = {k: v for k, v in kw.items() if k != "use_cache"}
        out = self.model.generate(pixel_values=pv.to(torch.bfloat16).to(dev), input_ids=enc.input_ids.to(dev),
                                  attention_mask=enc.attention_mask.to(dev), eos_token_id=eos,
                                  pad_token_id=self.tok.eos_token_id, logits_processor=lp, **kw)
        return out[0]  # inputs_embeds path: returns generated tokens only (asserted by caller)

    def decode(self, ids, special):
        return self.tok.decode(ids, skip_special_tokens=not special)


class HFRunner:
    CLASSES = {"Qwen/Qwen2-VL-7B-Instruct": "Qwen2VLForConditionalGeneration",
               "Qwen/Qwen3-VL-4B-Instruct": "Qwen3VLForConditionalGeneration",
               "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LlavaOnevisionForConditionalGeneration"}

    def __init__(self, model_id, snap):
        from transformers import AutoProcessor
        cls = getattr(transformers, self.CLASSES[model_id])
        self.model = cls.from_pretrained(snap, dtype=torch.bfloat16, attn_implementation="sdpa",
                                         device_map={"": 0}).eval()
        self.proc = AutoProcessor.from_pretrained(snap)
        self.attn = "sdpa"

    def render(self, system, user, image):
        msgs = [{"role": "system", "content": [{"type": "text", "text": system}]},
                {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": user}]}]
        rendered = self.proc.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        enc = self.proc(text=[rendered], images=[image], return_tensors="pt")
        ip = getattr(self.proc, "image_processor", None)
        prep = {"image_processor": type(ip).__name__ if ip else None}
        for k in ("min_pixels", "max_pixels", "patch_size", "merge_size", "image_grid_pinpoints", "size", "vision_aspect_ratio"):
            v = getattr(ip, k, None)
            if v is not None and k != "image_grid_pinpoints":
                prep[k] = v if isinstance(v, (int, float, str, list)) else str(v)
        for k in ("pixel_values", "image_grid_thw", "image_sizes"):
            if k in enc:
                prep[k + "_shape" if k == "pixel_values" else k] = list(enc[k].shape) if k == "pixel_values" else enc[k].tolist()
        img_tok = getattr(self.proc, "image_token", None)
        img_id = self.proc.tokenizer.convert_tokens_to_ids(img_tok) if img_tok else None
        prep["image_tokens"] = int((enc.input_ids == img_id).sum()) if img_id is not None else None
        gc = self.model.generation_config
        eos = gc.eos_token_id if isinstance(gc.eos_token_id, list) else [gc.eos_token_id]
        return rendered, enc, None, prep, eos

    def generate(self, enc, pv, eos, kw, lp):
        enc = enc.to(self.model.device)
        out = self.model.generate(**enc, eos_token_id=eos, pad_token_id=self.proc.tokenizer.pad_token_id or eos[0],
                                  logits_processor=lp, **kw)
        L = enc.input_ids.shape[1]
        if not torch.equal(out[0, :L].cpu(), enc.input_ids[0].cpu()):
            raise RuntimeError("output does not start with the input ids; cannot separate answer tokens")
        return out[0, L:]

    def decode(self, ids, special):
        return self.proc.tokenizer.decode(ids, skip_special_tokens=not special)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--exp-id", required=True)
    ap.add_argument("--max-new-tokens", type=int, default=1024)
    ap.add_argument("--selection", default=os.path.join(ROOT, "results/pilot/pilot_selection.json"))
    ap.add_argument("--only", action="append", default=[], help="restrict to L:S[:task] keys (repeatable)")
    a = ap.parse_args()

    ck = json.load(open(os.path.join(ROOT, "data_manifests/pilot_checkpoints.json")))["models"][a.model]
    spec_path = os.path.join(ROOT, "configs/prompt_spec_v1.json")
    spec = json.load(open(spec_path))
    out_dir = os.path.join(ROOT, "results/pilot", a.exp_id)
    gen_dir = os.path.join(out_dir, "generations", a.model.replace("/", "__"))
    os.makedirs(gen_dir, exist_ok=True)

    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False
    n_gpus = torch.cuda.device_count()
    t0 = time.perf_counter()
    runner = InternVLRunner(ck["snapshot_path"], n_gpus) if "InternVL" in a.model else HFRunner(a.model, ck["snapshot_path"])
    load_s = time.perf_counter() - t0
    kw = gen_kwargs(a.max_new_tokens)

    env = {"host": platform.node(), "python": platform.python_version(), "torch": torch.__version__,
           "torch_cuda": torch.version.cuda, "cudnn": torch.backends.cudnn.version(), "transformers": transformers.__version__,
           "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
           "gpus": [torch.cuda.get_device_name(i) for i in range(n_gpus)], "dtype": "bfloat16", "attention": runner.attn,
           "cudnn_deterministic": True, "hf_hub_offline": os.environ.get("HF_HUB_OFFLINE")}
    run_meta = {"exp_id": a.exp_id, "model": a.model, "revision": ck["revision"], "snapshot_path": ck["snapshot_path"],
                "prompt_spec_sha256": sha256_file(spec_path), "prompt_spec_id": spec["spec_id"],
                "harness_sha256": sha256_file(os.path.abspath(__file__)),
                "parser_sha256": sha256_file(os.path.join(ROOT, "src/slidechain_rev/parser_v2.py")),
                "decoding": {k: v for k, v in kw.items()}, "seed": SEED, "env": env, "model_load_seconds": round(load_s, 2),
                "device_map": getattr(runner.model, "hf_device_map", None), "command": " ".join(sys.argv),
                "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    json.dump(run_meta, open(os.path.join(gen_dir, "run_meta.json"), "w"), indent=1, default=str)

    sel = json.load(open(a.selection))["selection"]
    for s in sel:
        for task in ("concepts", "triples"):
            key = f"{s['lecture']}:{s['slide']}"
            if a.only and key not in a.only and f"{key}:{task}" not in a.only:
                continue
            img_p = os.path.join(SOURCE_ROOT, f"Lecture {s['lecture']}", "Images", f"Slide{s['slide']}.JPG")
            txt_p = os.path.join(SOURCE_ROOT, f"Lecture {s['lecture']}", "Texts", f"Slide{s['slide']}.txt")
            transcript = open(txt_p, encoding="utf-8").read().strip()
            image = Image.open(img_p).convert("RGB")
            user = spec["tasks"][task].replace("<<SLIDE_TEXT>>", transcript)
            rec = {"exp_id": a.exp_id, "model": a.model, "revision": ck["revision"], "lecture": s["lecture"],
                   "slide": s["slide"], "pilot_category": s["category"], "task": task,
                   "image_sha256": sha256_file(img_p), "image_size": list(image.size), "transcript_sha256": sha256_file(txt_p),
                   "max_new_tokens": a.max_new_tokens}
            try:
                tp = time.perf_counter()
                rendered, enc, pv, prep, eos = runner.render(spec["system"], user, image)
                prep_s = time.perf_counter() - tp
                torch.manual_seed(SEED)
                torch.cuda.manual_seed_all(SEED)
                for i in range(n_gpus):
                    torch.cuda.reset_peak_memory_stats(i)
                fc = FiniteCheck()
                torch.cuda.synchronize()
                tg = time.perf_counter()
                with torch.inference_mode():
                    gen = runner.generate(enc, pv, eos, kw, LogitsProcessorList([fc])).cpu()
                torch.cuda.synchronize()
                gen_s = time.perf_counter() - tg
                ids = gen.tolist()
                if len(ids) > a.max_new_tokens:
                    raise RuntimeError(f"{len(ids)} generated ids > max_new_tokens; answer/input separation failed")
                # strip trailing pad tokens only after the first EOS
                first_eos = next((i for i, t in enumerate(ids) if t in eos), None)
                answer_ids = ids if first_eos is None else ids[:first_eos + 1]
                stop = "eos" if first_eos is not None else ("length" if len(ids) >= a.max_new_tokens else "other")
                answer = runner.decode(answer_ids, special=False)
                rec.update({
                    "rendered_prompt": rendered, "preprocessing": prep,
                    "input_token_count": int(enc.input_ids.shape[1]),
                    "input_ids_sha256": sha256_bytes(json.dumps(enc.input_ids[0].tolist()).encode()),
                    "generated_token_count": len(answer_ids), "generated_ids": answer_ids,
                    "generated_ids_sha256": sha256_bytes(json.dumps(answer_ids).encode()),
                    "stop_reason": stop, "eos_token_ids": eos,
                    "raw_generated_text_with_special": runner.decode(answer_ids, special=True),
                    "answer_text": answer, "answer_sha256": sha256_bytes(answer.encode()),
                    "nonfinite_logit_steps": fc.nonfinite_steps, "decode_steps": fc.steps,
                    "preprocess_seconds": round(prep_s, 3), "generate_seconds": round(gen_s, 3),
                    "tokens_per_second": round(len(answer_ids) / gen_s, 2) if gen_s else None,
                    "peak_mem_gib_per_gpu": [round(torch.cuda.max_memory_allocated(i) / 2**30, 2) for i in range(n_gpus)],
                    "generation_status": "completed_eos" if stop == "eos" else ("hit_token_limit" if stop == "length" else "other_stop"),
                })
                rec["parse"] = parse_answer(answer, task, transcript, hit_token_limit=(stop == "length"))
            except Exception as e:  # recorded, never silently skipped
                rec.update({"generation_status": "generation_error", "error": f"{type(e).__name__}: {e}"[:2000]})
            rec["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            fn = os.path.join(gen_dir, f"L{s['lecture']}_S{s['slide']}_{task}_mnt{a.max_new_tokens}.json")
            json.dump(rec, open(fn, "w"), indent=1, ensure_ascii=False)
            p = rec.get("parse", {})
            print(f"{a.model} L{s['lecture']}S{s['slide']} {task}: {rec['generation_status']} "
                  f"tok={rec.get('generated_token_count')} t={rec.get('generate_seconds')}s parse={p.get('status')} "
                  f"items={p.get('n_items_raw')} err={rec.get('error', '')[:200]}", flush=True)


if __name__ == "__main__":
    main()
