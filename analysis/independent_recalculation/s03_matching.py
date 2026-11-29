"""Part 5: matching sensitivity, re-implemented from the predeclared configurations
(configs/lexical_matching_sensitivity_v1.json, configs/embedding_matching_sensitivity_v1.json).

Exact (M0), token-normalised (M1), char-trigram Dice 0.8 greedy one-to-one (M2), and embedding matchers on the
preserved embedding cache (results/analysis/embedding_sensitivity_v1/cache/{primary,secondary}.npz; the cache itself is
spot-checked against fresh encodings by s03b_embedding_probes.py). One-to-one matching for embeddings: maximum
cardinality on the admissible graph, ties by maximum total similarity (assignment on 1000*admissible + similarity).
Distance = 1 - m / (|A| + |B| - m); both empty -> 0. Complete case; lecture-cluster bootstrap (protocol replica).
"""
from __future__ import annotations

import collections
import json
import pickle
import re
import statistics
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (MODELS, OUT, PAIRS, ROOT, SHORT, WORK, Master, boot_numpy, boot_replica, close, read_csv, write_csv,
                    write_json)

MD = OUT / "matching"
LCFG = json.loads((ROOT / "configs/lexical_matching_sensitivity_v1.json").read_text())
ECFG = json.loads((ROOT / "configs/embedding_matching_sensitivity_v1.json").read_text())
STOP = frozenset(LCFG["stopwords"])
TAUS = ECFG["thresholds"]
NEG = frozenset(ECFG["negation_tokens"])
EMB_ID = {"primary": ECFG["models"]["primary"]["id"], "secondary": ECFG["models"]["secondary"]["id"]}


# ------------------------------------------------------------------ lexical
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


def grams(s, n=3):
    s = "  " + s + " "
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def dice_str(x, y):
    if x == y:
        return 1.0
    a, b = grams(x), grams(y)
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def dice(task, x, y):
    return dice_str(x, y) if task == "concepts" else min(dice_str(a, b) for a, b in zip(x, y))


def greedy_matches(task, A, B, th=0.8):
    a, b = sorted(A), sorted(B)
    scored = sorted(((dice(task, x, y), x, y) for x in a for y in b), key=lambda t: (-t[0], t[1], t[2]))
    ua, ub, m = set(), set(), 0
    for s, x, y in scored:
        if s < th:
            break
        if x in ua or y in ub:
            continue
        ua.add(x); ub.add(y); m += 1
    return m


def dist_from_m(A, B, m):
    if not A and not B:
        return 0.0
    return 1.0 - m / (len(A) + len(B) - m)


# ------------------------------------------------------------------ embedding guards
def canonical_predicate(p):
    toks = [t for t in re.split(r"[_ ]+", p.lower()) if t]
    out = []
    for t in toks:
        t = {"is": "be", "are": "be", "be": "be", "was": "be", "were": "be", "has": "have", "have": "have", "had": "have"}.get(t, t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return " ".join(out)


def polarity(p, o):
    toks = re.split(r"[^a-z']+", (p.replace("_", " ") + " " + o).lower())
    return "neg" if any(t in NEG for t in toks if t) else "pos"


class Emb:
    def __init__(self, which):
        d = np.load(ROOT / f"results/analysis/embedding_sensitivity_v1/cache/{which}.npz", allow_pickle=False)
        self.idx = {t: i for i, t in enumerate(d["texts"].tolist())}
        self.v = d["vecs"].astype(np.float32)

    def mat(self, xs, ys):
        X = self.v[[self.idx[x] for x in xs]]
        Y = self.v[[self.idx[y] for y in ys]]
        S = X @ Y.T
        for i, x in enumerate(xs):          # identical strings -> exactly 1.0 (config)
            for j, y in enumerate(ys):
                if x == y:
                    S[i, j] = 1.0
        return S


def ptext(p):
    return p.replace("_", " ")


def match_count(adm, sim):
    if adm.size == 0 or not adm.any():
        return 0, 0.0
    w = np.where(adm, 1000.0 + sim, 0.0)
    r, c = linear_sum_assignment(w, maximize=True)
    sel = adm[r, c]
    return int(sel.sum()), float(sim[r, c][sel].sum())


def main():
    M = Master("matching", "scripts/s03_matching.py")
    data = pickle.load(open(WORK / "item_sets.pkl", "rb"))
    items = data["items"]
    slides = sorted({(k[1], k[2]) for k in items})
    cc = {t: [sl for sl in slides if all(items.get((m, *sl, t)) is not None for m in MODELS)] for t in ("concepts", "triples")}
    key = {"concepts": "term", "triples": "spo"}
    results = {}      # (task, model, method, tau) -> {lecture: [slide distances]}, plus pair-level
    pairlevel = collections.defaultdict(lambda: collections.defaultdict(list))  # (task,model,method,tau) -> pair -> [d]
    matches_per_pair = collections.defaultdict(list)

    def add(task, emb, method, tau, sl, pair, d, m=None):
        k = (task, emb, method, tau)
        results.setdefault(k, collections.defaultdict(lambda: collections.defaultdict(list)))[sl[0]][sl].append(d)
        pairlevel[k][pair].append(d)
        if m is not None:
            matches_per_pair[k].append(m)

    # lexical
    for task in ("concepts", "triples"):
        for sl in cc[task]:
            sets = {m: items[(m, *sl, task)][key[task]] for m in MODELS}
            for a, b in PAIRS:
                A, B = sets[a], sets[b]
                add(task, "none", "M0_exact", None, sl, (a, b), dist_from_m(A, B, len(A & B)))
                A1, B1 = frozenset(m1_key(task, x) for x in A), frozenset(m1_key(task, x) for x in B)
                add(task, "lexical", "M1_token_normalized", None, sl, (a, b), dist_from_m(A1, B1, len(A1 & B1)))
                add(task, "lexical", "M2_char_trigram_dice_0_8", 0.8, sl, (a, b), dist_from_m(A, B, greedy_matches(task, A, B)))
    # embedding
    for which in ("primary", "secondary"):
        E = Emb(which)
        mid = EMB_ID[which]
        for sl in cc["concepts"]:
            sets = {m: sorted(items[(m, *sl, "concepts")]["term"]) for m in MODELS}
            for a, b in PAIRS:
                A, B = sets[a], sets[b]
                S = E.mat(A, B) if A and B else np.zeros((len(A), len(B)), np.float32)
                for tau in TAUS:
                    m, _ = match_count(S >= tau - 1e-12, S) if A and B else (0, 0.0)
                    add("concepts", mid, "E_concept", tau, sl, (a, b), dist_from_m(A, B, m), m)
        for sl in cc["triples"]:
            sets = {m: sorted(items[(m, *sl, "triples")]["spo"]) for m in MODELS}
            for a, b in PAIRS:
                A, B = sets[a], sets[b]
                if A and B:
                    Ss = E.mat([x[0] for x in A], [y[0] for y in B])
                    So = E.mat([x[2] for x in A], [y[2] for y in B])
                    Sp = E.mat([ptext(x[1]) for x in A], [ptext(y[1]) for y in B])
                    Sf = E.mat([f"{x[0]} {ptext(x[1])} {x[2]}" for x in A], [f"{y[0]} {ptext(y[1])} {y[2]}" for y in B])
                    cpA = [canonical_predicate(x[1]) for x in A]; cpB = [canonical_predicate(y[1]) for y in B]
                    same_cp = np.array([[ca == cb for cb in cpB] for ca in cpA])
                    poA = [polarity(x[1], x[2]) for x in A]; poB = [polarity(y[1], y[2]) for y in B]
                    same_po = np.array([[pa == pb for pb in poB] for pa in poA])
                    exact = np.array([[x == y for y in B] for x in A])
                    Sso = np.minimum(Ss, So)
                for tau in TAUS:
                    t = tau - 1e-12
                    for meth in ("T_emb_so", "T_emb_full", "T_pred_strict", "T_pred_emb"):
                        if not (A and B):
                            add("triples", mid, meth, tau, sl, (a, b), dist_from_m(A, B, 0), 0)
                            continue
                        if meth == "T_emb_so":
                            adm, sim = (Ss >= t) & (So >= t), (Ss + So) / 2
                        elif meth == "T_emb_full":
                            adm, sim = Sf >= t, Sf
                        elif meth == "T_pred_strict":
                            adm, sim = (Ss >= t) & (So >= t) & same_cp & same_po, (Ss + So) / 2
                        else:
                            adm, sim = (Ss >= t) & (So >= t) & (Sp >= t) & same_po, (Ss + So + Sp) / 3
                        adm = adm | exact
                        m, _ = match_count(adm, np.where(exact, 1.0, sim))
                        add("triples", mid, meth, tau, sl, (a, b), dist_from_m(A, B, m), m)

    # ------------------------------------------------------------------ summarise
    pub_lex = {(r["task"], r["method"]): r for r in read_csv(ROOT / "results/analysis/matching_sensitivity_v1/summary.csv")}
    pub_emb = {(r["task"], r["model"], r["method"], r["tau"]): r for r in read_csv(ROOT / "results/analysis/embedding_sensitivity_v1/summary.csv")}
    rows, pair_rows, boot_rows = [], [], []
    base = {}
    for (task, emb, meth, tau), bylec in sorted(results.items(), key=lambda x: (x[0][0], x[0][1], x[0][2], x[0][3] or 0)):
        cl = {l: (sum(statistics.fmean(v) for v in d.values()), len(d)) for l, d in bylec.items()}
        rb, nb = boot_replica(cl), boot_numpy(cl)
        n_sl = sum(len(d) for d in bylec.values())
        if meth in ("M0_exact",):
            base[task] = rb["point"]
        ptau = "" if tau is None or emb == "lexical" else (str(tau) if str(tau) in [r for (_, _, _, r) in pub_emb] else repr(tau))
        if emb in ("none", "lexical"):
            pub = pub_lex.get((task, meth))
        else:
            pub = next((r for (t, mo, me, ta), r in pub_emb.items() if t == task and mo == emb and me == meth and ta and abs(float(ta) - tau) < 1e-9), None)
        ok = pub is not None and close(float(pub["point"]), rb["point"], 1e-9) and close(float(pub["ci_low"]), rb["ci_low"], 1e-9) and close(float(pub["ci_high"]), rb["ci_high"], 1e-9)
        mpp = matches_per_pair.get((task, emb, meth, tau))
        rows.append({"task": task, "embedding_model": emb, "method": meth, "tau": tau,
                     "is_reference_setting": (meth in ("M0_exact", "M1_token_normalized", "M2_char_trigram_dice_0_8")) or (tau == 0.85),
                     "n_slides_complete_case": n_sl, "n_pairs": n_sl * 6, "n_lectures": len(cl),
                     "mean_distance": rb["point"], "ci_low": rb["ci_low"], "ci_high": rb["ci_high"],
                     "ci_low_numpy": nb["ci_low"], "ci_high_numpy": nb["ci_high"],
                     "change_vs_exact": rb["point"] - base.get(task, rb["point"]),
                     "mean_matches_per_pair": statistics.fmean(mpp) if mpp else None,
                     "pipeline_point": pub["point"] if pub else None, "matches_pipeline": ok if pub else None,
                     "interpretation": "automatic lexical/embedding proximity; NOT verified medical-semantic equivalence"})
        for (a, b), ds in pairlevel[(task, emb, meth, tau)].items():
            pair_rows.append({"task": task, "embedding_model": emb, "method": meth, "tau": tau, "model_a": SHORT[a], "model_b": SHORT[b],
                              "n_slides": len(ds), "mean_distance": statistics.fmean(ds), "median_distance": statistics.median(ds)})
    write_csv(MD / "matcher_threshold_sensitivity.csv", rows)
    ref = [r for r in rows if r["is_reference_setting"] and r["method"] not in ("T_pred_emb", "T_emb_full")]
    comp = []
    label = {("none", "M0_exact"): "1 exact set", ("lexical", "M1_token_normalized"): "2 token normalisation",
             ("lexical", "M2_char_trigram_dice_0_8"): "3 char-trigram Dice 0.8 (greedy one-to-one)"}
    for r in rows:
        name = label.get((r["embedding_model"], r["method"]))
        if r["tau"] == 0.85 and r["method"] in ("E_concept", "T_pred_strict"):
            name = ("4 guarded MPNet 0.85" if r["embedding_model"] == EMB_ID["primary"] else "5 guarded BGE 0.85")
        if r["tau"] == 0.85 and r["method"] in ("T_emb_so", "T_emb_full", "T_pred_emb"):
            name = f"diagnostic {r['method']} ({'MPNet' if r['embedding_model'] == EMB_ID['primary'] else 'BGE'} 0.85)"
        if name:
            comp.append({"matcher": name, **r})
    comp.sort(key=lambda r: (r["task"], r["matcher"]))
    write_csv(MD / "matcher_comparison.csv", comp)
    write_csv(MD / "matcher_model_pair_breakdown.csv", pair_rows)
    write_csv(MD / "matcher_bootstrap_intervals.csv", [{k: r[k] for k in ("task", "embedding_model", "method", "tau", "n_slides_complete_case", "mean_distance", "ci_low", "ci_high", "ci_low_numpy", "ci_high_numpy", "matches_pipeline")} for r in rows])
    write_csv(OUT / "figure_data" / "fig_matching_threshold_curves.csv", [{"figure_id": "M-tau-curve", **r} for r in rows])
    write_csv(OUT / "figure_data" / "fig_matching_comparison.csv", [{"figure_id": "M-compare", **r} for r in comp])
    write_json(MD / "matcher_configuration_manifest.json", {
        "lexical_config": "configs/lexical_matching_sensitivity_v1.json", "lexical_config_declared_utc": LCFG["declared_utc"],
        "embedding_config": "configs/embedding_matching_sensitivity_v1.json", "embedding_config_declared_utc": ECFG["declared_utc"],
        "declared_before_outcomes": ECFG["declared_before_outcomes"],
        "models": ECFG["models"], "thresholds": TAUS, "reference_threshold": ECFG["reference_threshold_for_prose"],
        "matching_rule_lexical_M2": LCFG["methods"]["M2_char_trigram_dice_0_8"], "matching_rule_embedding": ECFG["matching"],
        "triple_methods": ECFG["triple_methods"], "canonical_predicate": ECFG["canonical_predicate"], "polarity": ECFG["polarity"],
        "negation_tokens": ECFG["negation_tokens"],
        "guarded_definition_used_for_'guarded'_rows": "concepts: E_concept (no guard applies to a single term); triples: T_pred_strict (direction preserved s->s, o->o; canonical predicate equal; polarity equal)",
        "cache_files": {w: "results/analysis/embedding_sensitivity_v1/cache/%s.npz" % w for w in ("primary", "secondary")},
        "implementation_here": "independent re-implementation (this package, scripts/s03_matching.py); scipy.optimize.linear_sum_assignment for the assignment step",
        "status": "embedding similarity is an automatic proximity candidate, not verified medical-semantic equivalence"})

    # ------------------------------------------------------------------ master
    prev = {("concepts", "1 exact set"): 0.701, ("triples", "1 exact set"): 0.957, ("concepts", "2 token normalisation"): 0.692,
            ("triples", "2 token normalisation"): 0.953, ("concepts", "3 char-trigram Dice 0.8 (greedy one-to-one)"): 0.673,
            ("triples", "3 char-trigram Dice 0.8 (greedy one-to-one)"): 0.949, ("concepts", "4 guarded MPNet 0.85"): 0.670,
            ("triples", "4 guarded MPNet 0.85"): 0.947, ("concepts", "5 guarded BGE 0.85"): 0.625, ("triples", "5 guarded BGE 0.85"): 0.935}
    for r in comp:
        st = "RAW-RECOMPUTED" if r["matches_pipeline"] else "CONTRADICTED"
        M.add(f"MATCH-{r['task']}-{r['matcher'].split()[0]}-{r['method']}-{r['embedding_model'].split('/')[-1]}", f"Mean pairwise distance, matcher: {r['matcher']}",
              r["mean_distance"], "mean distance 1 - m/(|A|+|B|-m)", st, n=r["n_slides_complete_case"], denom="complete-case slides",
              agg="slide-macro mean over 6 model pairs", rule=f"{r['method']} tau={r['tau']} model={r['embedding_model']}",
              lo=r["ci_low"], hi=r["ci_high"], unc="lecture-cluster bootstrap B=10000 seed 20261028", task=r["task"],
              source="results/analysis/embedding_sensitivity_v1/summary.csv" if r["embedding_model"] not in ("none", "lexical") else "results/analysis/matching_sensitivity_v1/summary.csv",
              previous=prev.get((r["task"], r["matcher"])), notes="proximity statistic, not semantic correctness")
    rng = {}
    for r in rows:
        if r["method"] in ("E_concept", "T_pred_strict"):
            rng.setdefault((r["task"], r["embedding_model"]), []).append(r["mean_distance"])
    for (t, e), v in rng.items():
        M.add(f"MATCH-range-{t}-{e.split('/')[-1]}", f"Range of mean distance across tau grid 0.60-0.95 ({'E_concept' if t == 'concepts' else 'T_pred_strict'})",
              f"{min(v):.4f}-{max(v):.4f}", "mean distance", "RAW-RECOMPUTED", n=len(v), denom="thresholds in the predeclared grid", task=t,
              rule=e, source="results/analysis/embedding_sensitivity_v1/summary.csv")
    M.save()
    print(json.dumps({"n_rows": len(rows), "mismatch": [(r["task"], r["embedding_model"], r["method"], r["tau"], r["mean_distance"], r["pipeline_point"]) for r in rows if not r["matches_pipeline"]],
                      "comparison": [(r["task"], r["matcher"], round(r["mean_distance"], 4), round(r["ci_low"], 4), round(r["ci_high"], 4), r["matches_pipeline"]) for r in comp]}, indent=1))


if __name__ == "__main__":
    main()
