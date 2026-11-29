"""Write the immutable production experiment configuration (protocol docs/12 v2) and its SHA-256 digest.

Everything is computed from files on disk: code-file hashes, prompt spec hash, checkpoint manifest hash, source manifest hash,
per-lecture slide counts. The digest is SHA-256 over canonical JSON (sorted keys, no whitespace). Refuses to overwrite an
existing config. Usage: python3 -I scripts/freeze_production_config.py configs/production_v2.json
"""
import hashlib
import json
import os
import re
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SOURCE_ROOT = os.environ.get("SLIDECHAIN_DATA_ROOT", "data/course")
QUAL_LECTURE = 18
# Files whose bytes determine generation and parsing. Any change after freezing halts the production queue.
CODE_FILES = ["scripts/run_inference.py", "scripts/pilot_infer.py", "src/slidechain_rev/parser_v2.py", "src/slidechain_rev/metrics.py", "src/slidechain_rev/__init__.py",
              "configs/prompt_spec_v1_1.json", "data_manifests/pilot_checkpoints.json", "data_manifests/original_sha256.tsv",
              "data_manifests/myenv_pip_freeze_2026-10-28.txt"]
MODELS = {  # model -> GPU requirement validated in qualification (docs/14 §2)
    "OpenGVLab/InternVL3-14B": {"n_gpus": 3, "peak_gib_qualification": 16.2},
    "Qwen/Qwen2-VL-7B-Instruct": {"n_gpus": 1, "peak_gib_qualification": 16.0},
    "Qwen/Qwen3-VL-4B-Instruct": {"n_gpus": 1, "peak_gib_qualification": 8.8},
    "llava-hf/llava-onevision-qwen2-7b-ov-hf": {"n_gpus": 1, "peak_gib_qualification": 16.4},
}


def sha(p):
    return hashlib.sha256(open(os.path.join(ROOT, p), "rb").read()).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def slides(lec):
    d = os.path.join(SOURCE_ROOT, f"Lecture {lec}", "Images")
    return sorted(int(m.group(1)) for f in os.listdir(d) if (m := re.match(r"^Slide(\d+)\.jpe?g$", f, re.I)))


def main(out):
    if os.path.exists(out):
        sys.exit(f"refusing to overwrite frozen config {out}")
    ck = json.load(open(os.path.join(ROOT, "data_manifests/pilot_checkpoints.json")))["models"]
    lectures = {lec: len(slides(lec)) for lec in range(1, 24)}
    remaining = [lec for lec in lectures if lec != QUAL_LECTURE]
    cfg = {
        "config_schema": "slidechain-production-config-v1",
        "protocol": "docs/12 v2 (frozen inference protocol)", "metrics_spec": "docs/04 v1.0 (METRICS_VERSION 1.0.0)",
        "runner_version": "run-inference-1.0.0", "parser_version": "parser-v2.1.0",
        "prompt_spec": "configs/prompt_spec_v1_1.json",
        "decoding": {"max_new_tokens": 1536, "do_sample": False, "num_beams": 1, "temperature": None, "top_p": None, "top_k": None,
                     "repetition_penalty": 1.0, "use_cache": True},
        "seed": 20261028, "dtype": "bfloat16", "image_preprocessing": "native/official per model (docs/12 §1)",
        "models": {m: {"revision": ck[m]["revision"], **MODELS[m],
                       "weights_sha256": {k: v["sha256"] for k, v in sorted(ck[m]["files"].items()) if k.endswith(".safetensors")}}
                   for m in MODELS},
        "tasks": ["concepts", "triples"],
        "slides_per_lecture": {str(k): v for k, v in lectures.items()},
        "qualification": {"lecture": QUAL_LECTURE, "run": "results/runs/qual_L18_v1_1", "attempts": 8 * lectures[QUAL_LECTURE],
                          "reused": True},
        "production_lectures": remaining,
        "production_attempts": 8 * sum(lectures[l] for l in remaining),
        "dataset_attempts": 8 * sum(lectures.values()),
        "production_run_root": "results/runs/prod_v2",
        "gpu_policy": "InternVL3-14B on 3 GPUs (layer split, one process); other models one process per GPU; never two models on one GPU",
        "recovery_policy": "docs/12 §1: no automatic retries; interrupted attempts re-run as attempt n+1 and reported separately",
        "code_sha256": {p: sha(p) for p in CODE_FILES},
        "environment": {"python": "/scratch/manikm/myenv/bin/python", "transformers_commit": "f065e402", "torch": "2.5.1+cu121",
                        "HF_HOME": "/scratch/manikm/huggingface_cache", "offline": True},
        "frozen_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    assert cfg["dataset_attempts"] == 8936 and cfg["production_attempts"] == 8496, (cfg["dataset_attempts"], cfg["production_attempts"])
    json.dump(cfg, open(out, "w"), indent=1, sort_keys=True)
    digest = hashlib.sha256(canonical(cfg)).hexdigest()
    open(out + ".sha256", "w").write(f"{digest}  canonical-json({os.path.basename(out)})\n")
    print(digest)


if __name__ == "__main__":
    main(sys.argv[1])
