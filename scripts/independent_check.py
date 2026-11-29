"""Independent second calculation of the headline semantic numbers (Phase L3).

Re-implemented from the written spec (docs/04 v1.0 §2b-§7) WITHOUT importing slidechain_rev.metrics or scripts/analyze_corpus.py, reading
raw generation records directly. Compares against an analyze_corpus.py output directory and reports every mismatch.
Checked: outcome counts per model x task; per item set (primary, S1) and task (concepts: term, triples: spo): slide-macro dispersion
(n_pairs = 6 and >= 1), pair-weighted dispersion, the six pair distances, union breadth mean (n_pairs = 6), union-relative omission
macro and micro for each baseline. Point estimates only (CIs are not re-derived).
Usage: python3 -I scripts/independent_check.py <analysis_dir> <run_dir> [<run_dir> ...]
"""
import collections
import csv
import glob
import itertools
import json
import os
import re
import sys
import unicodedata

MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
SHORT = dict(zip(MODELS, ["InternVL3-14B", "Qwen2-VL-7B", "Qwen3-VL-4B", "LLaVA-OV-7B"]))
ELIGIBLE = {"ok_nonempty", "ok_empty"}
STATUSES = ["ok_nonempty", "ok_empty", "truncated", "invalid_json", "schema_invalid", "empty_answer"]
QMAP = {"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}
EDGE = " \t\n.,;:!?\"'`()[]{}"
TOL = 5e-6


def n1(s):  # norm-v1, from the spec text
    if not isinstance(s, str):
        return ""
    s = "".join(QMAP.get(ch, ch) for ch in unicodedata.normalize("NFKC", s)).casefold()
    return " ".join(s.split()).strip(EDGE) if s.strip() else ""


def ident(task, it):
    if task == "concepts":
        return n1(it.get("term")) or None
    s, o = n1(it.get("s")), n1(it.get("o"))
    p = re.sub(r"\s+", "_", n1(it.get("p"))) if isinstance(it.get("p"), str) else ""
    return (s, p, o) if s and p and o else None


def item_ok(task, itemset, it):
    if not it.get("schema_valid"):
        return False
    return itemset == "primary" or bool(it.get("category_allowed" if task == "concepts" else "predicate_allowed"))


def load(runs):
    recs = {}
    for run in runs:
        for f in glob.glob(os.path.join(run, "generations", "*", "L*.json")):
            r = json.load(open(f))
            k = (r["lecture"], r["slide"], r["model"], r["task"])
            if k in recs:
                sys.exit(f"duplicate record {k}")
            recs[k] = r
    return recs


def jd(a, b):
    u = a | b
    return 0.0 if not u else 1 - len(a & b) / len(u)


def compute(recs):
    out = {}
    oc = collections.defaultdict(collections.Counter)
    for (lec, s, m, t), r in recs.items():
        st = "harness_error" if r["generation_status"] == "generation_error" else (r.get("parse") or {}).get("status")
        oc[(m, t)][st] += 1
        oc[(m, t)]["n_records"] += 1
    out["outcomes"] = oc
    slides = sorted({(k[0], k[1]) for k in recs})
    for task in ("concepts", "triples"):
        for iset in ("primary", "S1"):
            sets = {}
            for sl in slides:
                for m in MODELS:
                    r = recs.get((*sl, m, task))
                    if r and r["generation_status"] != "generation_error" and r["parse"]["status"] in ELIGIBLE:
                        sets[(sl, m)] = frozenset(x for x in (ident(task, it) for it in r["parse"]["items"] if item_ok(task, iset, it)) if x)
            D6, Dge1, pooled, ub6 = [], [], [], []
            pair = collections.defaultdict(list)
            for sl in slides:
                el = [m for m in MODELS if (sl, m) in sets]
                ds = []
                for a, b in itertools.combinations(el, 2):
                    d = jd(sets[(sl, a)], sets[(sl, b)])
                    ds.append(d)
                    pair[(a, b)].append(d)
                pooled += ds
                if ds:
                    Dge1.append(sum(ds) / len(ds))
                if len(ds) == 6:
                    D6.append(sum(ds) / 6)
                    ub6.append(len(frozenset().union(*(sets[(sl, m)] for m in el))))
            res = {"slide_macro_dispersion_npairs6": (len(D6), sum(D6) / len(D6)),
                   "slide_macro_dispersion_npairs_ge1": (len(Dge1), sum(Dge1) / len(Dge1)),
                   "pair_weighted_dispersion": (len(pooled), sum(pooled) / len(pooled)),
                   "union_breadth_mean_descriptive": (len(ub6), sum(ub6) / len(ub6))}
            for (a, b), v in pair.items():
                res[f"pair_distance[{SHORT[a]}|{SHORT[b]}]"] = (len(v), sum(v) / len(v))
            om = {}
            for base in MODELS:
                fr, so, su = [], 0, 0
                for sl in slides:
                    if (sl, base) not in sets:
                        continue
                    U = frozenset().union(*(sets[(sl, m)] for m in MODELS if (sl, m) in sets))
                    if not U:
                        continue
                    miss = len(U - sets[(sl, base)])
                    fr.append(miss / len(U))
                    so += miss
                    su += len(U)
                om[base] = {"n_defined": len(fr), "macro": sum(fr) / len(fr) if fr else None, "micro": so / su if su else None,
                            "sum_union": su, "sum_omitted": so}
            out[(task, iset)] = {"agreement": res, "omission": om}
    return out


def main(adir, runs):
    calc = compute(load(runs))
    rd = lambda n: list(csv.DictReader(open(os.path.join(adir, n))))  # noqa: E731
    mism, n_checked = [], 0
    for row in rd("outcomes_by_model_task.csv"):
        if row["scope"] != "all_final":
            continue
        c = calc["outcomes"][(row["model"], row["task"])]
        for k in ["n_records", "harness_error"] + STATUSES:
            n_checked += 1
            if int(row[k]) != c.get(k, 0):
                mism.append(f"outcomes {row['model']}/{row['task']} {k}: analysis {row[k]} vs independent {c.get(k, 0)}")
    prim = {"concepts": "term", "triples": "spo"}
    for row in rd("agreement_summary.csv"):
        if row["identity"] != prim[row["task"]] or row["itemset"] not in ("primary", "S1"):
            continue
        got = calc[(row["task"], row["itemset"])]["agreement"].get(row["statistic"])
        if got is None:
            continue
        n_checked += 1
        if int(row["n_units"]) != got[0] or abs(float(row["point"]) - got[1]) > TOL:
            mism.append(f"{row['task']}/{row['itemset']} {row['statistic']}: analysis n={row['n_units']} {row['point']} vs independent n={got[0]} {got[1]:.6f}")
    for row in rd("omission.csv"):
        if row["identity"] != prim[row["task"]] or row["itemset"] not in ("primary", "S1"):
            continue
        got = calc[(row["task"], row["itemset"])]["omission"][row["baseline"]]
        for k in ("n_defined", "sum_union", "sum_omitted"):
            n_checked += 1
            if int(row[k]) != got[k]:
                mism.append(f"omission {row['task']}/{row['itemset']} {SHORT[row['baseline']]} {k}: {row[k]} vs {got[k]}")
        for k in ("macro", "micro"):
            n_checked += 1
            if got[k] is None or abs(float(row[k]) - got[k]) > TOL:
                mism.append(f"omission {row['task']}/{row['itemset']} {SHORT[row['baseline']]} {k}: {row[k]} vs {got[k]}")
    rep = {"analysis_dir": adir, "runs": runs, "values_checked": n_checked, "mismatches": mism, "ok": not mism,
           "method": "independent re-implementation from docs/04 v1.0 text; point estimates only"}
    json.dump(rep, open(os.path.join(adir, "independent_check.json"), "w"), indent=1)
    print(json.dumps({k: v for k, v in rep.items() if k != "mismatches"}), *mism[:40], sep="\n")
    return 0 if not mism else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
