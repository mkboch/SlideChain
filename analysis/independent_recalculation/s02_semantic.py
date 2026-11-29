"""Part 4: corrected semantic variability (pairwise Jaccard distance), independently re-implemented from spec v1.0.

Uses the item sets re-parsed by s01 (WORK/item_sets.pkl). Primary item set = schema-valid items; identities
concepts norm(term), triples (norm(s), norm_predicate(p), norm(o)); within-model duplicates collapsed.
Both empty -> 0; exactly one empty -> 1; ineligible (failed) outputs are NEVER treated as empty sets.
Every headline is compared with the preserved pipeline output results/analysis/publication_v1/*.
"""
from __future__ import annotations

import collections
import json
import pickle
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (MODELS, OUT, PAIRS, ROOT, SHORT, WORK, Master, boot_numpy, boot_replica, close, jaccard_distance,
                    read_csv, write_csv, write_json)

S = OUT / "semantic"
FD = OUT / "figure_data"
PUB = "results/analysis/publication_v1"
IDENT = {"concepts": ["term", "termcat"], "triples": ["spo", "so"]}
PRIMARY = {"concepts": "term", "triples": "spo"}
IDNAME = {"term": "term", "termcat": "term+cat", "spo": "spo", "so": "so"}


def pk(a, b):
    return f"{SHORT[a]}|{SHORT[b]}"


def main():
    M = Master("semantic", "scripts/s02_semantic.py")
    data = pickle.load(open(WORK / "item_sets.pkl", "rb"))
    recs, items = data["records"], data["items"]
    slides = sorted({(k[1], k[2]) for k in recs})
    pub_sum = {(r["task"], r["identity"], r["itemset"], r["statistic"]): r for r in read_csv(ROOT / PUB / "agreement_summary.csv")}
    pub_slide = {(r["task"], r["identity"], int(r["lecture"]), int(r["slide"])): r
                 for r in read_csv(ROOT / PUB / "slide_agreement.csv") if r["itemset"] == "primary"}
    checks = {}
    slide_rows, summary_rows, boot_rows, pair_rows = [], [], [], []
    lecture_rows = []
    hist_rows = []
    for task in ("concepts", "triples"):
        for ident in IDENT[task]:
            per_slide = {}
            for (l, s) in slides:
                sets = {}
                for m in MODELS:
                    c = items.get((m, l, s, task))
                    if c is not None:
                        sets[m] = c[ident]
                pairs = {}
                for a, b in PAIRS:
                    if a in sets and b in sets:
                        pairs[(a, b)] = jaccard_distance(sets[a], sets[b])
                n_both_empty = sum(1 for (a, b) in pairs if not sets[a] and not sets[b])
                ne = [d for (a, b), d in pairs.items() if sets[a] or sets[b]]
                U = frozenset().union(*sets.values()) if sets else frozenset()
                cnt = collections.Counter(x for st in sets.values() for x in st)
                row = {"task": task, "identity": IDNAME[ident], "lecture": l, "slide": s, "n_models_eligible": len(sets),
                       "n_pairs": len(pairs), "n_pairs_both_empty": n_both_empty,
                       "dispersion": statistics.fmean(pairs.values()) if pairs else None,
                       "dispersion_excl_both_empty": statistics.fmean(ne) if ne else None,
                       "union_breadth": len(U), "mean_set_size": statistics.fmean(len(v) for v in sets.values()) if sets else None,
                       "n_blank": sum(1 for v in sets.values() if not v),
                       **{f"support_k{k}": (sum(1 for x in U if cnt[x] >= k) / len(U) if U else None) for k in (2, 3, 4)},
                       "ineligible_models": ";".join(SHORT[m] for m in MODELS if m not in sets),
                       **{f"d[{pk(a, b)}]": pairs.get((a, b)) for a, b in PAIRS}}
                per_slide[(l, s)] = (row, pairs, sets)
                if ident == PRIMARY[task]:
                    slide_rows.append(row)
                # compare with pipeline slide table
                pr = pub_slide.get((task, IDNAME[ident], l, s))
                if pr is not None:
                    pd = pr["dispersion"]
                    ok = (pd == "" and row["dispersion"] is None) or (pd != "" and row["dispersion"] is not None and close(float(pd), row["dispersion"], 1e-6))
                    checks.setdefault(f"slide_match_{task}_{ident}", collections.Counter())[ok] += 1

            def stat(name, sel_fn, val_fn, unit_desc):
                by_lec = collections.defaultdict(list)
                for (l, s), (row, pairs, sets) in per_slide.items():
                    if sel_fn(row, pairs):
                        for v in val_fn(row, pairs):
                            by_lec[l].append(v)
                cl = {k: (sum(v), len(v)) for k, v in by_lec.items()}
                rb, nb = boot_replica(cl), boot_numpy(cl)
                n = sum(len(v) for v in by_lec.values())
                pub = pub_sum.get((task, IDNAME[ident], "primary", name))
                agree = pub is not None and close(float(pub["point"]), rb["point"], 1e-6) and close(float(pub["ci_low"]), rb["ci_low"], 1e-6) \
                    and close(float(pub["ci_high"]), rb["ci_high"], 1e-6) and int(pub["n_units"]) == n
                out = {"task": task, "identity": IDNAME[ident], "statistic": name, "unit_of_analysis": unit_desc, "n_units": n,
                       "n_lectures": len(cl), "point": rb["point"], "ci_low_replica": rb["ci_low"], "ci_high_replica": rb["ci_high"],
                       "ci_low_numpy": nb["ci_low"], "ci_high_numpy": nb["ci_high"], "n_boot": rb["n_boot"],
                       "pipeline_point": pub["point"] if pub else None, "pipeline_ci_low": pub["ci_low"] if pub else None,
                       "pipeline_ci_high": pub["ci_high"] if pub else None, "pipeline_n_units": pub["n_units"] if pub else None,
                       "matches_pipeline": agree if pub else None}
                summary_rows.append(out)
                return out, by_lec

            cc, cc_lec = stat("slide_macro_dispersion_npairs6", lambda r, p: r["n_pairs"] == 6, lambda r, p: [r["dispersion"]],
                              "slide (complete case: all 4 models eligible), slide-macro mean of the 6-pair mean")
            ge1, _ = stat("slide_macro_dispersion_npairs_ge1", lambda r, p: r["n_pairs"] >= 1, lambda r, p: [r["dispersion"]],
                          "slide with >=2 eligible models (all-eligible sensitivity), slide-macro")
            stat("slide_macro_dispersion_excl_both_empty_npairs6", lambda r, p: r["n_pairs"] == 6 and r["dispersion_excl_both_empty"] is not None,
                 lambda r, p: [r["dispersion_excl_both_empty"]], "complete-case slide; pairs where both sets are empty excluded")
            pw, _ = stat("pair_weighted_dispersion", lambda r, p: True, lambda r, p: list(p.values()),
                         "every eligible model pair on every slide, pooled (pair-macro)")
            for k in (2, 3, 4):
                stat(f"support_share_k{k}", lambda r, p, k=k: r[f"support_k{k}"] is not None, lambda r, p, k=k: [r[f"support_k{k}"]],
                     f"slide with non-empty union; share of union items produced by >={k} eligible models")
            for a, b in PAIRS:
                o, _ = stat(f"pair_distance[{pk(a, b)}]", lambda r, p, a=a, b=b: (a, b) in p, lambda r, p, a=a, b=b: [p[(a, b)]],
                            "slide where both models are eligible (pair-available)")
                # complete-case version of the same pair (784/1023 slides)
                byl = collections.defaultdict(list)
                for (l, s), (row, pairs, sets) in per_slide.items():
                    if row["n_pairs"] == 6:
                        byl[l].append(pairs[(a, b)])
                cl = {k: (sum(v), len(v)) for k, v in byl.items()}
                rcc = boot_replica(cl)
                allv = [v for vs in byl.values() for v in vs]
                pav = [p[(a, b)] for (row, p, sets) in per_slide.values() if (a, b) in p]
                # pooled (ratio-of-sums) Jaccard similarity, an alternative aggregation
                inter = uni = 0
                for (row, p, sets) in per_slide.values():
                    if (a, b) in p:
                        inter += len(sets[a] & sets[b]); uni += len(sets[a] | sets[b])
                pair_rows.append({"figure_id": "S-heatmap", "model_a": a, "model_b": b, "model_a_short": SHORT[a], "model_b_short": SHORT[b],
                                  "task": task, "identity": IDNAME[ident],
                                  "eligibility": "pair-available (both models eligible)", "n_eligible_slides": o["n_units"],
                                  "n_contributing_lectures": o["n_lectures"], "mean_distance": o["point"],
                                  "mean_similarity_1_minus_mean_distance": 1 - o["point"],
                                  "median_distance": statistics.median(pav), "std_distance": statistics.stdev(pav),
                                  "ci_lower": o["ci_low_replica"], "ci_upper": o["ci_high_replica"],
                                  "ci_lower_numpy": o["ci_low_numpy"], "ci_upper_numpy": o["ci_high_numpy"],
                                  "pooled_jaccard_similarity_sum_intersections_over_sum_unions": inter / uni if uni else None,
                                  "mean_intersection_size": statistics.fmean(len(sets[a] & sets[b]) for (row, p, sets) in per_slide.values() if (a, b) in p),
                                  "share_slides_identical_sets": statistics.fmean(1.0 if p[(a, b)] == 0 else 0.0 for (row, p, sets) in per_slide.values() if (a, b) in p),
                                  "cc_n_slides": len(allv), "cc_mean_distance": rcc["point"], "cc_ci_lower": rcc["ci_low"], "cc_ci_upper": rcc["ci_high"],
                                  "matching_rule": "exact identity after norm-v1 (" + IDNAME[ident] + ")",
                                  "matches_pipeline": o["matches_pipeline"]})
            # lecture-level
            for l in sorted({l for l, _ in slides}):
                rows_l = [per_slide[(ll, s)][0] for (ll, s) in slides if ll == l]
                cc_v = [r["dispersion"] for r in rows_l if r["n_pairs"] == 6]
                ge_v = [r["dispersion"] for r in rows_l if r["n_pairs"] >= 1]
                recs_l = [r for k, r in recs.items() if k[1] == l and k[3] == task]
                lecture_rows.append({"figure_id": "S-lecture", "task": task, "identity": IDNAME[ident], "lecture": l,
                                     "n_slides": len(rows_l), "n_slides_complete_case": len(cc_v),
                                     "mean_dispersion_complete_case": statistics.fmean(cc_v) if cc_v else None,
                                     "median_dispersion_complete_case": statistics.median(cc_v) if cc_v else None,
                                     "sd_dispersion_complete_case_within_lecture": statistics.stdev(cc_v) if len(cc_v) > 1 else None,
                                     "q1_complete_case": statistics.quantiles(cc_v, n=4, method="inclusive")[0] if len(cc_v) > 1 else None,
                                     "q3_complete_case": statistics.quantiles(cc_v, n=4, method="inclusive")[2] if len(cc_v) > 1 else None,
                                     "n_slides_ge2_eligible": len(ge_v), "mean_dispersion_ge2_eligible": statistics.fmean(ge_v) if ge_v else None,
                                     "failure_rate_task_all_models": sum(not r["eligible"] for r in recs_l) / len(recs_l),
                                     **{f"failure_rate[{SHORT[m]}]": (lambda rr: sum(not r["eligible"] for r in rr) / len(rr))([r for k, r in recs.items() if k[1] == l and k[3] == task and k[0] == m]) for m in MODELS},
                                     **{f"mean_items[{SHORT[m]}]": (lambda v: statistics.fmean(v) if v else None)([len(items[k][ident]) for k in items if k[1] == l and k[3] == task and k[0] == m and items[k] is not None]) for m in MODELS}})
            # histogram of complete-case slide dispersion (0.05 bins) + exact observations go in semantic_slide_level
            if ident == PRIMARY[task]:
                vals = [r["dispersion"] for (r, p, s) in per_slide.values() if r["n_pairs"] == 6]
                for i in range(20):
                    lo, hi = i / 20, (i + 1) / 20
                    hist_rows.append({"figure_id": "S-hist", "task": task, "identity": IDNAME[ident], "bin_lower": lo, "bin_upper": hi,
                                      "closed": "[lo,hi)" if i < 19 else "[lo,hi]",
                                      "n_slides": sum(1 for v in vals if lo <= v < hi or (i == 19 and v == 1.0)), "n_total": len(vals),
                                      "metric": "complete-case slide dispersion (mean pairwise exact Jaccard distance over 6 model pairs)"})
                # between-lecture spread
                lm = [statistics.fmean(v) for v in cc_lec.values()]
                summary_rows.append({"task": task, "identity": IDNAME[ident], "statistic": "between_lecture_sd_of_lecture_means_npairs6",
                                     "unit_of_analysis": "lecture (complete-case slide means)", "n_units": len(lm), "n_lectures": len(lm),
                                     "point": statistics.stdev(lm)})
                summary_rows.append({"task": task, "identity": IDNAME[ident], "statistic": "lecture_macro_dispersion_npairs6",
                                     "unit_of_analysis": "lecture (unweighted mean of lecture means)", "n_units": len(lm), "n_lectures": len(lm),
                                     "point": statistics.fmean(lm)})

    # ------------------------------------------------------------ union-relative lexical omission (spec §7)
    om_rows = []
    pub_om = {(r["task"], r["identity"], r["baseline"]): r for r in read_csv(ROOT / PUB / "omission.csv") if r["itemset"] == "primary"}
    for task in ("concepts", "triples"):
        ident = PRIMARY[task]
        for base in MODELS:
            mac, mic = collections.defaultdict(list), collections.defaultdict(lambda: [0, 0])
            n_inel = n_empty = 0
            for (l, s) in slides:
                sets = {m: items[(m, l, s, task)][ident] for m in MODELS if items.get((m, l, s, task)) is not None}
                if base not in sets:
                    n_inel += 1
                    continue
                U = frozenset().union(*sets.values())
                if not U:
                    n_empty += 1
                    continue
                om = len(U - sets[base])
                mac[l].append(om / len(U))
                mic[l][0] += om; mic[l][1] += len(U)
            b1 = boot_replica({k: (sum(v), len(v)) for k, v in mac.items()})
            b2 = boot_replica({k: tuple(v) for k, v in mic.items()})
            p = pub_om.get((task, IDNAME[ident], base))
            om_rows.append({"figure_id": "S-omission", "task": task, "identity": IDNAME[ident], "baseline_model": base, "baseline_short": SHORT[base],
                            "role": "primary (spec §7: InternVL3-14B baseline)" if base == MODELS[0] else "supplementary (baseline varied)",
                            "n_slides": len(slides), "n_baseline_ineligible": n_inel, "n_union_empty_undefined": n_empty,
                            "n_defined": sum(len(v) for v in mac.values()),
                            "macro": b1["point"], "macro_ci_low": b1["ci_low"], "macro_ci_high": b1["ci_high"],
                            "micro": b2["point"], "micro_ci_low": b2["ci_low"], "micro_ci_high": b2["ci_high"],
                            "sum_union": sum(v[1] for v in mic.values()), "sum_omitted": sum(v[0] for v in mic.values()),
                            "matches_pipeline": bool(p) and close(float(p["macro"]), b1["point"], 1e-6) and close(float(p["micro"]), b2["point"], 1e-6),
                            "terminology": "union-relative lexical omission: share of the 4-model union NOT produced by the baseline model; NOT recall, coverage or missing true content"})

    # ------------------------------------------------------------ model output distributions + pairwise exact overlap
    dist_rows = []
    for task in ("concepts", "triples"):
        ident = PRIMARY[task]
        for m in MODELS:
            rr = [r for k, r in recs.items() if k[0] == m and k[3] == task]
            v = [len(items[k][ident]) for k in items if k[0] == m and k[3] == task and items[k] is not None]
            q = statistics.quantiles(v, n=4, method="inclusive")
            dist_rows.append({"figure_id": "S-model-dist", "model": m, "model_short": SHORT[m], "task": task,
                              "n_attempts": len(rr), "n_eligible": len(v), "n_failed": len(rr) - len(v),
                              "failure_rate": (len(rr) - len(v)) / len(rr), "n_empty": sum(1 for x in v if x == 0),
                              "empty_rate_among_eligible": sum(1 for x in v if x == 0) / len(v),
                              "mean_items_per_eligible_slide": statistics.fmean(v), "median": statistics.median(v),
                              "sd": statistics.stdev(v), "q1": q[0], "q3": q[2], "iqr": q[2] - q[0], "min": min(v), "max": max(v),
                              "unit": "unique normalised item keys per eligible output"})
    # pipeline density comparison
    pub_den = {(r["task"], r["model"]): r for r in read_csv(ROOT / PUB / "density.csv") if r["itemset"] == "primary"}
    for r in dist_rows:
        p = pub_den.get((r["task"], r["model"]))
        r["matches_pipeline"] = bool(p) and int(p["n_eligible"]) == r["n_eligible"] and close(float(p["mean_items"]), r["mean_items_per_eligible_slide"], 1e-5)

    # ------------------------------------------------------------ category disagreement (secondary, concepts)
    agg = collections.defaultdict(lambda: [0, 0])
    for (l, s) in slides:
        cats = {m: items[(m, l, s, "concepts")]["cats"] for m in MODELS if items.get((m, l, s, "concepts")) is not None}
        for a, b in PAIRS:
            if a in cats and b in cats:
                for t in set(cats[a]) & set(cats[b]):
                    agg[l][1] += 1
                    agg[l][0] += cats[a][t] != cats[b][t]
    cb = boot_replica({k: tuple(v) for k, v in agg.items()})
    pc = [r for r in read_csv(ROOT / PUB / "category_disagreement.csv") if r["itemset"] == "primary"][0]
    sec_rows = [{"metric": "category_disagreement_share", "definition": "share of (slide, model pair, normalised term) matches whose sets of normalised categories differ",
                 "n_term_matched_pairs": sum(v[1] for v in agg.values()), "n_category_differs": sum(v[0] for v in agg.values()),
                 "point": cb["point"], "ci_low": cb["ci_low"], "ci_high": cb["ci_high"],
                 "matches_pipeline": close(float(pc["share"]), cb["point"], 1e-6) and int(pc["n_term_matched_pairs"]) == sum(v[1] for v in agg.values())}]

    # ------------------------------------------------------------ write
    write_csv(S / "semantic_slide_level.csv", slide_rows)
    write_csv(S / "semantic_primary_summary.csv", [r for r in summary_rows if r["identity"] in ("term", "spo")])
    write_csv(S / "semantic_secondary_identities_summary.csv", [r for r in summary_rows if r["identity"] not in ("term", "spo")] + [])
    write_csv(S / "semantic_secondary_category_disagreement.csv", sec_rows)
    write_csv(S / "semantic_bootstrap_intervals.csv", [{k: r.get(k) for k in ("task", "identity", "statistic", "n_units", "n_lectures", "point",
                                                                               "ci_low_replica", "ci_high_replica", "ci_low_numpy", "ci_high_numpy",
                                                                               "pipeline_ci_low", "pipeline_ci_high", "matches_pipeline")}
                                                        | {"method": "lecture-cluster percentile bootstrap, B=10000, seed 20261028; replica = frozen protocol re-implemented; numpy = independent stream"}
                                                        for r in summary_rows if r.get("ci_low_replica") is not None])
    write_csv(S / "semantic_pairwise_model_matrix.csv", pair_rows)
    write_csv(S / "semantic_concept_heatmap_data.csv", [r for r in pair_rows if r["task"] == "concepts" and r["identity"] == "term"])
    write_csv(S / "semantic_triple_heatmap_data.csv", [r for r in pair_rows if r["task"] == "triples" and r["identity"] == "spo"])
    write_csv(S / "semantic_lecture_level.csv", lecture_rows)
    write_csv(S / "semantic_model_output_distributions.csv", dist_rows)
    write_csv(S / "semantic_union_relative_omission.csv", om_rows)
    write_csv(FD / "fig_semantic_dispersion_histogram.csv", hist_rows)
    write_csv(FD / "fig_semantic_heatmap_concepts.csv", [r for r in pair_rows if r["task"] == "concepts" and r["identity"] == "term"])
    write_csv(FD / "fig_semantic_heatmap_triples.csv", [r for r in pair_rows if r["task"] == "triples" and r["identity"] == "spo"])
    write_csv(FD / "fig_semantic_lecture_level.csv", [r for r in lecture_rows if r["identity"] in ("term", "spo")])
    write_csv(FD / "fig_semantic_union_relative_omission.csv", om_rows)
    write_csv(FD / "fig_semantic_model_output_distributions.csv", dist_rows)
    write_csv(FD / "fig_semantic_slide_level_observations.csv",
              [{"figure_id": "S-slide-obs", "task": r["task"], "lecture": r["lecture"], "slide": r["slide"], "n_models_eligible": r["n_models_eligible"],
                "complete_case": r["n_pairs"] == 6, "dispersion": r["dispersion"], "union_breadth_descriptive_only": r["union_breadth"]} for r in slide_rows])
    write_json(WORK / "semantic_checks.json", {k: {str(kk): vv for kk, vv in v.items()} for k, v in checks.items()})

    # ------------------------------------------------------------ master
    src = f"{PUB}/agreement_summary.csv"
    prev = {("concepts", "slide_macro_dispersion_npairs6"): 0.701, ("triples", "slide_macro_dispersion_npairs6"): 0.957,
            ("concepts", "slide_macro_dispersion_npairs_ge1"): 0.697, ("triples", "slide_macro_dispersion_npairs_ge1"): 0.957}
    for r in summary_rows:
        if r["identity"] not in ("term", "spo", "so") or r.get("ci_low_replica") is None:
            continue
        mid = f"SEM-{r['task']}-{r['identity']}-{r['statistic']}"
        status = "RAW-RECOMPUTED" if r["matches_pipeline"] else ("CONTRADICTED" if r["matches_pipeline"] is False else "RAW-RECOMPUTED")
        M.add(mid, f"{r['statistic']} ({r['identity']})", r["point"], "mean Jaccard distance (0-1)" if "support" not in r["statistic"] else "share",
              status, n=r["n_units"], denom=r["unit_of_analysis"], agg=r["statistic"], rule=f"exact identity after norm-v1 ({r['identity']})",
              lo=r["ci_low_replica"], hi=r["ci_high_replica"], unc="lecture-cluster percentile bootstrap B=10000 seed 20261028 (23 clusters)",
              task=r["task"], version="metric spec v1.0; parser-v2 statuses", source=src, previous=prev.get((r["task"], r["statistic"])),
              notes=f"independent numpy-stream CI [{r['ci_low_numpy']:.4f}, {r['ci_high_numpy']:.4f}]; pipeline value {r['pipeline_point']}")
    for r in om_rows:
        M.add(f"SEM-omission-{r['task']}-{r['baseline_short']}", "Union-relative lexical omission (macro), baseline " + r["baseline_short"],
              r["macro"], "share of 4-model union", "RAW-RECOMPUTED" if r["matches_pipeline"] else "CONTRADICTED", n=r["n_defined"],
              denom="slides with eligible baseline and non-empty union", agg="slide-macro mean of |U\\B|/|U|", rule="exact identity",
              lo=r["macro_ci_low"], hi=r["macro_ci_high"], unc="lecture-cluster bootstrap", model=r["baseline_model"], task=r["task"],
              source=f"{PUB}/omission.csv", notes=f"micro {r['micro']:.4f}; NOT recall/coverage")
    M.add("SEM-category-disagreement", "Category disagreement for term-matched concepts", cb["point"], "share",
          "RAW-RECOMPUTED" if sec_rows[0]["matches_pipeline"] else "CONTRADICTED", n=sec_rows[0]["n_term_matched_pairs"],
          denom="(slide, model pair, term) present in both models", lo=cb["ci_low"], hi=cb["ci_high"], unc="lecture-cluster bootstrap",
          task="concepts", source=f"{PUB}/category_disagreement.csv", previous=0.316)
    M.save()
    print(json.dumps({"checks": {k: {str(kk): vv for kk, vv in v.items()} for k, v in checks.items()},
                      "headline": [(r["task"], r["identity"], r["statistic"], round(r["point"], 6), r.get("ci_low_replica"), r.get("ci_high_replica"), r["n_units"], r.get("matches_pipeline"))
                                   for r in summary_rows if "npairs" in r["statistic"] or "pair_weighted" in r["statistic"]],
                      "mismatches": [(r["task"], r["identity"], r["statistic"]) for r in summary_rows if r.get("matches_pipeline") is False],
                      "omission_mismatch": [r["baseline_short"] for r in om_rows if not r["matches_pipeline"]],
                      "density_mismatch": [(r["model_short"], r["task"]) for r in dist_rows if not r["matches_pipeline"]],
                      "category": sec_rows}, indent=1, default=str))


if __name__ == "__main__":
    main()
