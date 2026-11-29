"""Embedding-based matching sensitivity, predeclared in configs/embedding_matching_sensitivity_v1.json (commit 487460a). CPU only.

Reuses scripts/analyze_corpus.py (loader, eligibility, item filter, keys, lecture-cluster bootstrap) on the primary records, so the
exact baseline reproduces the published estimands before anything else is reported. An embedding match is an automatic proximity
candidate, never human-verified semantic equivalence and never factual correctness.
Writes results/analysis/embedding_sensitivity_v1/{summary.csv, probes.csv, stsb_calibration.csv, examples.csv, provenance.json,
figures/*}. Embedding caches go to results/analysis/embedding_sensitivity_v1/cache/ (gitignored).
Usage (needs sentence-transformers and scipy):
  /scratch/manikm/miniconda3/envs/benchmed/bin/python -I scripts/embedding_matching_sensitivity.py [--figures-only]
"""
import collections
import csv
import glob
import hashlib
import importlib.metadata as md
import itertools
import json
import os
import platform
import re
import sys
import time

import numpy as np
from scipy.optimize import linear_sum_assignment

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import analyze_corpus as AC  # noqa: E402

M = AC.M
ROOT = AC.ROOT
CFG_PATH = os.path.join(ROOT, "configs/embedding_matching_sensitivity_v1.json")
OUT = os.path.join(ROOT, "results/analysis/embedding_sensitivity_v1")
CACHE = os.path.join(OUT, "cache")
HF_HOME = "/scratch/manikm/huggingface_cache"
cfg = json.load(open(CFG_PATH))
TAUS = cfg["thresholds"]
NEG = frozenset(cfg["negation_tokens"])
TRIPLE_EMB = ["T_emb_so", "T_emb_full", "T_pred_strict", "T_pred_emb"]

# ---------------------------------------------------------------- predeclared text rules (pure; tested)

_COPULA = {"is": "be", "are": "be", "be": "be", "was": "be", "were": "be", "has": "have", "have": "have", "had": "have"}


def pred_text(p):
    return p.replace("_", " ")


def canonical_predicate(p):
    out = []
    for t in re.split(r"[_\s]+", p.lower()):
        if not t:
            continue
        t = _COPULA.get(t, t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return " ".join(out)


def polarity(p, o):
    toks = re.split(r"[^a-z']+", f"{pred_text(p)} {o}".lower())
    return "neg" if any(t in NEG for t in toks if t) else "pos"


def full_text(t):
    return f"{t[0]} {pred_text(t[1])} {t[2]}"


def match_count(adm, sim):
    """One-to-one matching on the admissible graph: maximum cardinality, ties by maximum total similarity."""
    if adm.size == 0 or not adm.any():
        return 0
    w = np.where(adm, 1000.0 + sim, 0.0)
    r, c = linear_sum_assignment(w, maximize=True)
    return int(adm[r, c].sum())


def distance(na, nb, m):
    return 0.0 if na == 0 and nb == 0 else 1.0 - m / (na + nb - m)

# ---------------------------------------------------------------- embeddings


def snapshot(mid, rev):
    return os.path.join(HF_HOME, "hub", "models--" + mid.replace("/", "--"), "snapshots", rev)


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class Embedder:
    def __init__(self, role):
        from sentence_transformers import SentenceTransformer
        spec = cfg["models"][role]
        self.role, self.id, self.rev = role, spec["id"], spec["revision"]
        self.path = snapshot(self.id, self.rev)
        self.model = SentenceTransformer(self.path, device="cpu")
        self.vec = {}

    def files(self):
        out = {}
        for dp, _, fs in os.walk(self.path):
            for f in sorted(fs):
                p = os.path.join(dp, f)
                out[os.path.relpath(p, self.path)] = sha_file(os.path.realpath(p))
        return out

    def add(self, texts):
        new = sorted({t for t in texts if t not in self.vec})
        if new:
            e = self.model.encode(new, batch_size=256, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
            self.vec.update(zip(new, e.astype(np.float32)))

    def sim(self, xs, ys):
        if not xs or not ys:
            return np.zeros((len(xs), len(ys)), dtype=np.float64)
        s = np.stack([self.vec[x] for x in xs]) @ np.stack([self.vec[y] for y in ys]).T
        s = s.astype(np.float64)
        for i, x in enumerate(xs):
            for j, y in enumerate(ys):
                if x == y:
                    s[i, j] = 1.0
        return s

# ---------------------------------------------------------------- corpus


def corpus():
    runs = [os.path.join(ROOT, "results/runs/qual_L18_v1_1")] + sorted(glob.glob(os.path.join(ROOT, "results/runs/prod_v2/L*")))
    recs = AC.load(runs)
    idx = {(r["model"], r["lecture"], r["slide"], r["task"]): r for r in recs}
    slides = sorted({(r["lecture"], r["slide"]) for r in recs})
    per = {}
    for task in ("concepts", "triples"):
        flt = AC.item_filter(task, "primary")
        idents = ["term"] if task == "concepts" else ["spo", "so"]
        for ident in idents:
            kf = AC.key_fn(task, ident)
            d = {}
            for sl in slides:
                o = {}
                for m in AC.MODELS:
                    r = idx.get((m, *sl, task))
                    o[m] = M.item_set([it for it in r["items"] if isinstance(it, dict) and flt(it)], kf)[0] if r and r["eligible"] else None
                if all(o[m] is not None for m in AC.MODELS):       # complete case: all four eligible
                    d[sl] = o
            per[(task, ident)] = d
    return recs, per


def boot_rows(by_lec):
    b = AC.boot({l: (sum(v), len(v)) for l, v in by_lec.items()}, AC.ratio_stat, 10000)
    return {"point": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high"), "n_clusters": b.get("n_clusters"),
            "n_slides": sum(len(v) for v in by_lec.values())}


def exact_rows(per):
    rows = []
    for (task, ident), method in ((("concepts", "term"), "M0_exact"), (("triples", "spo"), "T_exact_spo"), (("triples", "so"), "T_exact_so")):
        by_lec, n_pairs = collections.defaultdict(list), 0
        for (l, s), o in per[(task, ident)].items():
            ds = [M.jaccard_distance(o[x], o[y]) for x, y in itertools.combinations(AC.MODELS, 2)]
            n_pairs += len(ds)
            by_lec[l].append(sum(ds) / len(ds))
        rows.append({"task": task, "model": "none", "method": method, "tau": "", "n_pairs": n_pairs, **boot_rows(by_lec)})
    return rows


def pair_sims(E, a, b, task):
    a, b = sorted(a), sorted(b)
    if task == "concepts":
        return a, b, {"c": E.sim(a, b)}
    return a, b, {"s": E.sim([t[0] for t in a], [t[0] for t in b]), "o": E.sim([t[2] for t in a], [t[2] for t in b]),
                  "p": E.sim([pred_text(t[1]) for t in a], [pred_text(t[1]) for t in b]),
                  "f": E.sim([full_text(t) for t in a], [full_text(t) for t in b]),
                  "cp": np.array([[canonical_predicate(x[1]) == canonical_predicate(y[1]) for y in b] for x in a], dtype=bool).reshape(len(a), len(b)),
                  "pol": np.array([[polarity(x[1], x[2]) == polarity(y[1], y[2]) for y in b] for x in a], dtype=bool).reshape(len(a), len(b))}


def admissible(method, S, tau):
    if method == "E_concept":
        return S["c"] >= tau
    so = (S["s"] >= tau) & (S["o"] >= tau)
    if method == "T_emb_so":
        return so
    if method == "T_emb_full":
        return S["f"] >= tau
    if method == "T_pred_strict":
        return so & S["cp"] & S["pol"]
    if method == "T_pred_emb":
        return so & (S["p"] >= tau) & S["pol"]
    raise ValueError(method)


def embedding_rows(E, per, examples):
    rows = []
    for task, ident, methods in (("concepts", "term", ["E_concept"]), ("triples", "spo", TRIPLE_EMB)):
        d = per[(task, ident)]
        texts = set()
        for o in d.values():
            for st in o.values():
                for k in st:
                    texts.update([k] if task == "concepts" else [k[0], k[2], pred_text(k[1]), full_text(k)])
        E.add(texts)
        acc = {(mth, tau): (collections.defaultdict(list), [0, 0, 0]) for mth in methods for tau in TAUS}
        for (l, s), o in sorted(d.items()):
            ds = {key: [] for key in acc}
            for x, y in itertools.combinations(AC.MODELS, 2):
                a, b, S = pair_sims(E, o[x], o[y], task)
                for mth in methods:
                    for tau in TAUS:
                        adm = admissible(mth, S, tau)
                        m = match_count(adm, S["c"] if task == "concepts" else (S["f"] if mth == "T_emb_full" else (S["s"] + S["o"]) / 2))
                        ds[(mth, tau)].append(distance(len(a), len(b), m))
                        tot = acc[(mth, tau)][1]
                        tot[0] += 1
                        tot[1] += m
                        tot[2] += len(set(a) & set(b))
                        if E.role == "primary" and tau == cfg["reference_threshold_for_prose"]["value"] and adm.any():
                            w = np.where(adm, 1000.0 + (S["c"] if task == "concepts" else S["f"]), 0.0)
                            for i, j in zip(*linear_sum_assignment(w, maximize=True)):
                                if adm[i, j] and a[i] != b[j]:
                                    examples[(task, mth)].add((a[i], b[j]))
            for key, v in ds.items():
                acc[key][0][l].append(sum(v) / len(v))
        for (mth, tau), (by_lec, tot) in acc.items():
            rows.append({"task": task, "model": E.id, "method": mth, "tau": tau, "n_pairs": tot[0], **boot_rows(by_lec),
                         "mean_matches_per_pair": tot[1] / tot[0], "mean_exact_matches_per_pair": tot[2] / tot[0]})
            print(task, E.role, mth, tau, round(rows[-1]["point"], 4), flush=True)
    return rows


def probes(E):
    P = cfg["probe_sets_synthetic"]
    out = []
    for kind in ("concept_paraphrase", "concept_unrelated", "concept_contrast"):
        for a, b in P[kind]:
            E.add([a, b])
            out.append({"model": E.id, "probe": kind, "a": a, "b": b, "cos_concept": float(E.sim([a], [b])[0, 0])})
    for kind in ("triple_negation", "triple_antonym_predicate", "triple_direction_swap"):
        for ta, tb in P[kind]:
            ta, tb = tuple(ta), tuple(tb)
            ka = (ta[0], M.norm_predicate(ta[1]), ta[2])
            kb = (tb[0], M.norm_predicate(tb[1]), tb[2])
            E.add([ka[0], ka[2], kb[0], kb[2], pred_text(ka[1]), pred_text(kb[1]), full_text(ka), full_text(kb)])
            _, _, S = pair_sims(E, {ka}, {kb}, "triples")
            row = {"model": E.id, "probe": kind, "a": " | ".join(ka), "b": " | ".join(kb), "cos_s": float(S["s"][0, 0]), "cos_o": float(S["o"][0, 0]),
                   "cos_p": float(S["p"][0, 0]), "cos_full": float(S["f"][0, 0]), "same_canonical_predicate": bool(S["cp"][0, 0]),
                   "same_polarity": bool(S["pol"][0, 0])}
            for mth in TRIPLE_EMB:
                taus = [t for t in TAUS if admissible(mth, S, t)[0, 0]]
                row[f"{mth}_admits_at_tau_le"] = max(taus) if taus else ""
            out.append(row)
    return out


def stsb(E):
    from datasets import load_dataset
    d = load_dataset("sentence-transformers/stsb", split="test", token=False, cache_dir=os.path.join(HF_HOME, "datasets"))
    a, b, g = list(d["sentence1"]), list(d["sentence2"]), np.array(d["score"], dtype=float)
    ea = E.model.encode(a, batch_size=256, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
    eb = E.model.encode(b, batch_size=256, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
    cos = (ea * eb).sum(1)
    from scipy.stats import spearmanr
    rho = float(spearmanr(cos, g).statistic)
    pos = g >= 0.8
    rows = []
    for tau in TAUS:
        pred = cos >= tau
        tp = int((pred & pos).sum())
        rows.append({"model": E.id, "tau": tau, "n_pairs": len(g), "n_gold_equivalent": int(pos.sum()), "n_admitted": int(pred.sum()),
                     "precision": tp / pred.sum() if pred.sum() else None, "recall": tp / pos.sum(), "spearman_cos_vs_gold": rho,
                     "dataset_fingerprint": d._fingerprint})
    return rows


def write_csv(name, rows):
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(os.path.join(OUT, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def figures(rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    col = {"E_concept": "#2a78d6", "T_emb_so": "#eb6834", "T_emb_full": "#1baf7a", "T_pred_strict": "#2a78d6", "T_pred_emb": "#6250d6"}
    lab = {"E_concept": "embedding, one-to-one", "T_emb_so": "s+o embedding (structural)", "T_emb_full": "full-triple embedding (no guard)",
           "T_pred_strict": "s+o embedding, same predicate, same polarity", "T_pred_emb": "s+o+predicate embedding, same polarity"}
    base = {(r["task"], r["method"]): r for r in rows if r["model"] in ("none", "lexical")}
    os.makedirs(os.path.join(OUT, "figures"), exist_ok=True)
    for role in ("primary", "secondary"):
        mid = cfg["models"][role]["id"]
        fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=False)
        for ax, task, methods in ((axes[0], "concepts", ["E_concept"]), (axes[1], "triples", TRIPLE_EMB)):
            for mth in methods:
                rr = sorted([r for r in rows if r["model"] == mid and r["task"] == task and r["method"] == mth], key=lambda r: r["tau"])
                x = [r["tau"] for r in rr]
                ax.fill_between(x, [r["ci_low"] for r in rr], [r["ci_high"] for r in rr], color=col[mth], alpha=0.15, linewidth=0)
                ax.plot(x, [r["point"] for r in rr], color=col[mth], linewidth=2, marker="s" if mth == "T_pred_emb" else "o", markersize=4,
                        linestyle="--" if mth == "T_pred_emb" else "-", label=lab[mth])
            refs = [("M0_exact", "exact", "-")] if task == "concepts" else [("T_exact_spo", "exact s,p,o", "-"), ("T_exact_so", "exact s,o (structural)", ":")]
            refs += [("M1_token_normalized", "token-normalised", "--"), ("M2_char_trigram_dice_0_8", "char-trigram Dice 0.8", "-.")]
            for key, name, ls in refs:
                r = base.get((task, key))
                if r:
                    ax.axhline(r["point"], color="#55554f", linestyle=ls, linewidth=1, label=name)
            ax.set_title(f"{task}: slide-macro mean pairwise distance", fontsize=10)
            ax.set_xlabel("cosine threshold τ (predeclared grid)")
            ax.set_ylabel("distance (complete case, 95% lecture-cluster CI)")
            ax.grid(axis="y", color="#e5e4df", linewidth=0.8)
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(False)
            ax.legend(fontsize=7, frameon=False, loc="lower right")
        fig.suptitle(f"Matching-rule sensitivity — {mid} (automatic proximity, not verified equivalence)", fontsize=10)
        fig.tight_layout()
        for ext in ("png", "pdf", "svg"):
            fig.savefig(os.path.join(OUT, "figures", f"distance_vs_tau_{role}.{ext}"), dpi=200)
        plt.close(fig)


def figures_from_csv():
    num = ("tau", "point", "ci_low", "ci_high")
    rows = [{k: (float(v) if k in num and v != "" else v) for k, v in r.items()} for r in csv.DictReader(open(os.path.join(OUT, "summary.csv")))]
    figures(rows)


def main():
    if "--figures-only" in sys.argv:        # redraw from summary.csv; no recomputation
        return figures_from_csv()
    t0 = time.time()
    os.makedirs(CACHE, exist_ok=True)
    recs, per = corpus()
    rows = exact_rows(per)
    pub = {}
    for r in csv.DictReader(open(os.path.join(ROOT, "results/analysis/publication_v1/agreement_summary.csv"))):
        if r["itemset"] == "primary" and r["statistic"] == "slide_macro_dispersion_npairs6":
            pub[(r["task"], r["identity"])] = float(r["point"])
    ex = {"M0_exact": ("concepts", "term"), "T_exact_spo": ("triples", "spo"), "T_exact_so": ("triples", "so")}
    reproduced = {m: abs(r["point"] - pub[ex[m]]) < 1e-6 for m in ex for r in rows if r["method"] == m}
    print("exact baselines reproduce published:", reproduced, flush=True)
    if not all(reproduced.values()):
        sys.exit("exact baselines do not reproduce the published estimands: stop")
    for r in csv.DictReader(open(os.path.join(ROOT, "results/analysis/matching_sensitivity_v1/summary.csv"))):
        if r["method"] != "M0_exact":
            rows.append({"task": r["task"], "model": "lexical", "method": r["method"], "tau": "", "n_pairs": int(r["n_pairs"]),
                         "point": float(r["point"]), "ci_low": float(r["ci_low"]), "ci_high": float(r["ci_high"]),
                         "n_clusters": int(r["n_clusters"]), "n_slides": int(r["n_slides"])})
    prov_models, probe_rows, sts_rows, examples = {}, [], [], collections.defaultdict(set)
    for role in ("primary", "secondary"):
        E = Embedder(role)
        prov_models[role] = {"id": E.id, "revision": E.rev, "snapshot": E.path, "files_sha256": E.files(),
                             "max_seq_length": E.model.max_seq_length, "modules": [type(m).__name__ for m in E.model],
                             "pooling": json.load(open(os.path.join(E.path, "1_Pooling/config.json")))}
        rows += embedding_rows(E, per, examples)
        probe_rows += probes(E)
        sts_rows += stsb(E)
        np.savez_compressed(os.path.join(CACHE, f"{role}.npz"), texts=np.array(sorted(E.vec)), vecs=np.stack([E.vec[t] for t in sorted(E.vec)]))
        prov_models[role]["n_unique_texts_embedded"] = len(E.vec)
    m0 = {"concepts": next(r["point"] for r in rows if r["method"] == "M0_exact"), "triples": next(r["point"] for r in rows if r["method"] == "T_exact_spo")}
    for r in rows:
        r["change_vs_exact"] = r["point"] - m0[r["task"]]
    os.makedirs(OUT, exist_ok=True)
    write_csv("summary.csv", rows)
    write_csv("probes.csv", probe_rows)
    write_csv("stsb_calibration.csv", sts_rows)
    ex_rows = []
    for (task, mth), pairs in sorted(examples.items()):
        lim = 15 if task == "concepts" else 10
        short = [p for p in pairs if all(len((x if isinstance(x, str) else full_text(x)).split()) <= 6 for x in p)]
        short.sort(key=lambda p: hashlib.sha256(repr(p).encode()).hexdigest())
        for a, b in short[:lim]:
            ex_rows.append({"task": task, "method": mth, "tau": cfg["reference_threshold_for_prose"]["value"],
                            "item_a": a if isinstance(a, str) else " | ".join(a), "item_b": b if isinstance(b, str) else " | ".join(b),
                            "status": "automatic proximity candidate; not human-verified"})
    write_csv("examples.csv", ex_rows)
    figures(rows)
    pk = ["sentence-transformers", "transformers", "torch", "tokenizers", "safetensors", "numpy", "scipy", "datasets", "huggingface-hub", "matplotlib"]
    sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()  # noqa: E731
    import torch
    json.dump({"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "config": os.path.relpath(CFG_PATH, ROOT),
               "config_sha256": sha(CFG_PATH), "script_sha256": sha(os.path.abspath(__file__)),
               "analyze_corpus_sha256": sha(os.path.join(HERE, "analyze_corpus.py")), "metrics_sha256": sha(os.path.join(ROOT, "src/slidechain_rev/metrics.py")),
               "n_records": len(recs), "exact_baselines_reproduce_published": reproduced, "published": {f"{k[0]}/{k[1]}": v for k, v in pub.items() if k[1] in ("term", "spo", "so")},
               "models": prov_models, "python": platform.python_version(), "packages": {p: md.version(p) for p in pk},
               "torch_threads": torch.get_num_threads(), "device": "cpu", "status": cfg["status"], "validation": cfg["validation"],
               "outputs_sha256": {f: sha(os.path.join(OUT, f)) for f in ("summary.csv", "probes.csv", "stsb_calibration.csv", "examples.csv")},
               "seconds": round(time.time() - t0, 1)}, open(os.path.join(OUT, "provenance.json"), "w"), indent=1)
    print("done", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
