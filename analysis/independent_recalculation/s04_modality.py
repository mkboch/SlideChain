"""Part 6: modality ablation (pre-registered configs/modality_ablation_v1.json) and the additional-ablation inventory.

Raw records: results/runs/modality_v1/<condition>/annotation161/generations/** (3 models x 4 conditions x 2 tasks x 161
slides). Re-parsed with the independent parser of s01. Bootstrap: the modality protocol uses B = 2000 (seed 20261028,
lecture clusters); the replica uses that, and the independent numpy interval uses B = 10000.
The 161 slides are an input-stratified sample that over-represents high-dispersion/failure strata: NOT representative.
"""
from __future__ import annotations

import collections
import itertools
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, SHORT, Master, boot_numpy, boot_replica, close, jaccard_distance, norm, norm_pred, read_csv, write_csv, write_json
from s01_generation import concept_ok, parse, triple_ok

MOD = OUT / "modality"
CONDS = ["M_combined", "M_image_only", "M_transcript_only", "M_blank_image"]
MODELS3 = ["Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
TASKS = ("concepts", "triples")
CTYPES = ["all", "image_rich", "mathematical", "text_heavy", "other"]
ELIG = ("ok_nonempty", "ok_empty")


def load(p):
    d = json.loads(Path(p).read_text())
    hit = (d.get("generated_token_count") or 0) >= (d.get("max_new_tokens") or 1e9) and d.get("stop_reason") != "eos"
    st, items, _ = parse(d.get("answer_text"), d["task"], hit) if d.get("generation_status") != "harness_error" else ("harness_error", [], False)
    ok = concept_ok if d["task"] == "concepts" else triple_ok
    valid = [it for it in items if ok(it)]
    keys = frozenset(norm(it["term"]) for it in valid) if d["task"] == "concepts" else frozenset((norm(it["s"]), norm_pred(it["p"]), norm(it["o"])) for it in valid)
    return {"lecture": int(d["lecture"]), "slide": int(d["slide"]), "model": d["model"], "task": d["task"], "status": st,
            "stored": (d.get("parse") or {}).get("status"), "hit": hit, "n_valid": len(valid), "set": keys,
            "answer_sha256": d.get("answer_sha256"), "cond_label": d.get("modality_condition"), "gen_s": d.get("generate_seconds"),
            "in_tok": d.get("input_token_count"), "prompt_spec": d.get("prompt_spec_sha256"),
            "image_input": d.get("image_input"), "transcript_input": d.get("transcript_input"),
            "image_tokens": (d.get("modality_guard") or {}).get("image_tokens"),
            "transcript_in_prompt": (d.get("modality_guard") or {}).get("transcript_in_prompt")}


def bmean(rows, f, B=2000):
    by = collections.defaultdict(list)
    for r in rows:
        by[r["lecture"]].append(f(r))
    cl = {k: (sum(v), len(v)) for k, v in by.items()}
    if not cl:
        return {}, {}
    return boot_replica(cl, n_boot=B), boot_numpy(cl, n_boot=10000)


def main():
    M = Master("modality", "scripts/s04_modality.py")
    man = {(int(r["lecture"]), int(r["slide"])): r for r in read_csv(ROOT / "annotations/sampling_manifest_FINAL.csv") if r["role"] == "analysis"}
    assert len(man) == 161

    def in_ct(k, ct):
        return ct == "all" or man[k]["content_type"] == ct

    C = {c: {} for c in CONDS}
    n_files = 0
    for c in CONDS:
        for p in sorted((ROOT / f"results/runs/modality_v1/{c}/annotation161/generations").rglob("*.json")):
            r = load(p)
            n_files += 1
            C[c][(r["lecture"], r["slide"], r["model"], r["task"])] = r
    disagree = sum(r["status"] != r["stored"] for c in CONDS for r in C[c].values())
    label_mismatch = sum(r["cond_label"] != c for c in CONDS for r in C[c].values())

    # ---------------------------------------------------------- validity
    pub_fail = {(r["model"], r["condition"], r["task"]): r for r in read_csv(ROOT / "results/modality_ablation/v1/failures.csv")}
    val = []
    for m in MODELS3:
        for c in CONDS:
            for t in TASKS:
                rs = [r for k, r in C[c].items() if k[2] == m and k[3] == t]
                cnt = collections.Counter(r["status"] for r in rs)
                el = cnt["ok_nonempty"] + cnt["ok_empty"]
                p = pub_fail.get((m, c, t))
                val.append({"model": m, "model_short": SHORT[m], "condition": c, "task": t, "n_expected": 161, "n_records": len(rs),
                            "ok_nonempty": cnt["ok_nonempty"], "ok_empty": cnt["ok_empty"], "truncated": cnt["truncated"],
                            "invalid_json": cnt["invalid_json"], "schema_invalid": cnt["schema_invalid"], "empty_answer": cnt["empty_answer"],
                            "harness_error": cnt["harness_error"], "eligible": el, "eligible_rate": el / len(rs) if rs else None,
                            "failure_rate": 1 - el / len(rs) if rs else None, "truncation_rate": cnt["truncated"] / len(rs) if rs else None,
                            "hit_token_limit": sum(r["hit"] for r in rs),
                            "mean_generate_s": statistics.fmean(r["gen_s"] for r in rs), "mean_input_tokens": statistics.fmean(r["in_tok"] for r in rs),
                            "matches_pipeline": bool(p) and int(p["eligible"]) == el and int(p["n_records"]) == len(rs) and int(p["hit_token_limit"]) == sum(r["hit"] for r in rs)})
    write_csv(MOD / "modality_validity_and_failures.csv", val)

    # ---------------------------------------------------------- density by model x condition x task x content type
    pub_den = {(r["model"], r["condition"], r["task"], r["content_type"]): r for r in read_csv(ROOT / "results/modality_ablation/v1/density.csv")}
    dens = []
    for m in MODELS3:
        for c in CONDS:
            for t in TASKS:
                for ct in CTYPES:
                    el = [r for k, r in C[c].items() if k[2] == m and k[3] == t and r["status"] in ELIG and in_ct(k[:2], ct)]
                    rb, nb = bmean(el, lambda r: r["n_valid"])
                    p = pub_den.get((m, c, t, ct))
                    dens.append({"model": m, "model_short": SHORT[m], "condition": c, "task": t, "content_type": ct, "n_eligible": len(el),
                                 "mean_items": rb.get("point"), "ci_low": rb.get("ci_low"), "ci_high": rb.get("ci_high"),
                                 "ci_low_numpy_B10000": nb.get("ci_low"), "ci_high_numpy_B10000": nb.get("ci_high"),
                                 "mean_unique_keys": statistics.fmean(len(r["set"]) for r in el) if el else None,
                                 "share_empty": statistics.fmean(1.0 if r["status"] == "ok_empty" else 0.0 for r in el) if el else None,
                                 "unit": "schema-valid items per eligible output (as in the pre-registered analysis)",
                                 "matches_pipeline": bool(p) and p["mean_items"] != "" and rb.get("point") is not None and close(float(p["mean_items"]), rb["point"], 1e-5)
                                                     and close(float(p["ci_low"]), rb["ci_low"], 1e-5)})
    write_csv(MOD / "modality_by_model_task.csv", dens)

    # ---------------------------------------------------------- within-model paired (condition vs M_combined)
    pub_w = {(r["model"], r["condition"], r["task"], r["content_type"]): r for r in read_csv(ROOT / "results/modality_ablation/v1/within_model.csv")}
    within, paired_slides = [], []
    for m in MODELS3:
        for t in TASKS:
            base = {k[:2]: r for k, r in C["M_combined"].items() if k[2] == m and k[3] == t}
            for c in CONDS[1:]:
                cur = {k[:2]: r for k, r in C[c].items() if k[2] == m and k[3] == t}
                for ct in CTYPES:
                    both = [(k, cur[k], base[k]) for k in sorted(set(cur) & set(base)) if cur[k]["status"] in ELIG and base[k]["status"] in ELIG and in_ct(k, ct)]
                    rows = [{"lecture": k[0], "slide": k[1], "d": jaccard_distance(a["set"], b["set"]), "same": a["set"] == b["set"], "dn": a["n_valid"] - b["n_valid"]} for k, a, b in both]
                    bd, nbd = bmean(rows, lambda x: x["d"])
                    bn, _ = bmean(rows, lambda x: x["dn"])
                    p = pub_w.get((m, c, t, ct))
                    within.append({"model": m, "model_short": SHORT[m], "condition": c, "versus": "M_combined", "task": t, "content_type": ct,
                                   "n_both_eligible": len(rows), "mean_jaccard_distance": bd.get("point"), "ci_low": bd.get("ci_low"), "ci_high": bd.get("ci_high"),
                                   "ci_low_numpy_B10000": nbd.get("ci_low"), "ci_high_numpy_B10000": nbd.get("ci_high"),
                                   "share_identical_sets": statistics.fmean(x["same"] for x in rows) if rows else None,
                                   "mean_delta_items_condition_minus_combined": bn.get("point"), "delta_ci_low": bn.get("ci_low"), "delta_ci_high": bn.get("ci_high"),
                                   "matches_pipeline": bool(p) and bd.get("point") is not None and close(float(p["mean_jaccard_distance"]), bd["point"], 1e-5)
                                                       and close(float(p["mean_delta_items"]), bn["point"], 1e-5) and int(p["n_both_eligible"]) == len(rows)})
                    if ct == "all":
                        for x in rows:
                            paired_slides.append({"model_short": SHORT[m], "task": t, "condition": c, "versus": "M_combined", "lecture": x["lecture"], "slide": x["slide"],
                                                  "content_type": man[(x["lecture"], x["slide"])]["content_type"], "jaccard_distance": x["d"],
                                                  "identical_sets": x["same"], "delta_items": x["dn"]})
    # transcript-only vs blank-image direct pairs (post hoc)
    pub_tb = {(r["model"], r["task"], r["content_type"]): r for r in read_csv(ROOT / "results/modality_ablation/v1_posthoc/transcript_vs_blank.csv")}
    tvb = []
    for m in MODELS3:
        for t in TASKS:
            T = {k[:2]: r for k, r in C["M_transcript_only"].items() if k[2] == m and k[3] == t}
            Bl = {k[:2]: r for k, r in C["M_blank_image"].items() if k[2] == m and k[3] == t}
            Co = {k[:2]: r for k, r in C["M_combined"].items() if k[2] == m and k[3] == t}
            for ct in CTYPES:
                ks = [k for k in sorted(man) if in_ct(k, ct)]
                both = [k for k in ks if k in T and k in Bl and T[k]["status"] in ELIG and Bl[k]["status"] in ELIG]
                rows = [{"lecture": k[0], "d": jaccard_distance(T[k]["set"], Bl[k]["set"]), "dn": Bl[k]["n_valid"] - T[k]["n_valid"], "same": T[k]["set"] == Bl[k]["set"]} for k in both]
                three = [k for k in both if k in Co and Co[k]["status"] in ELIG]
                r3 = [{"lecture": k[0], "tc": jaccard_distance(T[k]["set"], Co[k]["set"]), "bc": jaccard_distance(Bl[k]["set"], Co[k]["set"]),
                       "tb": jaccard_distance(T[k]["set"], Bl[k]["set"])} for k in three]
                bd, _ = bmean(rows, lambda x: x["d"])
                bdn, _ = bmean(rows, lambda x: x["dn"])
                btc, _ = bmean(r3, lambda x: x["tc"]); bbc, _ = bmean(r3, lambda x: x["bc"]); bdiff, _ = bmean(r3, lambda x: x["tc"] - x["bc"])
                p = pub_tb.get((m, t, ct))
                tvb.append({"model_short": SHORT[m], "model": m, "task": t, "content_type": ct, "n_slides": len(ks), "n_both_eligible": len(rows),
                            "direct_mean_jaccard_distance_transcript_vs_blank": bd.get("point"), "ci_low": bd.get("ci_low"), "ci_high": bd.get("ci_high"),
                            "share_identical_sets": statistics.fmean(x["same"] for x in rows) if rows else None,
                            "mean_delta_items_blank_minus_transcript": bdn.get("point"), "delta_ci_low": bdn.get("ci_low"), "delta_ci_high": bdn.get("ci_high"),
                            "n_all_three_eligible": len(r3), "matched_d_transcript_vs_combined": btc.get("point"), "matched_d_blank_vs_combined": bbc.get("point"),
                            "matched_diff_tc_minus_bc": bdiff.get("point"), "diff_ci_low": bdiff.get("ci_low"), "diff_ci_high": bdiff.get("ci_high"),
                            "matches_pipeline": bool(p) and bd.get("point") is not None and close(float(p["direct_mean_jaccard_distance"]), bd["point"], 1e-5)
                                                and (p["matched_diff_tc_minus_bc"] == "" or close(float(p["matched_diff_tc_minus_bc"]), bdiff["point"], 1e-5))})
    write_csv(MOD / "modality_paired_slide_comparisons.csv", paired_slides)
    write_csv(MOD / "modality_within_model_vs_combined.csv", within)
    write_csv(MOD / "modality_transcript_only_vs_blank_image.csv", tvb)

    # ---------------------------------------------------------- cross-model dispersion per condition (3 models -> 3 pairs)
    pub_x = {(r["condition"], r["task"], r["content_type"]): r for r in read_csv(ROOT / "results/modality_ablation/v1/cross_model.csv")}
    cross = []
    for c in CONDS:
        for t in TASKS:
            for ct in CTYPES:
                rows = []
                for k in sorted(man):
                    rs = [C[c].get((k[0], k[1], m, t)) for m in MODELS3]
                    if in_ct(k, ct) and all(r is not None and r["status"] in ELIG for r in rs):
                        rows.append({"lecture": k[0], "d": statistics.fmean(jaccard_distance(a["set"], b["set"]) for a, b in itertools.combinations(rs, 2))})
                rb, nb = bmean(rows, lambda x: x["d"])
                p = pub_x.get((c, t, ct))
                cross.append({"condition": c, "task": t, "content_type": ct, "n_slides_complete_case_3_models": len(rows),
                              "mean_pairwise_jaccard_distance_3_pairs": rb.get("point"), "ci_low": rb.get("ci_low"), "ci_high": rb.get("ci_high"),
                              "ci_low_numpy_B10000": nb.get("ci_low"), "ci_high_numpy_B10000": nb.get("ci_high"),
                              "matches_pipeline": bool(p) and rb.get("point") is not None and close(float(p["mean_pairwise_jaccard_distance"]), rb["point"], 1e-5)
                                                  and int(p["n_slides_complete_case"]) == len(rows)})
    # ---------------------------------------------------------- frame check vs frozen primary records
    import pickle
    from common import WORK
    prim = pickle.load(open(WORK / "item_sets.pkl", "rb"))
    precs, pitems = prim["records"], prim["items"]
    frame = []
    for m in MODELS3:
        for t in TASKS:
            ks = [k for k in C["M_combined"] if k[2] == m and k[3] == t]
            both = [k for k in ks if C["M_combined"][k]["status"] in ELIG and pitems.get((m, k[0], k[1], t)) is not None]
            rows = [{"lecture": k[0], "d": jaccard_distance(C["M_combined"][k]["set"], pitems[(m, k[0], k[1], t)]["term" if t == "concepts" else "spo"])} for k in both]
            rb, _ = bmean(rows, lambda x: x["d"])
            frame.append({"model_short": SHORT[m], "task": t, "n_pairs": len(ks), "n_both_eligible": len(both),
                          "status_equal": sum(C["M_combined"][k]["status"] == precs[(m, k[0], k[1], t)]["status_recomputed"] for k in ks),
                          "mean_jaccard_distance_combined_vs_primary": rb.get("point"), "ci_low": rb.get("ci_low"), "ci_high": rb.get("ci_high"),
                          "note": "M_combined uses a modality-neutral system text and preamble; differences vs the primary prompt are a PROMPT-FRAMING effect, not a modality effect"})
    write_csv(MOD / "modality_prompt_confounders.csv", frame + [
        {"model_short": "ALL", "task": "both", "note": "M_image_only and M_transcript_only change the input-description preamble as well as the input; M_blank_image keeps the M_combined prompt text byte-identical and only replaces pixels (cleanest image-content contrast). InternVL3-14B was not run (2-GPU cap)."}])
    summ = []
    for c in CONDS:
        for t in TASKS:
            v = [r for r in val if r["condition"] == c and r["task"] == t]
            x = next(r for r in cross if r["condition"] == c and r["task"] == t and r["content_type"] == "all")
            d = [r for r in dens if r["condition"] == c and r["task"] == t and r["content_type"] == "all"]
            summ.append({"figure_id": "Mod-summary", "condition": c, "task": t, "n_attempts": sum(r["n_records"] for r in v),
                         "eligible": sum(r["eligible"] for r in v), "eligible_rate": sum(r["eligible"] for r in v) / sum(r["n_records"] for r in v),
                         "truncated": sum(r["truncated"] for r in v), "invalid_json": sum(r["invalid_json"] for r in v),
                         "mean_items_per_eligible_output_by_model": "; ".join(f"{r['model_short']}={r['mean_items']:.3f} (n={r['n_eligible']})" for r in d),
                         "cross_model_mean_distance": x["mean_pairwise_jaccard_distance_3_pairs"], "cross_model_ci_low": x["ci_low"], "cross_model_ci_high": x["ci_high"],
                         "cross_model_n_slides": x["n_slides_complete_case_3_models"]})
    write_csv(MOD / "modality_condition_summary.csv", summ)
    write_csv(MOD / "modality_cross_model_dispersion.csv", cross)
    write_csv(MOD / "modality_bootstrap_intervals.csv",
              [{"table": "cross_model", **{k: r[k] for k in ("condition", "task", "content_type")}, "point": r["mean_pairwise_jaccard_distance_3_pairs"], "ci_low_replica_B2000": r["ci_low"], "ci_high_replica_B2000": r["ci_high"], "ci_low_numpy_B10000": r["ci_low_numpy_B10000"], "ci_high_numpy_B10000": r["ci_high_numpy_B10000"]} for r in cross] +
              [{"table": "within_model", "condition": r["condition"], "task": r["task"], "content_type": r["content_type"], "model": r["model_short"], "point": r["mean_jaccard_distance"], "ci_low_replica_B2000": r["ci_low"], "ci_high_replica_B2000": r["ci_high"], "ci_low_numpy_B10000": r["ci_low_numpy_B10000"], "ci_high_numpy_B10000": r["ci_high_numpy_B10000"]} for r in within])
    write_csv(OUT / "figure_data" / "fig_modality_validity.csv", [{"figure_id": "Mod-validity", **r} for r in val])
    write_csv(OUT / "figure_data" / "fig_modality_density.csv", [{"figure_id": "Mod-density", **r} for r in dens if r["content_type"] == "all"])
    write_csv(OUT / "figure_data" / "fig_modality_within_model_shift.csv", [{"figure_id": "Mod-within", **r} for r in within if r["content_type"] == "all"])
    write_csv(OUT / "figure_data" / "fig_modality_cross_model.csv", [{"figure_id": "Mod-cross", **r} for r in cross])

    # ---------------------------------------------------------- additional ablation inventory (sensitivity grid etc.)
    grid = read_csv(ROOT / "results/submission_evidence/v1/sensitivity_grid.csv")
    inv = [{"experiment": "sensitivity grid (seed / budget / replay)", "condition": g["condition"], "subset": g["subset"], "model": g["model"],
            "records_expected": g["records_expected"], "records_ended": g["records_ended"], "status": g["status"],
            "declared_deferred": g["declared_deferred"], "source": "results/submission_evidence/v1/sensitivity_grid.csv",
            "verification": "AGGREGATE-VERIFIED (unit ledger; per-unit records not re-parsed here)"} for g in grid]
    inv.append({"experiment": "modality ablation v1", "condition": "4 conditions", "subset": "annotation161", "model": "3 models (InternVL3 not run)",
                "records_expected": 3864, "records_ended": n_files, "status": "complete" if n_files == 3864 else "incomplete", "declared_deferred": False,
                "source": "results/runs/modality_v1", "verification": "RAW-RECOMPUTED here"})
    tr = json.loads((ROOT / "results/truncation_rescue_v1/summary.json").read_text())
    inv.append({"experiment": "truncation rescue pilot (max_new_tokens 4096)", "condition": "rescue", "subset": "selected truncated records",
                "model": "3 models", "records_expected": sum(c["n_selected"] for c in tr["cells"].values()), "records_ended": sum(c["n_run"] for c in tr["cells"].values()),
                "status": "complete", "declared_deferred": False, "source": "results/truncation_rescue_v1/summary.json", "verification": "AGGREGATE-VERIFIED"})
    write_csv(MOD / "additional_ablation_inventory.csv", inv)
    complete = sum(1 for g in grid if g["status"] == "complete")
    deferred = [f"{g['condition']}/{g['subset']}/{SHORT.get(g['model'], g['model'])}" for g in grid if g["status"] != "complete"]

    # ---------------------------------------------------------- master
    st = "RAW-RECOMPUTED"
    M.add("MOD-attempts", "Modality-ablation task attempts", n_files, "records", st, n=3864, denom="161 slides x 3 models x 4 conditions x 2 tasks",
          source="configs/modality_ablation_v1.json", previous=3864, notes=f"status disagreements vs stored parser: {disagree}; condition-label mismatches: {label_mismatch}")
    for r in summ:
        M.add(f"MOD-elig-{r['condition']}-{r['task']}", "Eligible rate (3 models pooled)", r["eligible_rate"], "proportion", st, n=r["n_attempts"],
              condition=r["condition"], task=r["task"], source="results/modality_ablation/v1/failures.csv")
        M.add(f"MOD-cross-{r['condition']}-{r['task']}", "Cross-model mean pairwise exact Jaccard distance (3 models, complete case)",
              r["cross_model_mean_distance"], "mean distance", st if all(x["matches_pipeline"] for x in cross if x["condition"] == r["condition"] and x["task"] == r["task"]) else "CONTRADICTED",
              n=r["cross_model_n_slides"], denom="sample slides with all 3 models eligible", lo=r["cross_model_ci_low"], hi=r["cross_model_ci_high"],
              unc="lecture-cluster bootstrap B=2000 seed 20261028 (protocol)", condition=r["condition"], task=r["task"],
              source="results/modality_ablation/v1/cross_model.csv", notes="selected, non-representative sample of 161 slides")
    for r in within:
        if r["content_type"] == "all":
            M.add(f"MOD-within-{r['model_short']}-{r['condition']}-{r['task']}", "Within-model distance vs M_combined (same slide)", r["mean_jaccard_distance"],
                  "mean distance", st if r["matches_pipeline"] else "CONTRADICTED", n=r["n_both_eligible"], lo=r["ci_low"], hi=r["ci_high"],
                  unc="lecture-cluster bootstrap B=2000", model=r["model"], task=r["task"], condition=r["condition"],
                  source="results/modality_ablation/v1/within_model.csv", notes=f"mean delta items {r['mean_delta_items_condition_minus_combined']:.3f}")
    M.add("SENS-grid-complete", "Sensitivity-grid units complete", complete, "units", "AGGREGATE-VERIFIED", n=len(grid),
          source="results/submission_evidence/v1/sensitivity_grid.csv", previous="22 of 26", notes="not complete: " + "; ".join(deferred))
    M.save()
    print(json.dumps({"files": n_files, "status_disagree": disagree, "label_mismatch": label_mismatch,
                      "validity_mismatch": [(r["model_short"], r["condition"], r["task"]) for r in val if not r["matches_pipeline"]],
                      "density_mismatch": [(r["model_short"], r["condition"], r["task"], r["content_type"]) for r in dens if not r["matches_pipeline"] and r["n_eligible"]],
                      "within_mismatch": [(r["model_short"], r["condition"], r["task"], r["content_type"]) for r in within if not r["matches_pipeline"] and r["n_both_eligible"]],
                      "cross_mismatch": [(r["condition"], r["task"], r["content_type"]) for r in cross if not r["matches_pipeline"] and r["n_slides_complete_case_3_models"]],
                      "tvb_mismatch": [(r["model_short"], r["task"], r["content_type"]) for r in tvb if not r["matches_pipeline"] and r["n_both_eligible"]],
                      "summary": summ, "frame": frame, "grid_complete": complete, "deferred": deferred}, indent=1, default=str))


if __name__ == "__main__":
    main()
