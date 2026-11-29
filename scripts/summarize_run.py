"""Model x task summary of a production run (results/runs/<exp>), with layered outcome accounting.
Writes <run>/summary/{by_model_task.csv, per_generation.csv, length_distribution.csv, run_summary.json}. Content-free.
Usage: python3 -I scripts/summarize_run.py results/runs/qual_L18_v1_1
"""
import collections
import csv
import glob
import json
import os
import statistics
import sys

MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))] if xs else None


def main(run):
    out = os.path.join(run, "summary")
    os.makedirs(out, exist_ok=True)
    recs = [json.load(open(f)) for f in sorted(glob.glob(os.path.join(run, "generations", "*", "L*.json")))]
    per = []
    for r in recs:
        p = r.get("parse") or {}
        L = p.get("layers") or {}
        per.append({"model": r["model"], "task": r["task"], "lecture": r["lecture"], "slide": r["slide"], "attempt": r.get("attempt_number"),
                    "harness_ok": r["generation_status"] != "generation_error", "error_class": r.get("error_class", ""),
                    "complete_eos": r["generation_status"] == "completed_eos", "hit_limit": r["generation_status"] == "hit_token_limit",
                    "json_valid": bool(L.get("json_valid")), "schema_valid": bool(L.get("schema_valid")), "parse_status": p.get("status"),
                    "n_items_raw": p.get("n_items_raw", 0), "n_schema_valid": p.get("n_items_schema_valid", 0),
                    "n_permitted": L.get("n_items_permitted_type", 0), "n_grounded": L.get("n_items_transcript_grounded", 0),
                    "n_type_violations": (p.get("n_category_violations") or 0) + (p.get("n_predicate_violations") or 0),
                    "n_duplicates": p.get("n_duplicate_items", 0), "exceeds_cap": bool(p.get("exceeds_item_cap")),
                    "loop_suspected": (r.get("diag_max_repeat") or 0) >= 5, "empty_extraction": p.get("status") == "ok_empty",
                    "gen_tokens": r.get("generated_token_count"), "input_tokens": r.get("input_token_count"),
                    "image_tokens": (r.get("preprocessing") or {}).get("image_tokens"), "gen_s": r.get("generate_seconds"),
                    "peak_gib": max(r.get("peak_mem_gib_per_gpu") or [0]), "nonfinite": r.get("nonfinite_logit_steps")})
    with open(os.path.join(out, "per_generation.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(per[0]))
        w.writeheader()
        w.writerows(per)
    rows, lens = [], []
    for m in MODELS:
        for t in ("concepts", "triples"):
            g = [x for x in per if x["model"] == m and x["task"] == t]
            if not g:
                continue
            gt = [x["gen_tokens"] for x in g if x["gen_tokens"] is not None]
            sv = sum(x["n_schema_valid"] for x in g)
            rows.append({"model": m, "task": t, "attempts": len(g), "first_attempt": sum(x["attempt"] == 1 for x in g),
                         "harness_ok": sum(x["harness_ok"] for x in g), "harness_errors": sum(not x["harness_ok"] for x in g),
                         "complete_eos": sum(x["complete_eos"] for x in g), "hit_token_limit": sum(x["hit_limit"] for x in g),
                         "json_valid": sum(x["json_valid"] for x in g), "schema_valid": sum(x["schema_valid"] for x in g),
                         "ok_empty_extraction": sum(x["empty_extraction"] for x in g),
                         "invalid_json_normal_stop": sum(x["parse_status"] == "invalid_json" for x in g),
                         "schema_invalid": sum(x["parse_status"] == "schema_invalid" for x in g),
                         "loop_suspected": sum(x["loop_suspected"] for x in g), "exceeds_item_cap": sum(x["exceeds_cap"] for x in g),
                         "items_schema_valid": sv, "items_type_violations": sum(x["n_type_violations"] for x in g),
                         "type_violation_rate": round(sum(x["n_type_violations"] for x in g) / sv, 4) if sv else None,
                         "items_transcript_grounded": sum(x["n_grounded"] for x in g),
                         "grounded_rate": round(sum(x["n_grounded"] for x in g) / sv, 4) if sv else None,
                         "items_duplicates": sum(x["n_duplicates"] for x in g),
                         "items_per_valid_gen_median": statistics.median([x["n_schema_valid"] for x in g if x["schema_valid"]]) if any(x["schema_valid"] for x in g) else None,
                         "gen_tokens_p50": pct(gt, .5), "gen_tokens_p95": pct(gt, .95), "gen_tokens_max": max(gt) if gt else None,
                         "eos_gen_tokens_max": max([x["gen_tokens"] for x in g if x["complete_eos"]], default=None),
                         "n_eos_over_1024": sum(1 for x in g if x["complete_eos"] and x["gen_tokens"] > 1024),
                         "n_eos_over_1280": sum(1 for x in g if x["complete_eos"] and x["gen_tokens"] > 1280),
                         "input_tokens_max": max(x["input_tokens"] or 0 for x in g),
                         "image_tokens_min": min(x["image_tokens"] or 0 for x in g), "image_tokens_max": max(x["image_tokens"] or 0 for x in g),
                         "gen_seconds_total": round(sum(x["gen_s"] or 0 for x in g), 1),
                         "gen_seconds_p50": pct([x["gen_s"] for x in g if x["gen_s"]], .5),
                         "peak_gib_max": max(x["peak_gib"] for x in g), "nonfinite_steps": sum(x["nonfinite"] or 0 for x in g),
                         "semantic_correctness": "not_assessed"})
            for b in range(0, 1537, 128):
                lens.append({"model": m, "task": t, "bin_start": b, "n": sum(1 for x in gt if b <= x < b + 128)})
    with open(os.path.join(out, "by_model_task.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out, "length_distribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(lens[0]))
        w.writeheader()
        w.writerows(lens)
    json.dump({"run": run, "n_generations": len(per), "by_model_task": rows}, open(os.path.join(out, "run_summary.json"), "w"), indent=1)
    for r in rows:
        print(r["model"].split("/")[1][:16].ljust(17), r["task"][:4], {k: r[k] for k in ("attempts", "harness_errors", "hit_token_limit",
              "json_valid", "schema_valid", "ok_empty_extraction", "loop_suspected", "exceeds_item_cap", "type_violation_rate",
              "grounded_rate", "gen_tokens_p95", "eos_gen_tokens_max", "gen_seconds_total", "peak_gib_max")})


if __name__ == "__main__":
    main(sys.argv[1])
