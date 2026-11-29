"""Part 5 (cont.): (1) re-encode a deterministic sample of cached texts with the pinned local model snapshots on CPU and
compare with the preserved embedding cache; (2) recompute the synthetic guard probes (negation, antonym predicate,
direction swap, paraphrase, unrelated, contrast) from the predeclared config and compare with probes.csv.
Run in the 'benchmed' environment (sentence-transformers 3.0.1) with HF_HUB_OFFLINE=1. CPU only.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
import numpy as np
from sentence_transformers import SentenceTransformer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, Master, norm, norm_pred, read_csv, write_csv, write_json

ECFG = json.loads((ROOT / "configs/embedding_matching_sensitivity_v1.json").read_text())
PROV = json.loads((ROOT / "results/analysis/embedding_sensitivity_v1/provenance.json").read_text())
NEG = frozenset(ECFG["negation_tokens"])


def canonical_predicate(p):
    out = []
    for t in [t for t in re.split(r"[_ ]+", p.lower()) if t]:
        t = {"is": "be", "are": "be", "was": "be", "were": "be", "has": "have", "had": "have"}.get(t, t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return " ".join(out)


def polarity(p, o):
    return "neg" if any(t in NEG for t in re.split(r"[^a-z']+", (p + " " + o).lower()) if t) else "pos"


def main():
    M = Master("matching_probes", "scripts/s03b_embedding_probes.py")
    probes_pub = read_csv(ROOT / "results/analysis/embedding_sensitivity_v1/probes.csv")
    rows, spot = [], []
    for which in ("primary", "secondary"):
        info = PROV["models"][which]
        snap = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub" / ("models--" + info["id"].replace("/", "--")) / "snapshots" / info["revision"]
        model = SentenceTransformer(str(snap), device="cpu")
        cache = np.load(ROOT / f"results/analysis/embedding_sensitivity_v1/cache/{which}.npz")
        texts = cache["texts"]
        order = sorted(range(len(texts)), key=lambda i: hashlib.sha256(texts[i].encode()).hexdigest())[:400]
        fresh = model.encode([str(texts[i]) for i in order], batch_size=128, normalize_embeddings=True, convert_to_numpy=True)
        cos = (fresh * cache["vecs"][order]).sum(1)
        spot.append({"model": info["id"], "revision": info["revision"], "n_texts_in_cache": len(texts), "n_reencoded": len(order),
                     "min_cosine_fresh_vs_cache": float(cos.min()), "mean_cosine_fresh_vs_cache": float(cos.mean()),
                     "max_abs_component_diff": float(np.abs(fresh - cache["vecs"][order]).max()),
                     "sample_rule": "first 400 cached texts by sha256(text)"})

        def enc(xs):
            return model.encode(list(xs), batch_size=64, normalize_embeddings=True, convert_to_numpy=True)

        def c(a, b):
            return 1.0 if a == b else float(enc([a])[0] @ enc([b])[0])
        P = ECFG["probe_sets_synthetic"]
        for kind in ("concept_paraphrase", "concept_unrelated", "concept_contrast"):
            for a, b in P[kind]:
                rows.append({"model": info["id"], "probe": kind, "a": a, "b": b, "cos_concept": c(a, b)})
        for kind in ("triple_negation", "triple_antonym_predicate", "triple_direction_swap"):
            for ta0, tb0 in P[kind]:
                # same M0 key normalisation as corpus items: norm(s), norm_predicate(p), norm(o); predicate text '_' -> ' '
                ta = (norm(ta0[0]), norm_pred(ta0[1]), norm(ta0[2]))
                tb = (norm(tb0[0]), norm_pred(tb0[1]), norm(tb0[2]))
                pa, pb = ta[1].replace("_", " "), tb[1].replace("_", " ")
                cs, co, cp = c(ta[0], tb[0]), c(ta[2], tb[2]), c(pa, pb)
                cf = c(f"{ta[0]} {pa} {ta[2]}", f"{tb[0]} {pb} {tb[2]}")
                scp = canonical_predicate(ta[1]) == canonical_predicate(tb[1])
                spo = polarity(ta[1], ta[2]) == polarity(tb[1], tb[2])
                taus = ECFG["thresholds"]
                rows.append({"model": info["id"], "probe": kind, "a": " | ".join(ta), "b": " | ".join(tb), "cos_s": cs, "cos_o": co, "cos_p": cp,
                             "cos_full": cf, "same_canonical_predicate": scp, "same_polarity": spo,
                             "T_emb_so_admits_at_tau_le": max([t for t in taus if min(cs, co) >= t], default=None),
                             "T_emb_full_admits_at_tau_le": max([t for t in taus if cf >= t], default=None),
                             "T_pred_strict_admits_at_tau_le": max([t for t in taus if min(cs, co) >= t and scp and spo], default=None),
                             "T_pred_emb_admits_at_tau_le": max([t for t in taus if min(cs, co, cp) >= t and spo], default=None)})
    # compare with preserved probes
    K = lambda x: x.replace(" ", "").replace("_", "")
    pub = {(r["model"], r["probe"], K(r["a"]), K(r["b"])): r for r in probes_pub}
    n_cmp = n_ok = 0
    for r in rows:
        p = pub.get((r["model"], r["probe"], K(r["a"]), K(r["b"])))
        if p is None:
            r["matches_preserved"] = None
            continue
        n_cmp += 1
        keys = ["cos_concept"] if "cos_concept" in r else ["cos_s", "cos_o", "cos_full"]
        ok = all(p.get(k) not in (None, "") and abs(float(p[k]) - r[k]) < 1e-4 for k in keys)
        for k in ("T_emb_so_admits_at_tau_le", "T_emb_full_admits_at_tau_le", "T_pred_strict_admits_at_tau_le"):
            if k in r:
                pv = p.get(k)
                ok &= ((pv in ("", None)) and r[k] is None) or (pv not in ("", None) and r[k] is not None and abs(float(pv) - r[k]) < 1e-9)
        r["matches_preserved"] = ok
        n_ok += ok
    write_csv(OUT / "matching" / "matcher_guard_probe_results.csv", rows)
    write_csv(OUT / "matching" / "embedding_cache_spot_check.csv", spot)
    import shutil
    shutil.copy(ROOT / "results/analysis/embedding_sensitivity_v1/stsb_calibration.csv", OUT / "matching" / "stsb_calibration_preserved_copy.csv")
    guarded_rejects = sum(1 for r in rows if r["probe"].startswith("triple") and (r["T_pred_strict_admits_at_tau_le"] or 0) < 0.85)
    guarded_rejects_all = sum(1 for r in rows if r["probe"].startswith("triple") and r["T_pred_strict_admits_at_tau_le"] is None)
    triple_probes = sum(1 for r in rows if r["probe"].startswith("triple"))
    full_admit85 = sum(1 for r in rows if r["probe"].startswith("triple") and (r["T_emb_full_admits_at_tau_le"] or 0) >= 0.85)
    M.add("MATCH-probe-guard", "Synthetic negation/antonym/direction-swap probes rejected by T_pred_strict at the reference tau 0.85", guarded_rejects,
          "probe pairs", "RAW-RECOMPUTED", n=triple_probes, denom="synthetic triple probes x 2 embedding models",
          source="configs/embedding_matching_sensitivity_v1.json", notes=f"probes are synthetic, not lecture text; rejected at EVERY tau in the grid: {guarded_rejects_all}")
    M.add("MATCH-probe-unguarded", "Synthetic triple probes admitted by the unguarded whole-triple embedding at tau 0.85", full_admit85,
          "probe pairs", "RAW-RECOMPUTED", n=triple_probes, denom="synthetic triple probes x 2 embedding models",
          source="configs/embedding_matching_sensitivity_v1.json")
    M.add("MATCH-cache-spot", "Minimum cosine between fresh CPU encodings and cached vectors (400 texts per model)",
          min(s["min_cosine_fresh_vs_cache"] for s in spot), "cosine", "RAW-RECOMPUTED", n=800,
          source="results/analysis/embedding_sensitivity_v1/cache/primary.npz;results/analysis/embedding_sensitivity_v1/cache/secondary.npz")
    M.add("MATCH-probes-reproduced", "Probe rows reproduced (cosines within 1e-4 and identical admission thresholds)", n_ok, "probe rows",
          "RAW-RECOMPUTED", n=n_cmp, source="results/analysis/embedding_sensitivity_v1/probes.csv")
    M.add("MATCH-stsb", "STS-B calibration (descriptive, sentence-level)", "copied", "", "AGGREGATE-VERIFIED",
          source="results/analysis/embedding_sensitivity_v1/stsb_calibration.csv",
          notes="not recomputed: dataset not re-downloaded (offline); preserved table copied; never used to choose tau")
    M.save()
    print(json.dumps({"spot": spot, "probes_compared": n_cmp, "probes_ok": n_ok, "guard_rejects": guarded_rejects, "guard_rejects_all_tau": guarded_rejects_all, "of": triple_probes, "full_admit_085": full_admit85}, indent=1))


if __name__ == "__main__":
    main()
