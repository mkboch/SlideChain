"""Corpus analysis of regenerated outputs under metrics spec v1.0 (docs/04). Written before the production run; no metric here was
chosen after seeing production results.

Inputs: one or more run directories containing `generations/<model>/L<lec>_S<slide>_<task>.json` (final record per job, as
written by run_inference.py). Every (model, lecture, slide, task) must appear exactly once across inputs.

Outputs (all with *.dictionary.csv and run_provenance.json, spec §11):
  inventory.csv                 one row per record: statuses, layer counts, eligibility, output sha256
  outcomes_by_model_task.csv    attempt/failure layers per model x task (first-attempt and all-final rows)
  outcomes_by_lecture.csv       same per lecture
  density.csv                   items per eligible record per model x task x item set, lecture-cluster CI
  slide_agreement.csv           spec §6 per slide x task x identity x item set
  agreement_summary.csv         slide-macro / pair-weighted / per-pair dispersion and k-support share, lecture-cluster CIs
  lecture_agreement.csv         per-lecture dispersion and omission (heterogeneity)
  omission.csv                  spec §7 union-relative lexical omission; baseline InternVL3-14B primary, other baselines supplementary
  category_disagreement.csv     concepts: share of term-matched cross-model pairs whose category sets differ
  equivalence_candidates.csv    spec §9 lexical candidates for EXPERT AUDIT ONLY (never reported as agreement)

Usage: python3 -I scripts/analyze_corpus.py --runs results/runs/qual_L18_v1_1 [results/runs/prod_v2/L*] --out results/analysis/<name>
       [--n-boot 10000] [--label "..."]
"""
import argparse
import collections
import csv
import glob
import hashlib
import itertools
import json
import os
import platform
import re
import statistics
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import metrics as M  # noqa: E402

MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
SHORT = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B",
         "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B", "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}
BASELINE = "OpenGVLab/InternVL3-14B"
ELIGIBLE = ("ok_nonempty", "ok_empty")
IDENTITIES = {"concepts": ["term", "term+cat"], "triples": ["spo", "so"]}
PRIMARY_IDENTITY = {"concepts": "term", "triples": "spo"}
ITEMSETS = ["primary", "S1", "S2"]  # spec §2b: schema-valid; + allowed type; + transcript-grounded


def sha256(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def item_filter(task, itemset):
    def allowed(it):
        return it.get("category_allowed") if task == "concepts" else it.get("predicate_allowed")

    def grounded(it):
        return it.get("grounded_in_transcript") if task == "concepts" else (it.get("s_grounded_in_transcript") and it.get("o_grounded_in_transcript"))
    return {"primary": lambda it: it.get("schema_valid"),
            "S1": lambda it: it.get("schema_valid") and allowed(it),
            "S2": lambda it: it.get("schema_valid") and allowed(it) and grounded(it)}[itemset]


def key_fn(task, identity):
    return (lambda it: M.concept_key(it, identity)) if task == "concepts" else (lambda it: M.triple_key(it, identity))


def load(runs):
    recs, seen = [], {}
    for run in runs:
        for p in sorted(glob.glob(os.path.join(run, "generations", "*", "L*_S*_*.json"))):
            r = json.load(open(p))
            k = (r["model"], r["lecture"], r["slide"], r["task"])
            if k in seen:
                sys.exit(f"duplicate record for {k}: {seen[k]} and {p}")
            seen[k] = p
            parse = r.get("parse") or {}
            lay = parse.get("layers") or {}
            recs.append({"model": r["model"], "lecture": r["lecture"], "slide": r["slide"], "task": r["task"],
                         "attempt_number": r.get("attempt_number"), "generation_status": r.get("generation_status"),
                         "error_class": r.get("error_class", ""), "parse_status": parse.get("status", "not_parsed"),
                         "json_valid": bool(lay.get("json_valid")), "schema_valid": bool(lay.get("schema_valid")),
                         "items": parse.get("items") or [], "n_items_raw": parse.get("n_items_raw") or 0,
                         "n_items_schema_valid": lay.get("n_items_schema_valid") or 0,
                         "n_items_permitted": lay.get("n_items_permitted_type") or 0,
                         "n_items_grounded": lay.get("n_items_transcript_grounded") or 0,
                         "n_duplicate_items": parse.get("n_duplicate_items") or 0, "exceeds_item_cap": bool(parse.get("exceeds_item_cap")),
                         "generated_token_count": r.get("generated_token_count"), "run": os.path.relpath(run, ROOT),
                         "parser_version": parse.get("parser_version", ""),
                         "output_sha256": sha256(p), "eligible": parse.get("status") in ELIGIBLE})
    return recs


def write_csv(out, name, rows, dictionary):
    cols = list(dictionary)
    with open(os.path.join(out, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else (round(r[c], 6) if isinstance(r.get(c), float) else r[c])) for c in cols})
    with open(os.path.join(out, name.replace(".csv", ".dictionary.csv")), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["column", "definition"])
        w.writerows(dictionary.items())


def boot(by_lecture, stat, n_boot):
    """Lecture-cluster bootstrap (spec §8) on per-lecture aggregate rows; equivalent to pooling slides for sums/ratios."""
    return M.cluster_bootstrap({k: [v] for k, v in by_lecture.items()}, stat, n_boot=n_boot)


def ratio_stat(rows):
    num, den = sum(r[0] for r in rows), sum(r[1] for r in rows)
    return num / den if den else None


def outcome_rows(recs, keys):
    groups = collections.defaultdict(list)
    for r in recs:
        groups[tuple(r[k] for k in keys)].append(r)
    rows = []
    for g, rs in sorted(groups.items()):
        for scope, sub in (("all_final", rs), ("first_attempt", [r for r in rs if r["attempt_number"] == 1])):
            ps = collections.Counter(r["parse_status"] for r in sub)
            gs = collections.Counter(r["generation_status"] for r in sub)
            rows.append({**dict(zip(keys, g)), "scope": scope, "n_records": len(sub),
                         "harness_error": gs["generation_error"], "completed_eos": gs["completed_eos"], "hit_token_limit": gs["hit_token_limit"],
                         "json_valid": sum(r["json_valid"] for r in sub), "schema_valid": sum(r["schema_valid"] for r in sub),
                         "ok_nonempty": ps["ok_nonempty"], "ok_empty": ps["ok_empty"], "truncated": ps["truncated"],
                         "invalid_json": ps["invalid_json"], "schema_invalid": ps["schema_invalid"], "empty_answer": ps["empty_answer"],
                         "not_parsed": ps["not_parsed"], "eligible": sum(r["eligible"] for r in sub),
                         "items_raw": sum(r["n_items_raw"] for r in sub), "items_schema_valid": sum(r["n_items_schema_valid"] for r in sub),
                         "items_permitted": sum(r["n_items_permitted"] for r in sub), "items_grounded": sum(r["n_items_grounded"] for r in sub),
                         "items_duplicate": sum(r["n_duplicate_items"] for r in sub), "records_exceeding_item_cap": sum(r["exceeds_item_cap"] for r in sub)})
    return rows


OUTCOME_DICT = {
    "scope": "all_final = final record of every job; first_attempt = only jobs whose final record is attempt 1 (resumed attempts excluded)",
    "n_records": "denominator: records in this group", "harness_error": "generation_status=generation_error (harness/infrastructure)",
    "completed_eos": "stopped at the model's EOS", "hit_token_limit": "stopped at max_new_tokens=1536",
    "json_valid": "answer is one complete JSON value (parser layer)", "schema_valid": "JSON has the {task: [...]} container (parser layer)",
    "ok_nonempty": "eligible, >=1 item", "ok_empty": "eligible, valid empty extraction (a success, not a failure)",
    "truncated": "failure: token limit reached, JSON incomplete", "invalid_json": "failure: stopped normally but not one JSON value",
    "schema_invalid": "failure: JSON of the wrong shape", "empty_answer": "failure: no generated text", "not_parsed": "harness error, no answer",
    "eligible": "records entering agreement metrics (ok_nonempty + ok_empty)", "items_raw": "items parsed (all records)",
    "items_schema_valid": "items with the required fields", "items_permitted": "schema-valid items with an allowed category/predicate",
    "items_grounded": "schema-valid items whose span(s) occur in the transcript (lexical check; not correctness)",
    "items_duplicate": "items identical to an earlier item in the same output (parser flag)",
    "records_exceeding_item_cap": "records with more than 15 concepts / 10 triples (flagged, items not cut)"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--n-boot", type=int, default=10000)
    ap.add_argument("--label", default="")
    ap.add_argument("--config", default=os.path.join(ROOT, "configs/production_v2.json"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    t0 = time.time()
    recs = load([os.path.abspath(r) for r in a.runs])
    cfg = json.load(open(a.config))
    lectures = sorted({r["lecture"] for r in recs})
    expected = {(m, l, s, t) for l in lectures for s in range(1, cfg["slides_per_lecture"][str(l)] + 1) for m in MODELS for t in ("concepts", "triples")}
    present = {(r["model"], r["lecture"], r["slide"], r["task"]) for r in recs}
    missing = sorted(expected - present)

    # ---- inventory and outcomes
    inv_dict = {"model": "HF model id", "lecture": "lecture number", "slide": "slide number", "task": "concepts|triples",
                "attempt_number": "attempt of the final record (1 = first attempt)", "generation_status": "completed_eos|hit_token_limit|generation_error",
                "error_class": "exception class for harness errors", "parse_status": "parser-v2.1 answer status (spec §2b)",
                "eligible": "True if parse_status in ok_nonempty/ok_empty", "json_valid": "parser layer", "schema_valid": "parser layer",
                "n_items_raw": "items parsed", "n_items_schema_valid": "schema-valid items", "n_items_permitted": "allowed category/predicate",
                "n_items_grounded": "transcript-grounded (lexical)", "n_duplicate_items": "within-output duplicates",
                "exceeds_item_cap": "more items than the prompt cap", "generated_token_count": "answer tokens incl. EOS",
                "run": "run directory", "parser_version": "parser version recorded in the record", "output_sha256": "SHA-256 of the record file"}
    write_csv(a.out, "inventory.csv", sorted(recs, key=lambda r: (r["model"], r["lecture"], r["slide"], r["task"])), inv_dict)
    write_csv(a.out, "outcomes_by_model_task.csv", outcome_rows(recs, ["model", "task"]), {"model": "HF model id", "task": "task", **OUTCOME_DICT})
    write_csv(a.out, "outcomes_by_lecture.csv", outcome_rows(recs, ["lecture", "model", "task"]),
              {"lecture": "lecture", "model": "HF model id", "task": "task", **OUTCOME_DICT})

    # ---- observations: (task, identity, itemset) -> (lecture, slide) -> model -> frozenset | Ineligible
    idx = {(r["model"], r["lecture"], r["slide"], r["task"]): r for r in recs}
    slides = sorted({(r["lecture"], r["slide"]) for r in recs})
    obs = {}
    for task in ("concepts", "triples"):
        for ident in IDENTITIES[task]:
            kf = key_fn(task, ident)
            for iset in ITEMSETS:
                flt = item_filter(task, iset)
                per = {}
                for sl in slides:
                    per[sl] = {}
                    for m in MODELS:
                        r = idx.get((m, *sl, task))
                        if r is None:
                            per[sl][m] = M.Ineligible("missing_record")
                        elif not r["eligible"]:
                            per[sl][m] = M.Ineligible(r["parse_status"])
                        else:
                            per[sl][m] = M.item_set([it for it in r["items"] if isinstance(it, dict) and flt(it)], kf)[0]
                obs[(task, ident, iset)] = per

    # ---- density
    dens_rows = []
    for task in ("concepts", "triples"):
        for iset in ITEMSETS:
            per = obs[(task, PRIMARY_IDENTITY[task], iset)]
            for m in MODELS:
                sizes = collections.defaultdict(list)
                for (l, s), o in per.items():
                    if isinstance(o[m], frozenset):
                        sizes[l].append(len(o[m]))
                allv = [x for v in sizes.values() for x in v]
                b = boot({l: (sum(v), len(v)) for l, v in sizes.items()}, ratio_stat, a.n_boot) if allv else {}
                dens_rows.append({"task": task, "itemset": iset, "model": m, "n_eligible": len(allv),
                                  "n_empty_sets": sum(x == 0 for x in allv), "mean_items": statistics.mean(allv) if allv else None,
                                  "median_items": statistics.median(allv) if allv else None,
                                  "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high"), "n_clusters": b.get("n_clusters")})
    write_csv(a.out, "density.csv", dens_rows, {
        "task": "task", "itemset": "primary=schema-valid; S1=+allowed type; S2=S1+transcript-grounded (spec §2b)", "model": "HF model id",
        "n_eligible": "denominator: eligible records", "n_empty_sets": "eligible records with 0 distinct items after normalisation",
        "mean_items": "mean distinct normalised items (term for concepts, spo for triples) per eligible record",
        "median_items": "median of the same", "ci_low": "lecture-cluster bootstrap 95% CI (spec §8)", "ci_high": "same",
        "n_clusters": "number of lectures"})

    # ---- slide agreement + summaries + omission
    pair_names = [f"{SHORT[x]}|{SHORT[y]}" for x, y in itertools.combinations(MODELS, 2)]
    sa_rows, summ_rows, lec_rows, om_rows = [], [], [], []
    for (task, ident, iset), per in obs.items():
        by_lec = collections.defaultdict(list)
        for (l, s), o in per.items():
            sa = M.slide_agreement(o, MODELS)
            row = {"task": task, "identity": ident, "itemset": iset, "lecture": l, "slide": s, "n_models_eligible": sa.n_models_eligible,
                   "n_pairs": sa.n_pairs, "n_pairs_both_empty": sa.n_pairs_both_empty, "dispersion": sa.dispersion,
                   "dispersion_excl_both_empty": sa.dispersion_excl_both_empty, "union_breadth": sa.union_breadth,
                   "mean_set_size": sa.mean_set_size, "n_blank": sa.n_blank,
                   **{f"support_k{k}": sa.support_share.get(k) for k in (2, 3, 4)},
                   "ineligible": ";".join(f"{SHORT[m]}:{why}" for m, why in sorted(sa.ineligible.items()))}
            for (x, y), d in sa.pair_distances.items():
                row[f"d[{SHORT[x]}|{SHORT[y]}]"] = d
            sa_rows.append(row)
            by_lec[l].append(row)
        stats = {
            "slide_macro_dispersion_npairs6": lambda rs: [(r["dispersion"], 1) for r in rs if r["n_pairs"] == 6],
            "slide_macro_dispersion_npairs_ge1": lambda rs: [(r["dispersion"], 1) for r in rs if r["n_pairs"] >= 1],
            "slide_macro_dispersion_excl_both_empty_npairs6": lambda rs: [(r["dispersion_excl_both_empty"], 1) for r in rs
                                                                           if r["n_pairs"] == 6 and r["dispersion_excl_both_empty"] is not None],
            "pair_weighted_dispersion": lambda rs: [(r[k], 1) for r in rs for k in r if k.startswith("d[")],
            **{f"pair_distance[{p}]": (lambda p: lambda rs: [(r[f"d[{p}]"], 1) for r in rs if f"d[{p}]" in r])(p) for p in pair_names},
            **{f"support_share_k{k}": (lambda k: lambda rs: [(r[f"support_k{k}"], 1) for r in rs if r[f"support_k{k}"] is not None])(k) for k in (2, 3, 4)},
            "union_breadth_mean_descriptive": lambda rs: [(r["union_breadth"], 1) for r in rs if r["n_models_eligible"] == 4],
        }
        for name, extract in stats.items():
            agg = {l: tuple(map(sum, zip(*extract(rs)))) if extract(rs) else (0, 0) for l, rs in by_lec.items()}
            n = sum(v[1] for v in agg.values())
            b = boot(agg, ratio_stat, a.n_boot) if n else {"point": None}
            summ_rows.append({"task": task, "identity": ident, "itemset": iset, "statistic": name, "n_units": n, "point": b.get("point"),
                              "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high"), "n_clusters": b.get("n_clusters"),
                              "n_undefined_replicates": b.get("n_undefined_replicates")})
        for l, rs in sorted(by_lec.items()):
            six = [r["dispersion"] for r in rs if r["n_pairs"] == 6]
            lo = M.union_relative_omission({(l, r["slide"]): per[(l, r["slide"])] for r in rs}, BASELINE, MODELS)
            lec_rows.append({"task": task, "identity": ident, "itemset": iset, "lecture": l, "n_slides": len(rs), "n_slides_npairs6": len(six),
                             "slide_macro_dispersion_npairs6": statistics.mean(six) if six else None,
                             "mean_union_breadth_all4": (statistics.mean([r["union_breadth"] for r in rs if r["n_models_eligible"] == 4])
                                                         if any(r["n_models_eligible"] == 4 for r in rs) else None),
                             "omission_macro_internvl_baseline": lo.macro, "omission_n_defined": lo.n_defined})
        for base in MODELS:
            per_lec = collections.defaultdict(dict)
            for (l, s), o in per.items():
                per_lec[l][s] = o
            res = M.union_relative_omission(per, base, MODELS)
            agg_macro, agg_micro = {}, {}
            for l, d in per_lec.items():
                ratios, om, un = [], 0, 0
                for o in d.values():
                    b0 = o.get(base)
                    if not isinstance(b0, frozenset):
                        continue
                    u = frozenset().union(*[o[m] for m in MODELS if isinstance(o.get(m), frozenset)])
                    if u:
                        ratios.append(len(u - b0) / len(u))
                        om += len(u - b0)
                        un += len(u)
                agg_macro[l], agg_micro[l] = (sum(ratios), len(ratios)), (om, un)
            bm, bi = boot(agg_macro, ratio_stat, a.n_boot), boot(agg_micro, ratio_stat, a.n_boot)
            assert res.macro is None or abs(res.macro - bm["point"]) < 1e-12, "macro mismatch with metrics.union_relative_omission"
            om_rows.append({"task": task, "identity": ident, "itemset": iset, "baseline": base,
                            "role": "primary (spec §7)" if base == BASELINE else "supplementary (same definition, baseline varied)",
                            "n_slides": res.n_slides, "n_baseline_ineligible": res.n_baseline_ineligible, "n_union_empty_undefined": res.n_union_empty,
                            "n_defined": res.n_defined, "macro": res.macro, "macro_ci_low": bm.get("ci_low"), "macro_ci_high": bm.get("ci_high"),
                            "micro": res.micro, "micro_ci_low": bi.get("ci_low"), "micro_ci_high": bi.get("ci_high"),
                            "sum_union": res.sum_union, "sum_omitted": res.sum_omitted})
    sa_dict = {"task": "task", "identity": "item identity (spec §4-5): term | term+cat | spo | so", "itemset": "primary | S1 | S2 (spec §2b)",
               "lecture": "lecture", "slide": "slide", "n_models_eligible": "models with an eligible record (0-4)",
               "n_pairs": "eligible model pairs (0-6)", "n_pairs_both_empty": "pairs where both sets are empty (distance 0 by convention)",
               "dispersion": "mean pairwise Jaccard distance over eligible pairs (spec §6)", "dispersion_excl_both_empty": "same excluding both-empty pairs",
               "union_breadth": "|union| over eligible models; descriptive breadth, NOT disagreement", "mean_set_size": "mean |set| over eligible models",
               "n_blank": "eligible models with an empty set", "support_k2": "share of union items in >=2 eligible models",
               "support_k3": "share in >=3", "support_k4": "share in all 4", "ineligible": "model:reason for ineligible models (failures are not empty sets)",
               **{f"d[{p}]": f"Jaccard distance for pair {p} (blank if either is ineligible)" for p in pair_names}}
    write_csv(a.out, "slide_agreement.csv", sa_rows, sa_dict)
    write_csv(a.out, "agreement_summary.csv", summ_rows, {
        "task": "task", "identity": "item identity", "itemset": "item set", "statistic": "see docs/04 §6; union breadth is descriptive only",
        "n_units": "denominator: slides (or model pairs for pair-weighted / pair_distance)", "point": "estimate over all units",
        "ci_low": "lecture-cluster bootstrap percentile 95% CI (B=n_boot, seed 20261028)", "ci_high": "same",
        "n_clusters": "lectures", "n_undefined_replicates": "bootstrap replicates with no defined value"})
    write_csv(a.out, "lecture_agreement.csv", lec_rows, {
        "task": "task", "identity": "item identity", "itemset": "item set", "lecture": "lecture", "n_slides": "slides in lecture",
        "n_slides_npairs6": "slides where all 4 models are eligible", "slide_macro_dispersion_npairs6": "mean per-slide dispersion over those slides",
        "mean_union_breadth_all4": "mean union breadth over slides with 4 eligible models (descriptive)",
        "omission_macro_internvl_baseline": "union-relative lexical omission, macro, baseline InternVL3-14B (spec §7)",
        "omission_n_defined": "denominator for the omission column"})
    write_csv(a.out, "omission.csv", om_rows, {
        "task": "task", "identity": "item identity", "itemset": "item set", "baseline": "single model B", "role": "primary or supplementary",
        "n_slides": "slides", "n_baseline_ineligible": "slides excluded because B is ineligible", "n_union_empty_undefined": "slides with empty union (undefined, not 0)",
        "n_defined": "denominator for macro", "macro": "mean over defined slides of |U\\B|/|U| (union-relative lexical omission; NOT recall)",
        "macro_ci_low": "lecture-cluster 95% CI", "macro_ci_high": "same", "micro": "sum|U\\B| / sum|U|", "micro_ci_low": "same", "micro_ci_high": "same",
        "sum_union": "sum |U| over defined slides", "sum_omitted": "sum |U\\B|"})

    # ---- category disagreement (concepts, term-matched pairs)
    cat_rows = []
    for iset in ITEMSETS:
        flt = item_filter("concepts", iset)
        agg = collections.defaultdict(lambda: [0, 0])
        for (l, s) in slides:
            cats = {}
            for m in MODELS:
                r = idx.get((m, l, s, "concepts"))
                if r and r["eligible"]:
                    d = collections.defaultdict(set)
                    for it in r["items"]:
                        if isinstance(it, dict) and flt(it) and M.concept_key(it):
                            d[M.concept_key(it)].add(M.norm(it.get("category")))
                    cats[m] = d
            for x, y in itertools.combinations(sorted(cats), 2):
                for term in set(cats[x]) & set(cats[y]):
                    agg[l][1] += 1
                    agg[l][0] += cats[x][term] != cats[y][term]
        n = sum(v[1] for v in agg.values())
        b = boot({l: tuple(v) for l, v in agg.items()}, ratio_stat, a.n_boot) if n else {}
        cat_rows.append({"itemset": iset, "n_term_matched_pairs": n, "n_category_differs": sum(v[0] for v in agg.values()),
                         "share": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high")})
    write_csv(a.out, "category_disagreement.csv", cat_rows, {
        "itemset": "item set", "n_term_matched_pairs": "denominator: (slide, model pair, normalised term) present in both models",
        "n_category_differs": "pairs whose sets of normalised categories for that term are not equal", "share": "n_category_differs / n_term_matched_pairs",
        "ci_low": "lecture-cluster 95% CI", "ci_high": "same"})

    # ---- semantic-equivalence candidates (spec §9): for expert audit only
    cand = []
    for task in ("concepts", "triples"):
        per = obs[(task, PRIMARY_IDENTITY[task], "primary")]
        for (l, s), o in per.items():
            el = [m for m in MODELS if isinstance(o[m], frozenset)]
            for x, y in itertools.combinations(el, 2):
                fx = {(" | ".join(k) if isinstance(k, tuple) else k): k for k in o[x]}
                fy = {(" | ".join(k) if isinstance(k, tuple) else k): k for k in o[y]}
                for u, v, sim in M.candidate_alignment(fx, fy):
                    if u != v:
                        cand.append({"task": task, "lecture": l, "slide": s, "model_a": SHORT[x], "item_a": u, "model_b": SHORT[y], "item_b": v,
                                     "char3_dice": sim, "status": "candidate_for_expert_audit"})
    write_csv(a.out, "equivalence_candidates.csv", cand, {
        "task": "task", "lecture": "lecture", "slide": "slide", "model_a": "model", "item_a": "normalised item", "model_b": "model",
        "item_b": "normalised item", "char3_dice": "char-trigram Dice similarity (>=0.8, non-identical)",
        "status": "always candidate_for_expert_audit; NOT an equivalence judgement and NOT used in any agreement figure"})

    prov = {"script": "scripts/analyze_corpus.py", "script_sha256": sha256(os.path.abspath(__file__)),
            "metrics_py_sha256": sha256(os.path.join(ROOT, "src/slidechain_rev/metrics.py")), "metrics_version": M.METRICS_VERSION,
            "norm_version": M.NORM_VERSION, "parser_versions": sorted({r["parser_version"] for r in recs}),
            "runs": [os.path.relpath(os.path.abspath(r), ROOT) for r in a.runs], "n_records": len(recs), "lectures": lectures,
            "n_missing_records": len(missing), "missing_records_head": [list(x) for x in missing[:20]],
            "inventory_sha256": sha256(os.path.join(a.out, "inventory.csv")),
            "config": os.path.relpath(a.config, ROOT), "config_sha256_file": sha256(a.config),
            "n_boot": a.n_boot, "bootstrap_seed": 20261028, "label": a.label, "command": sys.argv, "host": platform.node(),
            "python": platform.python_version(), "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seconds": round(time.time() - t0, 1)}
    json.dump(prov, open(os.path.join(a.out, "run_provenance.json"), "w"), indent=1)
    print(json.dumps({k: prov[k] for k in ("n_records", "lectures", "n_missing_records", "seconds")}))


if __name__ == "__main__":
    main()
