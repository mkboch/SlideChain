"""POST-HOC (not pre-registered) direct comparison of M_transcript_only vs M_blank_image, modality ablation v1.

Why: docs/27 v1 inferred that a missing image and a blank image "behave almost the same" from similar mean distances of each condition to
M_combined. Similar distances to a third condition do not show that the two conditions produce the same item sets. This script measures
the two conditions against each other directly. It reuses the pre-registered analyzer's loader, item identity (metric spec v1.0: concepts by
normalized term, triples by normalized s-p-o; empty-empty distance 0), eligibility rule (ok_nonempty | ok_empty) and lecture-cluster bootstrap
(B = 2000, seed 20261028). Reads only existing raw ablation records; no generation.

Outputs (results/modality_ablation/v1_posthoc/, content-free aggregates):
  transcript_vs_blank.csv  per model x task x content type:
     direct    slides eligible in BOTH M_transcript_only and M_blank_image: mean Jaccard distance (CI), share identical sets,
               mean item-count difference blank - transcript (CI); denominators: slides, eligible in each, eligible in both, excluded
     matched   slides eligible in all three of M_combined, M_transcript_only, M_blank_image: d(T,C), d(B,C), d(T,B) and the paired
               difference d(T,C) - d(B,C), each with CI, so the distances to M_combined are compared on the same slides
  provenance.json          inputs (tree digest of the raw records read), script hash, settings
Usage: python3 -I scripts/analyze_modality_direct_pairs.py
"""
import csv
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_modality_ablation as A  # noqa: E402  (pre-registered analyzer: loader, keys, eligibility, bootstrap)

OUT = os.path.join(A.ROOT, "results/modality_ablation/v1_posthoc")
T, BL, C = "M_transcript_only", "M_blank_image", "M_combined"


def main():
    man = {(int(r["lecture"]), int(r["slide"])): r for r in csv.DictReader(open(A.SAMPLE)) if r["role"] == "analysis"}
    ctype = {k: v["content_type"] for k, v in man.items()}
    in_ct = lambda k, ct: ct == "all" or ctype[k] == ct  # noqa: E731
    D = {c: A.load_dir(os.path.join(A.RUNS, c, "annotation161")) for c in (C, T, BL)}
    el = lambda r: r is not None and A.status(r) in A.ELIG  # noqa: E731
    rows = []
    for m in A.MODELS:
        for t in A.TASKS:
            rec = {c: {k[:2]: r for k, r in D[c].items() if k[2] == m and k[3] == t and k[:2] in man} for c in D}
            for ct in A.CTYPES:
                ks = [k for k in sorted(man) if in_ct(k, ct)]
                both = [k for k in ks if el(rec[T].get(k)) and el(rec[BL].get(k))]
                drows = [{"lecture": k[0], "d": A.jaccard_distance(A.iset(rec[T][k]), A.iset(rec[BL][k])),
                          "same": A.iset(rec[T][k]) == A.iset(rec[BL][k]), "dn": len(A.valid(rec[BL][k])) - len(A.valid(rec[T][k]))} for k in both]
                bd, bn = A.boot_mean(drows, lambda x: x["d"]), A.boot_mean(drows, lambda x: x["dn"])
                all3 = [k for k in both if el(rec[C].get(k))]
                S = {k: {c: A.iset(rec[c][k]) for c in (C, T, BL)} for k in all3}
                mrows = [{"lecture": k[0], "tc": A.jaccard_distance(S[k][T], S[k][C]), "bc": A.jaccard_distance(S[k][BL], S[k][C]),
                          "tb": A.jaccard_distance(S[k][T], S[k][BL])} for k in all3]
                for x in mrows:
                    x["diff"] = x["tc"] - x["bc"]
                mb = {f: A.boot_mean(mrows, lambda x, f=f: x[f]) for f in ("tc", "bc", "tb", "diff")}
                rows.append({
                    "model": m, "task": t, "content_type": ct, "n_slides": len(ks),
                    "n_eligible_transcript_only": sum(el(rec[T].get(k)) for k in ks), "n_eligible_blank_image": sum(el(rec[BL].get(k)) for k in ks),
                    "n_both_eligible": len(both), "n_excluded_either_ineligible": len(ks) - len(both),
                    "direct_mean_jaccard_distance": bd.get("point"), "direct_ci_low": bd.get("ci_low"), "direct_ci_high": bd.get("ci_high"),
                    "direct_share_identical_sets": A.mean([x["same"] for x in drows]),
                    "direct_mean_delta_items_blank_minus_transcript": bn.get("point"), "delta_ci_low": bn.get("ci_low"), "delta_ci_high": bn.get("ci_high"),
                    "n_all_three_eligible": len(all3),
                    "matched_d_transcript_vs_combined": mb["tc"].get("point"), "matched_tc_ci_low": mb["tc"].get("ci_low"), "matched_tc_ci_high": mb["tc"].get("ci_high"),
                    "matched_d_blank_vs_combined": mb["bc"].get("point"), "matched_bc_ci_low": mb["bc"].get("ci_low"), "matched_bc_ci_high": mb["bc"].get("ci_high"),
                    "matched_d_transcript_vs_blank": mb["tb"].get("point"), "matched_tb_ci_low": mb["tb"].get("ci_low"), "matched_tb_ci_high": mb["tb"].get("ci_high"),
                    "matched_diff_tc_minus_bc": mb["diff"].get("point"), "matched_diff_ci_low": mb["diff"].get("ci_low"), "matched_diff_ci_high": mb["diff"].get("ci_high"),
                })
    os.makedirs(OUT, exist_ok=True)
    A.OUT = OUT
    A.write("transcript_vs_blank.csv", rows)
    files = sorted(os.path.join(A.RUNS, c, "annotation161", "generations", d, f) for c in (C, T, BL)
                   for d in os.listdir(os.path.join(A.RUNS, c, "annotation161", "generations"))
                   for f in os.listdir(os.path.join(A.RUNS, c, "annotation161", "generations", d)))
    tree = hashlib.sha256("".join(f"{A.sha(p)}  {os.path.relpath(p, A.ROOT)}\n" for p in files).encode()).hexdigest()
    prov = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "status": "POST-HOC, not pre-registered",
            "reason": "direct test of the docs/27 v1 inference that M_transcript_only and M_blank_image behave almost identically",
            "conditions": [T, BL, C], "models": A.MODELS, "excluded_model": "OpenGVLab/InternVL3-14B (not run; 2-GPU cap)",
            "sample": os.path.relpath(A.SAMPLE, A.ROOT), "sample_sha256": A.sha(A.SAMPLE), "raw_records_read": len(files),
            "raw_records_tree_sha256": tree, "tree_definition": "SHA-256 over '<sha256>  <relpath>\\n' lines of every generation file read, sorted",
            "item_identity": "metric spec v1.0 (concepts: normalized term; triples: normalized s-p-o; empty-empty distance 0)",
            "eligibility": sorted(A.ELIG), "bootstrap": {"B": A.B, "seed": A.SEED, "cluster": "lecture"},
            "script_sha256": A.sha(os.path.abspath(__file__)), "analyzer_sha256": A.sha(os.path.join(A.ROOT, "scripts/analyze_modality_ablation.py")),
            "outputs_sha256": {"transcript_vs_blank.csv": A.sha(os.path.join(OUT, "transcript_vs_blank.csv"))}}
    json.dump(prov, open(os.path.join(OUT, "provenance.json"), "w"), indent=1)
    print(json.dumps({"rows": len(rows), "raw_records_read": len(files)}))


if __name__ == "__main__":
    main()
