"""Resolve and verify cached HF checkpoints for the four pilot models (read-only over the HF cache).

For every file in the resolved snapshot: SHA-256 of its bytes. For LFS blobs (safetensors) the HF cache names the blob by its
SHA-256, so the computed hash is checked against the blob name. Also records dtype in config.json, generation_config.json,
and whether a chat template is shipped.

Usage: python -I scripts/checkpoint_manifest.py data_manifests/pilot_checkpoints.json
"""
import hashlib
import json
import os
import sys
import time

CACHE = os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface"))
MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct",
          "llava-hf/llava-onevision-qwen2-7b-ov-hf"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 24):
            h.update(chunk)
    return h.hexdigest()


def main(out):
    result = {"cache": CACHE, "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "models": {}}
    for mid in MODELS:
        base = os.path.join(CACHE, "models--" + mid.replace("/", "--"))
        rev = open(os.path.join(base, "refs", "main")).read().strip()
        snap = os.path.join(base, "snapshots", rev)
        files, mismatches = {}, []
        for root, _, names in os.walk(snap):
            for fn in sorted(names):
                p = os.path.join(root, fn)
                rel = os.path.relpath(p, snap)
                blob = os.path.basename(os.path.realpath(p))
                digest = sha256(p)
                is_lfs = len(blob) == 64 and all(c in "0123456789abcdef" for c in blob)
                if is_lfs and digest != blob:
                    mismatches.append(rel)
                files[rel] = {"sha256": digest, "bytes": os.path.getsize(p), "lfs_blob_verified": is_lfs and digest == blob}
        cfg = json.load(open(os.path.join(snap, "config.json")))
        gen = os.path.join(snap, "generation_config.json")
        result["models"][mid] = {
            "revision": rev,
            "snapshot_path": snap,
            "config_dtype": cfg.get("torch_dtype") or cfg.get("dtype") or (cfg.get("text_config") or {}).get("torch_dtype"),
            "architectures": cfg.get("architectures"),
            "generation_config": json.load(open(gen)) if os.path.exists(gen) else None,
            "chat_template_file": [f for f in files if f in ("chat_template.json", "chat_template.jinja")],
            "tokenizer_config_has_chat_template": "chat_template" in json.load(open(os.path.join(snap, "tokenizer_config.json"))),
            "weights_total_bytes": sum(v["bytes"] for k, v in files.items() if k.endswith(".safetensors")),
            "lfs_hash_mismatches": mismatches,
            "files": files,
        }
        print(mid, rev, "mismatches:", mismatches, flush=True)
    json.dump(result, open(out, "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
