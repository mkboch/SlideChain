"""Part 7: four AI-generated semantic-assessment outputs (P01-P04), reviewed by two researchers.

NOT human-expert annotation, NOT a gold standard, NOT adjudicated accuracy. Agreement and descriptive label
distributions only; no precision/recall/F1, correctness, hallucination or grounding-accuracy rates are computed.
The evaluator model identities and configurations are not recorded anywhere on the server: UNKNOWN.

Reads the protected originals in place (annotations/received/four_rater_pilot_v1/output{1..4}.csv, read-only),
verifies their SHA-256 against the receipt, and writes ONLY content-free aggregates (no item text, no notes text).
Krippendorff's alpha (nominal) is implemented here from the values-by-units formulation, independently of the
repository's coincidence-matrix code; the lecture-cluster bootstrap replicates the frozen protocol (B=10000,
seed 20261028, random.Random over sorted lecture keys) and a numpy stream gives an independent interval.
"""
from __future__ import annotations

import collections
import csv
import itertools
import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, Master, norm, read_csv, sha256_file, write_csv, write_json

AE = OUT / "ai_evaluation"
RECV = ROOT / "annotations/received/four_rater_pilot_v1"
EXPECTED = {"output1.csv": "63a3fa6d35bf662030dc0778caa6b23ccb3ed94ff3d2e488e5949ee8ce62bed9",
            "output2.csv": "d6ba94947d06887ac985ae8d478d723424f0ec9dc58399f3cf548a480fb678c8",
            "output3.csv": "d2894a93f7677f05f1429346781cb9cf37d576747d206e67a11222ef07900f86",
            "output4.csv": "9a583f37d011f7cdcfb862d5c1bf49149263ad17ab329e41e3acf623b367777c"}
PIDS = ["P01", "P02", "P03", "P04"]
EXCL = ("unsure", "")
FIELDS = [("B_concept", "categories_correct"), ("B_concept", "relevance"), ("B_concept", "correct"), ("B_concept", "support"),
          ("B_triple", "subject_ok"), ("B_triple", "object_ok"), ("B_triple", "predicate_ok"), ("B_triple", "direction_ok"),
          ("B_triple", "relation"), ("B_triple", "support"), ("C_concept_pair", "verdict"), ("C_triple_pair", "verdict")]
FIXED = ["row_id", "row_type", "slide_key", "item_id", "item_a_id", "item_b_id", "content_status", "item", "categories_proposed", "s", "p", "o", "item_a", "item_b"]


def concept_positive(r):
    if any(r[k] in EXCL for k in ("correct", "relevance", "support")):
        return ""
    return str(r["correct"] == "yes" and r["relevance"] in ("key", "peripheral") and r["support"] in ("transcript", "image", "both"))


def triple_positive(r):
    ks = ("subject_ok", "object_ok", "predicate_ok", "direction_ok", "relation")
    if any(r[k] in EXCL for k in ks):
        return ""
    return str(all(r[k] == "yes" for k in ks[:4]) and r["relation"] == "supported")


def eq_vs_not(r):
    return "" if r["verdict"] in EXCL else str(r["verdict"] == "equivalent")


DERIVED = [("B_concept", "concept_positive", concept_positive), ("B_triple", "triple_positive", triple_positive),
           ("C_concept_pair", "equivalent_vs_not", eq_vs_not), ("C_triple_pair", "equivalent_vs_not", eq_vs_not)]


def label(r, field):
    v = r[field].strip()
    if field == "categories_correct" and v not in ("none", "unsure", ""):
        v = "|".join(sorted(v.split("|")))
    return v


# ---------------------------------------------------------------- independent alpha (values-by-units form)
def unit_stats(labels):
    """returns (observed disagreement contribution D_u = sum_{c!=k} n_uc n_uk / (m_u - 1), value counts n_c) for a unit."""
    vals = [v for v in labels if v not in EXCL]
    m = len(vals)
    if m < 2:
        return 0.0, collections.Counter()
    c = collections.Counter(vals)
    d = sum(c[a] * c[b] for a in c for b in c if a != b) / (m - 1)
    return d, c


def alpha_from(D, nc):
    n = sum(nc.values())
    if n <= 1:
        return None
    de = sum(nc[a] * nc[b] for a in nc for b in nc if a != b)
    return None if de == 0 else 1 - (n - 1) * D / de


def alpha_boot(units, n_boot=10000, seed=20261028):
    by = collections.defaultdict(lambda: [0.0, collections.Counter()])
    for lec, labs in units:
        d, c = unit_stats(labs)
        by[lec][0] += d
        by[lec][1].update(c)
    keys = sorted(by)
    D = sum(by[k][0] for k in keys)
    nc = collections.Counter()
    for k in keys:
        nc.update(by[k][1])
    point = alpha_from(D, nc)
    rng, reps, und = random.Random(seed), [], 0
    for _ in range(n_boot):
        DD, cc = 0.0, collections.Counter()
        for k in (rng.choice(keys) for _ in keys):
            DD += by[k][0]
            cc.update(by[k][1])
        a = alpha_from(DD, cc)
        if a is None:
            und += 1
        else:
            reps.append(a)
    reps.sort()
    lo, hi = reps[int(0.025 * (len(reps) - 1))], reps[int(0.975 * (len(reps) - 1))]
    # independent numpy stream
    cats = sorted(nc)
    Dv = np.array([by[k][0] for k in keys])
    Nv = np.array([[by[k][1][c] for c in cats] for k in keys], dtype=float)
    g = np.random.default_rng(seed)
    idx = g.integers(0, len(keys), size=(n_boot, len(keys)))
    DDs = Dv[idx].sum(1)
    NN = Nv[idx].sum(1)
    n = NN.sum(1)
    de = n ** 2 - (NN ** 2).sum(1)
    ok = de > 0
    al = 1 - (n[ok] - 1) * DDs[ok] / de[ok]
    return {"alpha": point, "ci_low": lo, "ci_high": hi, "n_undefined": und, "n_clusters": len(keys),
            "ci_low_numpy": float(np.quantile(al, 0.025)), "ci_high_numpy": float(np.quantile(al, 0.975))}


def kappa(x, y):
    pairs = [(a, b) for a, b in zip(x, y) if a not in EXCL and b not in EXCL]
    n = len(pairs)
    if not n:
        return None, 0, None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n ** 2
    return (None if pe == 1 else (po - pe) / (1 - pe)), n, po


def fleiss(units):
    full = [l for _, l in units if all(v not in EXCL for v in l)]
    if not full:
        return None
    cats = sorted({v for l in full for v in l})
    N, nr = len(full), 4
    P = [(sum(l.count(c) ** 2 for c in cats) - nr) / (nr * (nr - 1)) for l in full]
    pj = [sum(l.count(c) for l in full) / (N * nr) for c in cats]
    Pb, Pe = sum(P) / N, sum(p * p for p in pj)
    return None if Pe == 1 else (Pb - Pe) / (1 - Pe)


def main():
    M = Master("ai_evaluation", "scripts/s05_ai_evaluation.py")
    val, data, headers = [], {}, {}
    for i, pid in enumerate(PIDS, 1):
        f = RECV / f"output{i}.csv"
        h = sha256_file(f)
        with open(f, newline="", encoding="utf-8-sig") as fh:
            rd = csv.DictReader(fh)
            rows = list(rd)
            headers[pid] = rd.fieldnames
        data[pid] = {r["row_id"]: {k: (v or "").strip() for k, v in r.items()} for r in rows}
        val.append({"file": f.name, "participant_id": pid, "sha256": h, "sha256_matches_receipt": h == EXPECTED[f.name],
                    "n_rows": len(rows), "n_unique_row_ids": len(data[pid]), "participant_id_column_values": ";".join(sorted({r["participant_id"] for r in rows})),
                    "bytes": f.stat().st_size, "read_only_mode": oct(f.stat().st_mode & 0o777)})
    ids = [set(data[p]) for p in PIDS]
    same_ids = all(x == ids[0] for x in ids)
    tmpl = data["P01"]
    fixed_mismatch = sum(1 for rid in ids[0] for p in PIDS[1:] for k in FIXED if k in tmpl[rid] and data[p][rid].get(k, "") != tmpl[rid].get(k, ""))
    for v in val:
        v.update({"row_ids_identical_across_files": same_ids, "fixed_and_content_cells_identical_across_files": fixed_mismatch == 0,
                  "header_identical_to_P01": headers[v["participant_id"]] == headers["P01"]})
    comp = collections.Counter(tmpl[r]["row_type"] for r in tmpl)
    slides = sorted({tmpl[r]["slide_key"] for r in tmpl if tmpl[r]["slide_key"]})
    lectures = sorted({int(s.split("_")[0][1:]) for s in slides})
    write_csv(AE / "ai_evaluator_file_validation.csv", val)

    def units(rt, field=None, derive=None):
        out = []
        for rid in sorted(r for r in tmpl if tmpl[r]["row_type"] == rt):
            labs = [derive(data[p][rid]) if derive else label(data[p][rid], field) for p in PIDS]
            out.append((int(tmpl[rid]["slide_key"].split("_")[0][1:]), labs))
        return out

    prev_json = json.loads((ROOT / "results/human_eval/four_rater_pilot_v1/agreement.json").read_text())
    sup = {(r["row_type"], r["field"]): r for r in read_csv(ROOT / "results/human_eval/four_rater_pilot_v1/supplied_analysis/inter_rater_agreement.csv")}
    agr, kap, dist, maj, boots = [], [], [], [], []
    specs = [(rt, f, None, "field") for rt, f in FIELDS] + [(rt, f, d, "derived") for rt, f, d in DERIVED]
    for rt, f, d, kind in specs:
        U = units(rt, f, d) if d is None else units(rt, derive=d)
        a = alpha_boot(U)
        ks = []
        for (i, x), (j, y) in itertools.combinations(enumerate(PIDS), 2):
            k, n, po = kappa([l[i] for _, l in U], [l[j] for _, l in U])
            ks.append(k)
            kap.append({"row_type": rt, "field": f, "kind": kind, "pair": f"{x}-{y}", "cohen_kappa": k, "n_used": n, "percent_agreement": po})
        full = [l for _, l in U if all(v not in EXCL for v in l)]
        unanimous = sum(len(set(l)) == 1 for l in full)
        strict = collections.Counter()
        for _, l in U:
            c = collections.Counter(v for v in l if v not in EXCL)
            top = c.most_common(1)
            strict[top[0][0] if top and top[0][1] >= 3 else "NO_STRICT_MAJORITY"] += 1
        pj = prev_json["fields" if kind == "field" else "derived"].get(f"{rt}.{f}", {})
        sp = sup.get((rt, f), {})
        row = {"row_type": rt, "field": f, "kind": kind, "n_units": len(U), "n_units_all_four_usable": len(full),
               "n_lectures": a["n_clusters"], "krippendorff_alpha_nominal": a["alpha"], "alpha_ci_low": a["ci_low"], "alpha_ci_high": a["ci_high"],
               "alpha_ci_low_numpy": a["ci_low_numpy"], "alpha_ci_high_numpy": a["ci_high_numpy"],
               "mean_pairwise_cohen_kappa": sum(k for k in ks if k is not None) / len([k for k in ks if k is not None]),
               "fleiss_kappa": fleiss(U), "four_way_unanimity_n": unanimous, "four_way_unanimity_share": unanimous / len(full) if full else None,
               "strict_majority_n": len(U) - strict["NO_STRICT_MAJORITY"], "no_strict_majority_n": strict["NO_STRICT_MAJORITY"],
               "unsure_count_all_raters": sum(l.count("unsure") for _, l in U), "blank_count_all_raters": sum(l.count("") for _, l in U) if d is None else None,
               "previous_alpha_repo": pj.get("alpha"), "previous_ci_repo": f"[{pj.get('ci_low')}, {pj.get('ci_high')}]" if pj else "",
               "supplied_analysis_alpha": sp.get("krippendorff_alpha"), "supplied_analysis_ci": f"[{sp.get('krippendorff_alpha_ci_low')}, {sp.get('krippendorff_alpha_ci_high')}]" if sp else "",
               "matches_repo_alpha_and_ci": bool(pj) and abs(pj["alpha"] - a["alpha"]) < 1e-9 and abs(pj["ci_low"] - a["ci_low"]) < 1e-9 and abs(pj["ci_high"] - a["ci_high"]) < 1e-9,
               "matches_supplied_alpha": (abs(float(sp["krippendorff_alpha"]) - a["alpha"]) < 1e-9) if sp else None,
               "interpretation": "agreement among four AI-generated assessment outputs; not accuracy"}
        agr.append(row)
        boots.append({k: row[k] for k in ("row_type", "field", "kind", "krippendorff_alpha_nominal", "alpha_ci_low", "alpha_ci_high", "alpha_ci_low_numpy", "alpha_ci_high_numpy", "n_lectures")}
                     | {"method": "lecture-cluster percentile bootstrap, B=10000, seed 20261028 (replica: random.Random over 21 sorted lecture keys; numpy: PCG64)",
                        "supplied_analysis_ci": row["supplied_analysis_ci"]})
        for lab, n in sorted(strict.items()):
            maj.append({"row_type": rt, "field": f, "kind": kind, "strict_majority_label": lab, "n": n, "n_items": len(U),
                        "definition": ">=3 of the 4 outputs give this label (unsure/blank not counted)"})
        for i, p in enumerate(PIDS):
            c = collections.Counter(l[i] for _, l in U)
            for lab, n in sorted(c.items()):
                dist.append({"participant_id": p, "row_type": rt, "field": f, "kind": kind, "label": lab if lab else "(blank)", "n": n, "n_items": len(U), "share": n / len(U)})
    write_csv(AE / "ai_evaluator_agreement_all_fields.csv", agr)
    write_csv(AE / "ai_evaluator_pairwise_kappa.csv", kap)
    write_csv(AE / "ai_evaluator_label_distributions.csv", dist)
    write_csv(AE / "ai_evaluator_majority_vote_counts.csv", maj)
    write_csv(AE / "ai_evaluator_bootstrap_intervals.csv", boots)
    write_csv(OUT / "figure_data" / "fig_ai_evaluation_agreement.csv", [{"figure_id": "AI-agreement", **{k: r[k] for k in ("row_type", "field", "kind", "n_units", "krippendorff_alpha_nominal", "alpha_ci_low", "alpha_ci_high", "mean_pairwise_cohen_kappa", "four_way_unanimity_share")}} for r in agr])
    write_csv(OUT / "figure_data" / "fig_ai_evaluation_label_distributions.csv", [{"figure_id": "AI-labels", **r} for r in dist])

    # Task A reference inventories (exact norm-v1 overlap; content-free counts)
    inv = {p: collections.defaultdict(set) for p in PIDS}
    rel_n = {}
    for p in PIDS:
        for rid, r in data[p].items():
            if r["row_type"] == "A_concept" and r["ref_item"]:
                inv[p][r["slide_key"]].add(norm(r["ref_item"]))
        rel_n[p] = sum(1 for r in data[p].values() if r["row_type"] == "A_relation" and r["ref_s"])
    ov = []
    for x, y in itertools.combinations(PIDS, 2):
        m = sum(len(inv[x][s] & inv[y][s]) for s in slides)
        nx, ny = sum(len(v) for v in inv[x].values()), sum(len(v) for v in inv[y].values())
        ov.append({"pair": f"{x}-{y}", "matched_exact_strings": m, "n_x": nx, "n_y": ny, "dice_overlap": 2 * m / (nx + ny),
                   "previous_repo": prev_json["task_a"]["pairwise_exact_concept_overlap_f1"][f"{x}-{y}"],
                   "note": "exact norm-v1 string overlap between two AI outputs' reference lists; a lower bound on inventory agreement; NOT a recall/F1 against truth"})
    ov += [{"pair": f"{p} (inventory size)", "n_x": sum(len(v) for v in inv[p].values()), "n_y": rel_n[p],
            "note": "n_x = unique normalised reference concepts; n_y = reference relations with a subject"} for p in PIDS]
    write_csv(AE / "ai_evaluator_reference_overlap.csv", ov)

    # content-free provenance diagnostics (no note text exported)
    notes_stats = {}
    for p in PIDS:
        nn = [r["notes"] for r in data[p].values() if r["notes"]]
        c = collections.Counter(nn)
        notes_stats[p] = {"rows_with_notes": len(nn), "distinct_notes": len(c), "max_repeats_of_one_note": max(c.values()) if c else 0}
    total_judg = sum(1 for rt, f in FIELDS for p in PIDS for rid in tmpl if tmpl[rid]["row_type"] == rt)
    write_json(AE / "ai_evaluator_content_free_diagnostics.json", {
        "row_composition": dict(comp), "n_rows_per_file": len(tmpl), "n_slides": len(slides), "n_lectures": len(lectures),
        "unsure_total_all_fields_all_outputs": sum(r["unsure_count_all_raters"] for r in agr if r["kind"] == "field"),
        "field_judgements_total": total_judg, "notes": notes_stats})
    # ------------------------------------------------------------ master
    st = "RAW-RECOMPUTED"
    M.add("AI-files", "Evaluator output files received and hash-verified", sum(v["sha256_matches_receipt"] for v in val), "files", st, n=4,
          source="annotations/received/four_rater_pilot_v1/output1.csv", notes="protected originals read in place, read-only; item text never exported")
    M.add("AI-rows", "Rows per evaluator file", len(tmpl), "rows", st, notes=f"composition {dict(comp)}; slides {len(slides)}; lectures {len(lectures)}", previous=3958)
    prev_alpha = {("B_concept", "correct"): 0.183, ("B_triple", "relation"): 0.752, ("C_concept_pair", "verdict"): 0.761, ("C_triple_pair", "verdict"): 0.571}
    for r in agr:
        M.add(f"AI-alpha-{r['row_type']}-{r['field']}", f"Krippendorff alpha (nominal) among 4 AI-generated outputs: {r['row_type']}.{r['field']}",
              r["krippendorff_alpha_nominal"], "alpha", st if r["matches_repo_alpha_and_ci"] else "CONTRADICTED", n=r["n_units"],
              denom="items judged by all four outputs (unsure/blank excluded and counted)", lo=r["alpha_ci_low"], hi=r["alpha_ci_high"],
              unc="lecture-cluster bootstrap B=10000 seed 20261028 (21 lectures)", task=r["row_type"],
              source="results/human_eval/four_rater_pilot_v1/agreement.json", previous=prev_alpha.get((r["row_type"], r["field"])),
              notes=f"mean pairwise kappa {r['mean_pairwise_cohen_kappa']:.3f}; unanimity {r['four_way_unanimity_share']:.3f}; supplied-analysis CI {r['supplied_analysis_ci']}; "
                    "AI-generated outputs reviewed by two researchers; not human-expert, not accuracy")
    M.save()
    print(json.dumps({"files": val, "composition": dict(comp), "slides": len(slides), "lectures": len(lectures), "fixed_mismatch": fixed_mismatch,
                      "agreement": [(r["row_type"], r["field"], round(r["krippendorff_alpha_nominal"], 4), round(r["alpha_ci_low"], 4), round(r["alpha_ci_high"], 4),
                                     r["matches_repo_alpha_and_ci"], r["matches_supplied_alpha"], r["unsure_count_all_raters"]) for r in agr],
                      "notes": notes_stats}, indent=1, default=str))


if __name__ == "__main__":
    main()
