"""Lexical-to-semantic matching sensitivity, predeclared in configs/lexical_matching_sensitivity_v1.json (commit 5ea9d04). CPU only.

Reuses scripts/analyze_corpus.py (loader, eligibility, item filter, keys, bootstrap) on the frozen primary run, so M0 reproduces the
published exact-set estimands; M1/M2 change only how two items are judged to match. A match is a lexical candidate, never a statement
of semantic equivalence or correctness. Writes results/analysis/matching_sensitivity_v1/{summary.csv, provenance.json}.
Usage: python3 -I scripts/lexical_matching_sensitivity.py
"""
import collections
import csv
import glob
import hashlib
import itertools
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze_corpus as AC  # noqa: E402

M = AC.M
ROOT = AC.ROOT
CFG = os.path.join(ROOT, "configs/lexical_matching_sensitivity_v1.json")
OUT = os.path.join(ROOT, "results/analysis/matching_sensitivity_v1")
cfg = json.load(open(CFG))
STOP = frozenset(cfg["stopwords"])
TH = cfg["thresholds_fixed"]["M2_dice"]


def tok(s):
    out = []
    for t in str(s).split():
        if t in STOP:
            continue
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return " ".join(sorted(out))


def m1_key(task, k):
    return tok(k) if task == "concepts" else tuple(tok(x) for x in k)


def dice(task, x, y):
    if task == "concepts":
        return 1.0 if x == y else M.char_ngram_similarity(x, y)
    return min(1.0 if a == b else M.char_ngram_similarity(a, b) for a, b in zip(x, y))


def m2_distance(task, a, b):
    if not a and not b:
        return 0.0
    m = len(M.candidate_alignment(a, b, sim=lambda x, y: dice(task, x, y), threshold=TH))
    return 1.0 - m / (len(a) + len(b) - m)


def main():
    t0 = time.time()
    runs = [os.path.join(ROOT, "results/runs/qual_L18_v1_1")] + sorted(glob.glob(os.path.join(ROOT, "results/runs/prod_v2/L*")))
    recs = AC.load(runs)
    idx = {(r["model"], r["lecture"], r["slide"], r["task"]): r for r in recs}
    slides = sorted({(r["lecture"], r["slide"]) for r in recs})
    rows, examples = [], collections.Counter()
    for task in ("concepts", "triples"):
        kf, flt = AC.key_fn(task, AC.PRIMARY_IDENTITY[task]), AC.item_filter(task, "primary")
        per = {}
        for sl in slides:
            o = {}
            for m in AC.MODELS:
                r = idx.get((m, *sl, task))
                o[m] = M.item_set([it for it in r["items"] if isinstance(it, dict) and flt(it)], kf)[0] if r and r["eligible"] else None
            per[sl] = o
        for method in ("M0_exact", "M1_token_normalized", "M2_char_trigram_dice_0_8"):
            by_lec = collections.defaultdict(list)
            n_pairs = 0
            for (l, s), o in per.items():
                if any(o[m] is None for m in AC.MODELS):      # complete case: all four eligible (n_pairs == 6)
                    continue
                ds = []
                for x, y in itertools.combinations(AC.MODELS, 2):
                    a, b = o[x], o[y]
                    if method == "M0_exact":
                        d = M.jaccard_distance(a, b)
                    elif method == "M1_token_normalized":
                        d = M.jaccard_distance(frozenset(m1_key(task, k) for k in a), frozenset(m1_key(task, k) for k in b))
                    else:
                        d = m2_distance(task, a, b)
                    ds.append(d)
                n_pairs += len(ds)
                by_lec[l].append(sum(ds) / len(ds))
            agg = {l: (sum(v), len(v)) for l, v in by_lec.items()}
            b = AC.boot(agg, AC.ratio_stat, 10000)
            rows.append({"task": task, "method": method, "n_slides": sum(v[1] for v in agg.values()), "n_pairs": n_pairs,
                         "point": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high"), "n_clusters": b.get("n_clusters")})
            print(task, method, round(b["point"], 4), rows[-1]["n_slides"], flush=True)
    m0 = {r["task"]: r["point"] for r in rows if r["method"] == "M0_exact"}
    pub = {}
    for r in csv.DictReader(open(os.path.join(ROOT, "results/analysis/publication_v1/agreement_summary.csv"))):
        if r["itemset"] == "primary" and r["statistic"] == "slide_macro_dispersion_npairs6" and r["identity"] == AC.PRIMARY_IDENTITY[r["task"]]:
            pub[r["task"]] = float(r["point"])
    reproduced = {t: abs(m0[t] - pub[t]) < 1e-6 for t in m0}
    for r in rows:
        r["change_vs_M0"] = None if r["point"] is None else r["point"] - m0[r["task"]]
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()  # noqa: E731
    json.dump({"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "config": os.path.relpath(CFG, ROOT), "config_sha256": sha(CFG),
               "script_sha256": sha(os.path.abspath(__file__)), "analyze_corpus_sha256": sha(os.path.join(HERE, "analyze_corpus.py")),
               "metrics_sha256": sha(os.path.join(ROOT, "src/slidechain_rev/metrics.py")), "n_records": len(recs),
               "published_primary": pub, "M0_reproduces_published": reproduced, "summary_sha256": sha(os.path.join(OUT, "summary.csv")),
               "status": cfg["status"], "validation": cfg["validation"], "seconds": round(time.time() - t0, 1)},
              open(os.path.join(OUT, "provenance.json"), "w"), indent=1)
    print(json.dumps({"M0_reproduces_published": reproduced}))
    if not all(reproduced.values()):
        sys.exit("M0 does not reproduce the published primary estimands: sensitivity results must not be used")


if __name__ == "__main__":
    main()
