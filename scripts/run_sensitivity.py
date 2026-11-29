"""Sensitivity / reproducibility runs (docs/11 R1-R2, docs/16) WITHOUT modifying the frozen runner.

Imports the frozen scripts/run_inference.py and scripts/pilot_infer.py unchanged, applies ONE pre-registered condition (CONDITIONS
below, committed before any sensitivity generation), and calls run_inference.main() with an exp id under results/runs/sens_v1/.
Outputs never enter the primary run root or ledger. Each exp dir gets sens_condition.json (condition, overrides, wrapper hash).

Conditions:
  replay                     R1: identical to the primary protocol, separate session (repeatability)
  B1_matched_medium          docs/16 B1 (InternVL max_num 7, LLaVA anyres_max_1; Qwen models native -> not run, B0 reused)
  B2_low                     docs/16 B2 (InternVL max_num 1, Qwen2 max_pixels 250,880, Qwen3 longest_edge 262,144, LLaVA base-only 384x384)
  sample_T07_seed{1,2,3}     R2b: sampling T = 0.7, top_p = 0.8, seed s (all other decoding fixed)
  prompt_v1_1p               R2a: meaning-preserving paraphrase configs/prompt_spec_v1_1p.json
--check-tokens loads only the processor (CPU) and prints the image-token count for the given slides, to validate overrides before GPU use.
Usage: python3 -I scripts/run_sensitivity.py --condition B2_low --model M --lectures 3 --slides 10 [--check-tokens]
"""
import argparse
import functools
import hashlib
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "src"))

INTERNVL, QWEN2, QWEN3, LLAVA = ("OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct",
                                 "llava-hf/llava-onevision-qwen2-7b-ov-hf")
CONDITIONS = {
    "replay": {m: {} for m in (INTERNVL, QWEN2, QWEN3, LLAVA)},
    "B1_matched_medium": {INTERNVL: {"internvl_max_num": 7}, LLAVA: {"llava_vision_aspect_ratio": "anyres_max_1"}},
    "B2_low": {INTERNVL: {"internvl_max_num": 1}, QWEN2: {"qwen_max_pixels": 250880}, QWEN3: {"qwen_longest_edge": 262144},
               LLAVA: {"llava_grid_pinpoints": [[384, 384]], "llava_vision_aspect_ratio": "anyres_max_1"}},
    **{f"sample_T07_seed{s}": {m: {"sampling": {"do_sample": True, "temperature": 0.7, "top_p": 0.8, "top_k": None}, "seed": s}
                               for m in (INTERNVL, QWEN2, QWEN3, LLAVA)} for s in (1, 2, 3)},
    "prompt_v1_1p": {m: {"prompt_spec": "configs/prompt_spec_v1_1p.json"} for m in (INTERNVL, QWEN2, QWEN3, LLAVA)},
}


def apply_hf_overrides(proc, model, ov):
    ip = proc.image_processor
    if "qwen_max_pixels" in ov:
        ip.max_pixels = ov["qwen_max_pixels"]
        ip.size = {**dict(ip.size), "longest_edge": ov["qwen_max_pixels"]}
    if "qwen_longest_edge" in ov:
        ip.size = {**dict(ip.size), "longest_edge": ov["qwen_longest_edge"]}
    if "llava_grid_pinpoints" in ov:
        ip.image_grid_pinpoints = ov["llava_grid_pinpoints"]
        if model is not None:
            model.config.image_grid_pinpoints = ov["llava_grid_pinpoints"]
    if "llava_vision_aspect_ratio" in ov:
        proc.vision_aspect_ratio = ov["llava_vision_aspect_ratio"]
        if model is not None:
            model.config.vision_aspect_ratio = ov["llava_vision_aspect_ratio"]


def install(P, R, ov):
    """Monkeypatch the frozen modules in memory for this process only."""
    if "internvl_max_num" in ov:
        P.internvl_pixel_values = functools.partial(P.internvl_pixel_values, max_num=ov["internvl_max_num"])
    if any(k.startswith(("qwen_", "llava_")) for k in ov):
        orig = P.HFRunner.__init__

        def init(self, model_id, snap):
            orig(self, model_id, snap)
            apply_hf_overrides(self.proc, self.model, ov)
        P.HFRunner.__init__ = init
    if "sampling" in ov:
        base = P.gen_kwargs
        P.gen_kwargs = lambda mnt: {**base(mnt), **ov["sampling"]}
    if "seed" in ov:
        P.SEED = ov["seed"]


def check_tokens(model, ov, lectures, slides):
    from PIL import Image
    P = __import__("pilot_infer")
    ck = json.load(open(os.path.join(ROOT, "data_manifests/pilot_checkpoints.json")))["models"][model]
    out = []
    for lec in lectures:
        for s in slides:
            image = Image.open(os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Images", f"Slide{s}.JPG")).convert("RGB")
            if model == INTERNVL:
                pv, prep = (functools.partial(P.internvl_pixel_values, max_num=ov["internvl_max_num"]) if "internvl_max_num" in ov
                            else P.internvl_pixel_values)(image)
                out.append({"lecture": lec, "slide": s, "size": image.size, "image_tokens": 256 * pv.shape[0], "tiles": pv.shape[0]})
            else:
                from transformers import AutoProcessor
                proc = AutoProcessor.from_pretrained(ck["snapshot_path"])
                apply_hf_overrides(proc, None, ov)
                msgs = [{"role": "user", "content": [{"type": "image"}, {"type": "text", "text": "x"}]}]
                enc = proc(text=[proc.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)], images=[image], return_tensors="pt")
                tid = proc.tokenizer.convert_tokens_to_ids(proc.image_token)
                out.append({"lecture": lec, "slide": s, "size": image.size, "image_tokens": int((enc.input_ids == tid).sum())})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--condition", required=True, choices=sorted(CONDITIONS))
    ap.add_argument("--model", required=True)
    ap.add_argument("--lectures", type=int, nargs="+", required=True)
    ap.add_argument("--slides", type=int, nargs="*")
    ap.add_argument("--sample", help="JSON file from select_sensitivity_sample.py; restricts jobs to its (lecture, slide) pairs")
    ap.add_argument("--subset", default="core", help="key in the sample file: core | sampling_subset")
    ap.add_argument("--check-tokens", action="store_true")
    a = ap.parse_args()
    if a.model not in CONDITIONS[a.condition]:
        sys.exit(f"{a.model} is not run under {a.condition} (pre-registered: reuse the primary run)")
    ov = CONDITIONS[a.condition][a.model]
    if a.check_tokens:
        print(json.dumps(check_tokens(a.model, ov, a.lectures, a.slides or [1]), indent=1))
        return
    import pilot_infer as P
    import run_inference as R
    install(P, R, ov)
    tag = "L" + "_".join(map(str, a.lectures))
    if a.sample:
        pairs = {tuple(x) for x in json.load(open(a.sample))[a.subset]}
        R.jobs_for = lambda lectures: [(l, s, t) for (l, s) in sorted(pairs) if l in lectures for t in R.TASKS]
        tag = a.subset
    exp = f"sens_v1/{a.condition}/{tag}"
    d = os.path.join(ROOT, "results/runs", exp)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"sens_condition_{a.model.replace('/', '__')}.json"), "w") as f:
        json.dump({"condition": a.condition, "model": a.model, "overrides": ov,
                   "wrapper_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
                   "frozen_runner_sha256": hashlib.sha256(open(os.path.join(ROOT, "scripts/run_inference.py"), "rb").read()).hexdigest()},
                  f, indent=1)
    argv = ["run_inference.py", "--model", a.model, "--exp-id", exp, "--lectures", *map(str, a.lectures)]
    if a.slides:
        argv += ["--slides", *map(str, a.slides)]
    if "prompt_spec" in ov:
        argv += ["--prompt-spec", os.path.join(ROOT, ov["prompt_spec"])]
    sys.argv = argv
    R.main()


if __name__ == "__main__":
    main()
