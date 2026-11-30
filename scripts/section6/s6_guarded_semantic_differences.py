"""Section VI (b): guarded semantic differences between each Initial record and its R-low (B2_low) Revision, using the
predeclared matching rules of configs/embedding_matching_sensitivity_v1.json at the reference tau 0.85
(concepts: E_concept; triples: T_pred_strict = s->s, o->o cosine >= tau AND equal canonical predicate AND equal polarity).
Embeddings: all-mpnet-base-v2 @ e8c3b32e (primary) and bge-base-en-v1.5 @ a5beb1e3 (secondary), CPU fp32, fresh encodings.
Run in the embedding environment (requirements/embedding.txt) with HF_HUB_OFFLINE=1, after s6_alternative_generations.py:
  python scripts/section6/s6_guarded_semantic_differences.py
Reads the private item sets from $SLIDECHAIN_WORK/section6/ and adds the guarded columns to
$SLIDECHAIN_SECTION6_OUT/alternative_generation_semantic_differences.csv.
"""
from __future__ import annotations

import csv
import json
import os
import pickle
import statistics
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
import numpy as np
from sentence_transformers import SentenceTransformer

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "analysis" / "independent_recalculation"))
from common import WORK  # noqa: E402
from s03_matching import canonical_predicate, polarity, match_count, dist_from_m  # noqa: E402

OUT = Path(os.environ.get("SLIDECHAIN_SECTION6_OUT", REPO / "results" / "section6"))
HF = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")).expanduser() / "hub"
MODELS = {"mpnet": ("sentence-transformers/all-mpnet-base-v2", "e8c3b32edf5434bc2275fc9bab85f82640a19130"),
          "bge": ("BAAI/bge-base-en-v1.5", "a5beb1e3e68b9ab74eb54cfd186867f64f240e1a")}
TAU = 0.85


def main():
    data = pickle.load(open(WORK / "section6" / "alt_item_sets.pkl", "rb"))
    texts = set()
    for v in data.values():
        for side in ("v1", "rev"):
            texts |= set(v[side]["concepts"])
            for s, p, o in v[side]["triples"]:
                texts |= {s, o}
    texts = sorted(texts)
    res = {}
    for name, (mid, rev) in MODELS.items():
        m = SentenceTransformer(str(HF / ("models--" + mid.replace("/", "--")) / "snapshots" / rev), device="cpu")
        V = m.encode(texts, batch_size=256, normalize_embeddings=True, convert_to_numpy=True)
        idx = {t: i for i, t in enumerate(texts)}

        def S(xs, ys):
            M = V[[idx[x] for x in xs]] @ V[[idx[y] for y in ys]].T
            for i, x in enumerate(xs):
                for j, y in enumerate(ys):
                    if x == y:
                        M[i, j] = 1.0
            return M
        for subj, v in data.items():
            A, B = sorted(v["v1"]["concepts"]), sorted(v["rev"]["concepts"])
            mc = match_count(S(A, B) >= TAU - 1e-12, S(A, B))[0] if A and B else 0
            TA, TB = sorted(v["v1"]["triples"]), sorted(v["rev"]["triples"])
            if TA and TB:
                Ss, So = S([x[0] for x in TA], [y[0] for y in TB]), S([x[2] for x in TA], [y[2] for y in TB])
                cp = np.array([[canonical_predicate(x[1]) == canonical_predicate(y[1]) for y in TB] for x in TA])
                po = np.array([[polarity(x[1], x[2]) == polarity(y[1], y[2]) for y in TB] for x in TA])
                ex = np.array([[x == y for y in TB] for x in TA])
                adm = ((Ss >= TAU - 1e-12) & (So >= TAU - 1e-12) & cp & po) | ex
                mt = match_count(adm, np.where(ex, 1.0, (Ss + So) / 2))[0]
            else:
                mt = 0
            r = res.setdefault(subj, {})
            r[f"concepts_guarded_{name}_matches"] = mc
            r[f"concepts_guarded_{name}_distance"] = dist_from_m(frozenset(A), frozenset(B), mc)
            r[f"triples_guarded_{name}_matches"] = mt
            r[f"triples_guarded_{name}_distance"] = dist_from_m(frozenset(TA), frozenset(TB), mt)
    out = OUT / "alternative_generation_semantic_differences.csv"
    rows = list(csv.DictReader(open(out)))
    for row in rows:
        key = next(k for k in data if k[0] == int(row["lecture"]) and k[1] == int(row["slide"]) and _short(k[2]) == row["model_short"])
        row.update({k: repr(v) if isinstance(v, float) else v for k, v in res[key].items()})
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    summ = {}
    for t in ("concepts", "triples"):
        be = [r for r in rows if r[f"{t}_both_eligible"] == "True"]
        for name in MODELS:
            d = [float(r[f"{t}_guarded_{name}_distance"]) for r in be]
            summ[f"{t}_{name}_mean_guarded_distance_both_eligible"] = statistics.fmean(d)
            summ[f"{t}_{name}_n_guarded_distance_zero"] = sum(1 for x in d if x == 0)
        summ[f"{t}_exact_mean_distance_both_eligible"] = statistics.fmean(float(r[f"{t}_jaccard_distance"]) for r in be)
        summ[f"{t}_n_both_eligible"] = len(be)
    (OUT / "alternative_generation_guarded_summary.json").write_text(json.dumps(summ, indent=1))
    print(json.dumps(summ, indent=1))


SHORTS = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B",
          "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B", "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}


def _short(m):
    return SHORTS[m]


if __name__ == "__main__":
    main()
