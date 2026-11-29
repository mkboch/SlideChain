"""Parse-quality audit of original per-slide outputs (read-only over the source root).

Usage: python -I scripts/parse_audit.py /scratch/manikm results/parse_audit
Outputs: records.csv (one row per lecture/slide/model/task), status_by_model_task.csv, run_provenance.json
"""
import collections
import csv
import hashlib
import json
import os
import platform
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from slidechain_rev.loader import (  # noqa: E402
    LEGACY_FOUR_MODELS, LOADER_VERSION, STATUSES, discover_slides, iter_records, unexpected_output_files,
)

ALL_MODELS = LEGACY_FOUR_MODELS + ("OpenGVLab/InternVL3-8B", "HuggingFaceM4/idefics2-8b", "Qwen/Qwen3-VL-2B-Instruct")


def file_sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main(root, out):
    os.makedirs(out, exist_ok=True)
    cnt = collections.Counter()
    closed = collections.Counter()
    with open(os.path.join(out, "records.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["lecture", "slide", "model", "task", "status", "n_legacy_items",
                    "completion_chars", "completion_closed", "raw_item_markers", "prompt_echoed"])
        for r in iter_records(root, models=ALL_MODELS):
            w.writerow([r.lecture, r.slide, r.model, r.task, r.status, len(r.items),
                        r.completion_chars, r.completion_closed, r.raw_item_markers, r.prompt_echoed])
            cnt[(r.model, r.task, r.status)] += 1
            if r.completion_closed is not None:
                closed[(r.model, r.task, r.completion_closed)] += 1
    with open(os.path.join(out, "status_by_model_task.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "task", "in_legacy_four", *STATUSES, "n_total",
                    "usable_complete_container", "completion_complete_json", "completion_incomplete_json"])
        for m in ALL_MODELS:
            for t in ("concepts", "triples"):
                row = [cnt[(m, t, s)] for s in STATUSES]
                w.writerow([m, t, m in LEGACY_FOUR_MODELS, *row, sum(row),
                            cnt[(m, t, "ok_nonempty")] + cnt[(m, t, "accepted_empty")],
                            closed[(m, t, True)], closed[(m, t, False)]])
    stray = unexpected_output_files(root, models=ALL_MODELS)
    prov = {
        "experiment_id": "parse_audit_v1",
        "loader_version": LOADER_VERSION,
        "code_sha256": {p: file_sha(os.path.join(HERE, "..", p)) for p in
                        ("src/slidechain_rev/loader.py", "scripts/parse_audit.py")},
        "input_manifest_sha256": file_sha(os.path.join(HERE, "..", "data_manifests", "original_sha256.tsv")),
        "source_root": root,
        "n_slides": len(discover_slides(root)),
        "stray_output_files": stray,
        "command": " ".join([os.path.basename(sys.executable), "-I", *sys.argv]),
        "python": platform.python_version(),
        "host": platform.node(),
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "random_seed": None,
        "notes": "No reparsing of raw text; completion_closed and raw_item_markers are diagnostics only.",
    }
    json.dump(prov, open(os.path.join(out, "run_provenance.json"), "w"), indent=2)
    print(json.dumps({k: prov[k] for k in ("n_slides", "timestamp_utc")}), "stray:", len(stray))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
