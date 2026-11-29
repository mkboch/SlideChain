"""Aggregate pilot generation records into content-free tables (counts, statuses, timings, memory).

Usage: python -I scripts/pilot_summary.py OUT_DIR EXP_DIR [EXP_DIR ...]   (records with the same model/slide/task/max_new_tokens
in a later EXP_DIR replace earlier ones; every source file is listed in OUT_DIR/sources.csv)
Writes <exp>/summary_generations.csv (one row per generation) and <exp>/summary_by_model.csv. Also computes descriptive
exact-match agreement across models per slide/task (spec v1.0) — DESCRIPTIVE PILOT VALUES ONLY (n = 5 slides).
"""
import collections
import csv
import glob
import re
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from slidechain_rev.metrics import Ineligible, concept_key, item_set, slide_agreement, triple_key  # noqa: E402

MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct",
          "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
OK = ("ok_nonempty", "ok_empty")


def loop_diagnostic(text):
    """Diagnostic only (never used to extract items): complete flat {...} objects in the answer and the max repeat count."""
    objs = re.findall(r"\{[^{}]*\}", text or "")
    c = collections.Counter(objs)
    return len(objs), (max(c.values()) if c else 0)


def main(out, *exps):
    os.makedirs(out, exist_ok=True)
    chosen = {}
    for exp in exps:
        for f in sorted(glob.glob(os.path.join(exp, "generations", "*", "*.json"))):
            if f.endswith("run_meta.json"):
                continue
            r = json.load(open(f))
            chosen[(r["model"], r["lecture"], r["slide"], r["task"], r["max_new_tokens"])] = (f, r)
    with open(os.path.join(out, "sources.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["model", "lecture", "slide", "task", "max_new_tokens", "source_file"])
        for k, (f, _) in sorted(chosen.items(), key=lambda kv: str(kv[0])):
            w.writerow([*k, os.path.relpath(f)])
    rows = []
    for f, r in chosen.values():
        p = r.get("parse", {})
        n_obj, max_rep = loop_diagnostic(r.get("answer_text"))
        rows.append({
            "model": r["model"], "lecture": r["lecture"], "slide": r["slide"], "category": r["pilot_category"], "task": r["task"],
            "max_new_tokens": r["max_new_tokens"], "generation_status": r["generation_status"], "stop_reason": r.get("stop_reason"),
            "input_tokens": r.get("input_token_count"), "image_tokens": (r.get("preprocessing") or {}).get("image_tokens"),
            "generated_tokens": r.get("generated_token_count"), "generate_seconds": r.get("generate_seconds"),
            "tokens_per_second": r.get("tokens_per_second"), "peak_mem_gib_max": max(r.get("peak_mem_gib_per_gpu") or [0]),
            "nonfinite_logit_steps": r.get("nonfinite_logit_steps"), "parse_status": p.get("status"),
            "wrappers_removed": "|".join(p.get("wrappers_removed", [])), "n_items_raw": p.get("n_items_raw"),
            "n_items_schema_valid": p.get("n_items_schema_valid"), "n_ungrounded": p.get("n_ungrounded"),
            "n_category_violations": p.get("n_category_violations"), "n_predicate_violations": p.get("n_predicate_violations"),
            "n_evidence_not_in_transcript": p.get("n_evidence_not_in_transcript"),
            "n_modalities_invalid": p.get("n_modalities_invalid"), "extra_keys": "|".join(p.get("extra_top_level_keys", []) or []),
            "diag_flat_objects": n_obj, "diag_max_repeat": max_rep,
            "error": r.get("error", ""), "_items": p.get("items", []),
        })
    rows.sort(key=lambda r: (r["model"], r["task"], r["lecture"], r["slide"], r["max_new_tokens"]))
    # primary = the most common token limit among the sources (the run's protocol limit); other limits are checks
    primary_mnt = collections.Counter(r["max_new_tokens"] for r in rows).most_common(1)[0][0]
    primary = [r for r in rows if r["max_new_tokens"] == primary_mnt]
    with open(os.path.join(out, "summary_generations.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=[k for k in rows[0] if not k.startswith("_")])
        w.writeheader()
        w.writerows([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows])
    by = []
    for m in MODELS:
        for t in ("concepts", "triples"):
            rs = [r for r in primary if r["model"] == m and r["task"] == t]
            if not rs:
                continue
            gt = [r["generated_tokens"] for r in rs if r["generated_tokens"] is not None]
            val = [r for r in rs if r["parse_status"] in OK]
            sv = sum(r["n_items_schema_valid"] or 0 for r in val)
            by.append({"model": m, "task": t, "n": len(rs),
                       "completed_eos": sum(r["generation_status"] == "completed_eos" for r in rs),
                       "hit_token_limit": sum(r["generation_status"] == "hit_token_limit" for r in rs),
                       "generation_error": sum(r["generation_status"] == "generation_error" for r in rs),
                       "parse_ok_nonempty": sum(r["parse_status"] == "ok_nonempty" for r in rs),
                       "parse_ok_empty": sum(r["parse_status"] == "ok_empty" for r in rs),
                       "parse_failed": len(rs) - len(val),
                       "parse_truncated": sum(r["parse_status"] == "truncated" for r in rs),
                       "parse_invalid_json": sum(r["parse_status"] == "invalid_json" for r in rs),
                       "parse_schema_invalid": sum(r["parse_status"] == "schema_invalid" for r in rs),
                       "repetition_loop_suspected": sum(r["diag_max_repeat"] >= 5 for r in rs),
                       "code_fence_wrapped": sum("code_fence" in r["wrappers_removed"] for r in rs),
                       "gen_tokens_median": statistics.median(gt) if gt else None, "gen_tokens_max": max(gt) if gt else None,
                       "items_schema_valid_total": sv,
                       "items_ungrounded_total": sum(r["n_ungrounded"] or 0 for r in val),
                       "items_category_or_predicate_violations": sum((r["n_category_violations"] or 0) + (r["n_predicate_violations"] or 0) for r in val),
                       "items_evidence_not_in_transcript": sum(r["n_evidence_not_in_transcript"] or 0 for r in val),
                       "items_modalities_invalid": sum(r["n_modalities_invalid"] or 0 for r in val),
                       "gen_seconds_median": statistics.median([r["generate_seconds"] for r in rs if r["generate_seconds"]]) if gt else None,
                       "tok_per_s_median": statistics.median([r["tokens_per_second"] for r in rs if r["tokens_per_second"]]) if gt else None,
                       "peak_mem_gib_max": max(r["peak_mem_gib_max"] for r in rs),
                       "nonfinite_steps_total": sum(r["nonfinite_logit_steps"] or 0 for r in rs)})
    with open(os.path.join(out, "summary_by_model.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(by[0]))
        w.writeheader()
        w.writerows(by)
    # descriptive exact-match agreement (spec v1.0), schema-valid item sets
    agree = []
    for t, kf in (("concepts", concept_key), ("triples", triple_key)):
        for key in sorted({(r["lecture"], r["slide"]) for r in primary}):
            obs = {}
            for m in MODELS:
                r = next((x for x in primary if x["model"] == m and x["task"] == t and (x["lecture"], x["slide"]) == key), None)
                if r is None:
                    obs[m] = Ineligible("missing")
                elif r["parse_status"] not in OK:
                    obs[m] = Ineligible(r["parse_status"] or r["generation_status"])
                else:
                    obs[m] = item_set([i for i in r["_items"] if i.get("schema_valid")], kf)[0]
            a = slide_agreement(obs, MODELS)
            agree.append({"task": t, "lecture": key[0], "slide": key[1], "n_models_eligible": a.n_models_eligible, "n_pairs": a.n_pairs,
                          "n_pairs_both_empty": a.n_pairs_both_empty, "dispersion": a.dispersion, "union_breadth": a.union_breadth,
                          "mean_set_size": a.mean_set_size, "support_k2": a.support_share.get(2), "support_k4": a.support_share.get(4),
                          "ineligible": json.dumps(a.ineligible)})
    with open(os.path.join(out, "descriptive_agreement.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(agree[0]))
        w.writeheader()
        w.writerows(agree)
    print(f"{len(rows)} generations summarised")


if __name__ == "__main__":
    main(sys.argv[1], *sys.argv[2:])
