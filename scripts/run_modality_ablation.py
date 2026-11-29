"""Modality ablation v1 (Reviewer 1: image-only vs transcript-only vs combined), pre-registered in configs/modality_ablation_v1.json.

Imports the frozen scripts/run_inference.py and scripts/pilot_infer.py UNCHANGED and applies one condition in memory (as
run_sensitivity.py does). Outputs go to results/runs/modality_v1/<condition>/annotation161/, never to the primary run root or ledger.

Conditions (common task specification: task, rules and output schema byte-identical across conditions; see the prompt specs):
  M_combined         slide image + transcript                    prompt_spec_modality_v1_combined.json
  M_image_only       slide image; transcript OMITTED from text   prompt_spec_modality_v1_image_only.json (no <<SLIDE_TEXT>> slot)
  M_transcript_only  transcript; NO image input at all (text-only chat message, no image placeholder, no pixel values)
                                                                 prompt_spec_modality_v1_transcript_only.json
  M_blank_image      transcript + a uniform white RGB image of the slide's own size (image PRESENT but carries no information);
                     same text as M_combined. Separates "image missing" (M_transcript_only) from "image uninformative".
Each record is annotated with modality_condition, image_input, transcript_input (and blank_image_pixels_sha256). Runtime guards
abort a job if the omitted modality leaks into the rendered prompt or the encoded inputs.
--check renders (CPU, processor only, no generation) a few slides per condition and prints the guards' view.
Usage: CUDA_VISIBLE_DEVICES=0 python3 -I scripts/run_modality_ablation.py --condition M_image_only --model M [--check --slides-max 2]
"""
import argparse
import csv
import hashlib
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "src"))

QWEN2, QWEN3, LLAVA = "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"
MODELS = (QWEN2, QWEN3, LLAVA)   # InternVL3-14B excluded: its frozen protocol needs a 3-GPU split (2-GPU cap; docs/25)
SPEC = "configs/prompt_spec_modality_v1_{}.json"
CONDITIONS = {
    "M_combined": {"spec": "combined", "image_input": "original", "transcript_input": "original"},
    "M_image_only": {"spec": "image_only", "image_input": "original", "transcript_input": "omitted_from_prompt"},
    "M_transcript_only": {"spec": "transcript_only", "image_input": "none_text_only_message", "transcript_input": "original"},
    "M_blank_image": {"spec": "combined", "image_input": "blank_white_same_size", "transcript_input": "original"},
}
SAMPLE = "annotations/sampling_manifest_FINAL.csv"
EXP = "modality_v1/{}/annotation161"


def sample_pairs():
    rows = [r for r in csv.DictReader(open(os.path.join(ROOT, SAMPLE))) if r["role"] == "analysis"]
    pairs = sorted({(int(r["lecture"]), int(r["slide"])) for r in rows})
    assert len(pairs) == 161, len(pairs)
    return pairs


def blank_like(img):
    from PIL import Image
    return Image.new("RGB", img.size, (255, 255, 255))


class BlankImageModule:
    """Stands in for PIL.Image inside run_inference: open(p).convert('RGB') yields a white image of the real slide's size."""
    def __init__(self, real):
        self._real = real

    def open(self, p):
        real = self._real

        class _Opened:
            def convert(self, mode):
                with real.open(p) as im:
                    return blank_like(im.convert(mode))
        return _Opened()

    def __getattr__(self, k):
        return getattr(self._real, k)


def text_only_render(self, system, user, image):
    """HFRunner.render without any image: no image placeholder in the chat message and no pixel inputs."""
    msgs = [{"role": "system", "content": [{"type": "text", "text": system}]},
            {"role": "user", "content": [{"type": "text", "text": user}]}]
    rendered = self.proc.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    enc = self.proc(text=[rendered], return_tensors="pt")
    img_tok = getattr(self.proc, "image_token", None)
    img_id = self.proc.tokenizer.convert_tokens_to_ids(img_tok) if img_tok else None
    n_img = int((enc.input_ids == img_id).sum()) if img_id is not None else 0
    prep = {"image_processor": None, "image_input": "none", "image_tokens": n_img}
    gc = self.model.generation_config
    eos = gc.eos_token_id if isinstance(gc.eos_token_id, list) else [gc.eos_token_id]
    return rendered, enc, None, prep, eos


def guard(cond, rendered, enc, prep, transcript):
    """Raise if the omitted modality reaches the model. Returns a dict recorded in the output."""
    c = CONDITIONS[cond]
    pix = [k for k in ("pixel_values", "pixel_values_videos", "image_grid_thw", "image_sizes") if k in enc]
    t_in = transcript.strip()[:200] in rendered
    if c["transcript_input"] == "omitted_from_prompt" and t_in:
        raise RuntimeError("modality guard: transcript text present in an image-only prompt")
    if c["transcript_input"] == "original" and not t_in:
        raise RuntimeError("modality guard: transcript missing from prompt")
    if c["image_input"] == "none_text_only_message" and (pix or prep.get("image_tokens")):
        raise RuntimeError(f"modality guard: image inputs present in a text-only job ({pix}, {prep.get('image_tokens')} image tokens)")
    if c["image_input"] != "none_text_only_message" and not pix:
        raise RuntimeError("modality guard: no image inputs in an image condition")
    return {"pixel_inputs": pix, "image_tokens": prep.get("image_tokens"), "transcript_in_prompt": t_in}


def install(P, R, cond):
    c = CONDITIONS[cond]
    if c["image_input"] == "none_text_only_message":
        P.HFRunner.render = text_only_render
    if c["image_input"] == "blank_white_same_size":
        R.Image = BlankImageModule(R.Image)
    orig_render = P.HFRunner.render

    def render(self, system, user, image):  # guard every job before generation
        out = orig_render(self, system, user, image)
        self._modality_guard = guard(cond, out[0], out[1], out[3], self._modality_transcript)
        return out
    P.HFRunner.render = render
    orig_job = R.run_job

    def run_job(runner, spec, ck, model, lec, slide, task, mnt, n_gpus):
        txt_p = os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Texts", f"Slide{slide}.txt")
        runner._modality_transcript = open(txt_p, encoding="utf-8").read().strip()
        runner._modality_guard = None
        rec = orig_job(runner, spec, ck, model, lec, slide, task, mnt, n_gpus)
        rec.update({"modality_condition": cond, "image_input": c["image_input"], "transcript_input": c["transcript_input"],
                    "modality_guard": runner._modality_guard})
        if c["image_input"] == "none_text_only_message":
            rec["image_sha256_note"] = "image file hash recorded for identity only; the image was NOT given to the model"
        if c["image_input"] == "blank_white_same_size":
            from PIL import Image
            with Image.open(os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Images", f"Slide{slide}.JPG")) as im:
                rec["blank_image_pixels_sha256"] = hashlib.sha256(blank_like(im.convert("RGB")).tobytes()).hexdigest()
            rec["image_sha256_note"] = "image file hash recorded for identity only; the model received a white image of the same size"
        return rec
    R.run_job = run_job


def check(cond, model, n):
    """CPU-only: render the first n sample slides per task with the processor and report the guard result (no model weights)."""
    import pilot_infer as P
    from transformers import AutoProcessor, GenerationConfig
    from PIL import Image
    ck = json.load(open(os.path.join(ROOT, "data_manifests/pilot_checkpoints.json")))["models"][model]

    class Stub:
        pass
    r = Stub()
    r.proc = AutoProcessor.from_pretrained(ck["snapshot_path"])
    r.model = Stub()
    r.model.generation_config = GenerationConfig.from_pretrained(ck["snapshot_path"])
    spec = json.load(open(os.path.join(ROOT, SPEC.format(CONDITIONS[cond]["spec"]))))
    render = text_only_render if CONDITIONS[cond]["image_input"] == "none_text_only_message" else P.HFRunner.render
    out = []
    for lec, s in sample_pairs()[:n]:
        transcript = open(os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Texts", f"Slide{s}.txt"), encoding="utf-8").read().strip()
        img = Image.open(os.path.join(P.SOURCE_ROOT, f"Lecture {lec}", "Images", f"Slide{s}.JPG")).convert("RGB")
        if CONDITIONS[cond]["image_input"] == "blank_white_same_size":
            img = blank_like(img)
        for task in ("concepts", "triples"):
            user = spec["tasks"][task].replace("<<SLIDE_TEXT>>", transcript)
            rendered, enc, _, prep, eos = render(r, spec["system"], user, img)
            g = guard(cond, rendered, enc, prep, transcript)
            out.append({"lecture": lec, "slide": s, "task": task, "input_tokens": int(enc.input_ids.shape[1]), **g})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--condition", required=True, choices=sorted(CONDITIONS))
    ap.add_argument("--model", required=True, choices=MODELS)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--slides-max", type=int, default=2)
    a = ap.parse_args()
    if a.check:
        print(json.dumps(check(a.condition, a.model, a.slides_max), indent=1))
        return
    import pilot_infer as P
    import run_inference as R
    install(P, R, a.condition)
    pairs = set(sample_pairs())
    R.jobs_for = lambda lectures: [(l, s, t) for (l, s) in sorted(pairs) if l in lectures for t in R.TASKS]
    exp = EXP.format(a.condition)
    d = os.path.join(ROOT, "results/runs", exp)
    os.makedirs(d, exist_ok=True)
    spec_p = os.path.join(ROOT, SPEC.format(CONDITIONS[a.condition]["spec"]))
    sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
    with open(os.path.join(d, f"modality_condition_{a.model.replace('/', '__')}.json"), "w") as f:
        json.dump({"condition": a.condition, "model": a.model, **CONDITIONS[a.condition], "prompt_spec": os.path.relpath(spec_p, ROOT),
                   "prompt_spec_sha256": sha(spec_p), "preregistration_sha256": sha(os.path.join(ROOT, "configs/modality_ablation_v1.json")),
                   "sample": SAMPLE, "sample_sha256": sha(os.path.join(ROOT, SAMPLE)), "wrapper_sha256": sha(__file__),
                   "frozen_runner_sha256": sha(os.path.join(ROOT, "scripts/run_inference.py")),
                   "frozen_pilot_infer_sha256": sha(os.path.join(ROOT, "scripts/pilot_infer.py"))}, f, indent=1)
    sys.argv = ["run_inference.py", "--model", a.model, "--exp-id", exp, "--lectures", *map(str, sorted({l for l, _ in pairs})),
                "--prompt-spec", spec_p]
    R.main()


if __name__ == "__main__":
    main()
