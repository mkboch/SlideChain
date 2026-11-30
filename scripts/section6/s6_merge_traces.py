"""Section VI (e): merge the registry traces with independent (Python, norm-v1) semantic differences; per-condition summaries;
figure-ready data. Inputs: $SLIDECHAIN_WORK/section6/traces/*.csv|json (from chain/section6/version_trace.js), the private
records they reference, and $SLIDECHAIN_SECTION6_OUT/alternative_generation_{semantic_differences,inventory}.csv.
Run: python scripts/section6/s6_merge_traces.py"""
from __future__ import annotations

import collections
import csv
import json
import os
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "analysis" / "independent_recalculation"))
from common import WORK, jaccard_distance, norm, norm_pred, read_csv, write_csv  # noqa: E402

W = WORK / "section6"
OUT = Path(os.environ.get("SLIDECHAIN_SECTION6_OUT", REPO / "results" / "section6"))

SHORT = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B",
         "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B", "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}
ELIG = ("ok_nonempty", "ok_empty")
B = lambda x: str(x).strip().lower() == "true"  # JS writes lower-case booleans, Python CSVs "True"


def sets(rec):
    c, t = rec["tasks"]["concepts"], rec["tasks"]["triples"]
    return (frozenset(norm(i["term"]) for i in c.get("items", []) if norm(i.get("term"))),
            frozenset((norm(i["s"]), norm_pred(i["p"]), norm(i["o"])) for i in t.get("items", [])), c.get("parse_status"), t.get("parse_status"))


def main():
    # ---------------------------------------------------------------- alternative generations
    tr = read_csv(W / "traces/alternative_generation_traces.csv")
    sd = {(r["lecture"], r["slide"], r["model_short"]): r for r in read_csv(OUT / "alternative_generation_semantic_differences.csv")}
    rows = []
    for r in tr:
        later = int(r["compared_versions"].split("->")[1])
        d = sd[(r["lecture"], r["slide"], SHORT[r["model"]])]
        is_rev = r["kind_later"] == "Revision"
        py_changed = d["semantic_output_changed_any_task"] == "True" if is_rev else False
        rows.append({**{k: v for k, v in r.items() if k != "trace_set"}, "model_short": SHORT[r["model"]], "pair_type": f"Initial->{r['kind_later']}",
                     "python_semantic_change": py_changed, "js_python_semantic_change_agree": B(r["T1_semantic_change_recovered"]) == py_changed,
                     "concepts_exact_jaccard_distance": d["concepts_jaccard_distance"] if is_rev else 0.0,
                     "triples_exact_jaccard_distance": d["triples_jaccard_distance"] if is_rev else 0.0,
                     "interpretation": ("committed code-evidence correction: on-chain codeDigest changes, semantic statements unchanged" if not is_rev else
                                        "pre-registered B2_low alternative generation: cause declared in the record derivation block; on-chain only recordHash and codeDigest differ")})
    write_csv(OUT / "version_trace_experiment.csv", rows)
    alt_sum = json.loads((W / "traces/alternative_generation_summary.json").read_text())
    by_pair = collections.Counter((r["pair_type"], B(r["trace_success"]), B(r["T1_semantic_change_recovered"])) for r in rows)
    # ---------------------------------------------------------------- modality
    mods, msum = [], []
    for variant in ("current", "extended"):
        man = {(r["lecture"], r["slide"], r["model"], r["version"]): r for r in read_csv(W / f"modality_manifest_{variant}.tsv", "\t")}
        for r in read_csv(W / f"traces/modality_{variant}_traces.csv"):
            k = int(r["compared_versions"].split("->")[1])
            a = json.loads((W / man[(r["lecture"], r["slide"], r["model"], "1")]["store_path"]).read_text())
            b = json.loads((W / man[(r["lecture"], r["slide"], r["model"], str(k))]["store_path"]).read_text())
            ca, ta, csa, tsa = sets(a)
            cb, tb, csb, tsb = sets(b)
            row = {"variant": variant, "lecture": r["lecture"], "slide": r["slide"], "model_short": SHORT[r["model"]],
                   "initial_condition": "M_combined", "later_condition": r["condition_later"],
                   "onchain_fields_changed": r["T2_onchain_fields_changed"],
                   "inputsDigest_changed": "inputsDigest" in r["T2_onchain_fields_changed"], "promptDigest_changed": "promptDigest" in r["T2_onchain_fields_changed"],
                   "codeDigest_changed": "codeDigest" in r["T2_onchain_fields_changed"],
                   "condition_change_visible_onchain": r["T2_onchain_fields_changed"] != "none",
                   "condition_change_visible_in_committed_record": "condition" in r["T2_record_declares_derivation"],
                   "concepts_both_eligible": csa in ELIG and csb in ELIG, "triples_both_eligible": tsa in ELIG and tsb in ELIG,
                   "concepts_exact_jaccard_distance": jaccard_distance(ca, cb), "triples_exact_jaccard_distance": jaccard_distance(ta, tb),
                   "concepts_added": len(cb - ca), "concepts_removed": len(ca - cb), "triples_added": len(tb - ta), "triples_removed": len(ta - tb),
                   "status_initial": f"{csa}/{tsa}", "status_later": f"{csb}/{tsb}",
                   "python_semantic_change": ca != cb or ta != tb or csa != csb or tsa != tsb,
                   "js_semantic_change": B(r["T1_semantic_change_recovered"]),
                   "trace_success": B(r["trace_success"])}
            row["js_python_semantic_change_agree"] = row["python_semantic_change"] == row["js_semantic_change"]
            mods.append(row)
        for cond in ("M_image_only", "M_transcript_only", "M_blank_image"):
            for m in ["ALL"] + sorted({x["model_short"] for x in mods}):
                rs = [x for x in mods if x["variant"] == variant and x["later_condition"] == cond and (m == "ALL" or x["model_short"] == m)]
                if not rs:
                    continue
                ce = [x for x in rs if x["concepts_both_eligible"]]
                te = [x for x in rs if x["triples_both_eligible"]]
                msum.append({"variant": variant, "comparison": f"M_combined -> {cond}", "model": m, "n_pairs": len(rs),
                             "trace_success": sum(x["trace_success"] for x in rs),
                             "condition_change_visible_onchain": sum(x["condition_change_visible_onchain"] for x in rs),
                             "inputsDigest_changed": sum(x["inputsDigest_changed"] for x in rs), "promptDigest_changed": sum(x["promptDigest_changed"] for x in rs),
                             "codeDigest_changed": sum(x["codeDigest_changed"] for x in rs),
                             "condition_declared_in_committed_record": sum(x["condition_change_visible_in_committed_record"] for x in rs),
                             "semantic_output_changed": sum(x["python_semantic_change"] for x in rs),
                             "concepts_n_both_eligible": len(ce), "concepts_mean_exact_distance": statistics.fmean(float(x["concepts_exact_jaccard_distance"]) for x in ce) if ce else None,
                             "triples_n_both_eligible": len(te), "triples_mean_exact_distance": statistics.fmean(float(x["triples_exact_jaccard_distance"]) for x in te) if te else None})
    write_csv(OUT / "modality_version_trace_experiment.csv", mods)
    write_csv(OUT / "modality_version_trace_summary.csv", msum)
    # ---------------------------------------------------------------- figure-ready bridge data (long format)
    fig = []
    for d in read_csv(OUT / "alternative_generation_semantic_differences.csv"):
        for t in ("concepts", "triples"):
            if d[f"{t}_both_eligible"] == "True":
                fig.append({"figure_panel": "a_semantic_change_B2_low", "group": d["model_short"], "task": t, "unit": "subject (slide x model)",
                            "x": d["lecture"], "value_name": "exact_jaccard_distance_initial_vs_revision", "value": d[f"{t}_jaccard_distance"],
                            "value2_name": "guarded_mpnet_distance", "value2": d.get(f"{t}_guarded_mpnet_distance", ""), "n": 1,
                            "source": "alternative_generation_semantic_differences.csv"})
    # panel b: prespecified example = Revision subject with the median concept distance among those where both tasks are eligible
    cand = sorted([d for d in read_csv(OUT / "alternative_generation_semantic_differences.csv") if d["concepts_both_eligible"] == "True" and d["triples_both_eligible"] == "True"],
                  key=lambda d: (float(d["concepts_jaccard_distance"]), int(d["lecture"]), int(d["slide"]), d["model_short"]))
    ex = cand[len(cand) // 2]
    inv = {(r["lecture"], r["slide"], r["model_short"]): r for r in read_csv(OUT / "alternative_generation_inventory.csv")}[(ex["lecture"], ex["slide"], ex["model_short"])]
    for r in rows:
        if (str(r["lecture"]), str(r["slide"]), r["model_short"]) == (ex["lecture"], ex["slide"], ex["model_short"]):
            fig.append({"figure_panel": "b_example_version_history", "group": f"L{ex['lecture']} S{ex['slide']} {ex['model_short']}", "task": "both",
                        "unit": "version pair", "x": r["compared_versions"], "value_name": "onchain_fields_changed", "value": r["T2_onchain_fields_changed"],
                        "value2_name": "concepts_added/removed | triples_added/removed",
                        "value2": f"{r['T1_concepts_added']}/{r['T1_concepts_removed']} | {r['T1_triples_added']}/{r['T1_triples_removed']}",
                        "n": 1, "source": f"version_trace_experiment.csv; history {inv['history']}; checkpoints {r['T4_checkpoint_blocks']}; selection rule: median concept distance among both-task-eligible Revisions"})
    for s in msum:
        if s["model"] == "ALL":
            fig.append({"figure_panel": "c_modality_traceability", "group": s["variant"], "task": "both", "unit": "version pair", "x": s["comparison"],
                        "value_name": "share_condition_change_visible_onchain", "value": s["condition_change_visible_onchain"] / s["n_pairs"],
                        "value2_name": "concepts_mean_exact_distance", "value2": s["concepts_mean_exact_distance"], "n": s["n_pairs"],
                        "source": "modality_version_trace_summary.csv"})
    write_csv(OUT / "BRIDGE_FIGURE_DATA.csv", fig)
    for f in ("alternative_generation_summary.json", "modality_current_summary.json", "modality_extended_summary.json"):
        (OUT / f).write_text((W / "traces" / f).read_text())   # trace and verifier summaries (counts only)
    res = {"alt_traces": len(rows), "alt_trace_success": sum(B(r["trace_success"]) for r in rows),
           "alt_by_pair": {f"{k[0]}|success={k[1]}|semantic={k[2]}": v for k, v in by_pair.items()},
           "alt_js_python_agree": sum(r["js_python_semantic_change_agree"] for r in rows),
           "alt_summary": alt_sum, "modality_traces": len(mods), "modality_js_python_agree": sum(r["js_python_semantic_change_agree"] for r in mods),
           "modality_summary_all": [s for s in msum if s["model"] == "ALL"], "example_subject": {k: ex[k] for k in ("lecture", "slide", "model_short", "concepts_jaccard_distance", "triples_jaccard_distance")},
           "invisible_onchain_by_model_current": {s["model"]: s["n_pairs"] - s["condition_change_visible_onchain"] for s in msum if s["variant"] == "current" and s["comparison"].endswith("M_blank_image")}}
    (OUT / "trace_merge_summary.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
