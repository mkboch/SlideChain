"""Shared helpers for the SlideChain final evidence recalculation.

Written for this package; it deliberately does NOT import the repository's analysis code (src/slidechain_rev, scripts/),
so that every number recomputed here is an independent re-implementation from the metric specification
(docs/04_metrics_spec.md v1.0) and the raw records. Only the Python standard library and numpy are used.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import re
import subprocess
import unicodedata
from pathlib import Path

ROOT = Path(os.environ.get("SLIDECHAIN_ROOT", Path(__file__).resolve().parents[2]))  # repository root
OUT = Path(os.environ.get("SLIDECHAIN_OUT", ROOT / "results" / "final_evidence"))
WORK = Path(os.environ.get("SLIDECHAIN_WORK", ROOT / "work" / "recalc"))  # gitignored: may hold model text
PARTS = OUT / "_master_parts"

MODELS = [
    "OpenGVLab/InternVL3-14B",
    "Qwen/Qwen2-VL-7B-Instruct",
    "Qwen/Qwen3-VL-4B-Instruct",
    "llava-hf/llava-onevision-qwen2-7b-ov-hf",
]
SHORT = {
    "OpenGVLab/InternVL3-14B": "InternVL3-14B",
    "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B",
    "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B",
    "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B",
}
PAIRS = [(MODELS[i], MODELS[j]) for i in range(4) for j in range(i + 1, 4)]
TASKS = ("concepts", "triples")
BOOT_B = 10000
BOOT_SEED = 20261028


def git_head() -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return "unknown"


GIT = git_head()


def sha256_file(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rel(p) -> str:
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def write_csv(path, rows, fields=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(rows)
    if fields is None:
        fields = []
        for r in rows:
            for k in r:
                if k not in fields:
                    fields.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="raise", lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: fmt(r.get(k)) for k in fields})
    return path


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return repr(round(v, 10)) if v == v else "nan"
    if isinstance(v, (list, dict)):
        return json.dumps(v, sort_keys=True)
    return v


def read_csv(path, delim=","):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter=delim))


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=False, default=str) + "\n")
    return path


def not_available(path, reason, needed=None):
    """Explicit NOT_AVAILABLE marker instead of placeholder numbers."""
    return write_csv(path, [{"status": "NOT_AVAILABLE", "reason": reason, "what_would_be_needed": needed or ""}])


# ----------------------------------------------------------------------------- normalisation (spec §3, norm-v1)
_MAP = {"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}
_EDGE = " \t\n.,;:!?\"'`()[]{}"


def norm(s) -> str:
    if not isinstance(s, str):
        return ""
    t = unicodedata.normalize("NFKC", s)
    t = "".join(_MAP.get(c, c) for c in t).casefold()
    t = " ".join(t.split())
    return t.strip(_EDGE)


def norm_pred(p) -> str:
    return "_".join(norm(p).split(" ")) if isinstance(p, str) and norm(p) else ""


# ----------------------------------------------------------------------------- set distance (spec §6)
def jaccard_distance(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 0.0
    return 1.0 - len(a & b) / len(a | b)


# ----------------------------------------------------------------------------- lecture-cluster bootstrap
def boot_replica(clusters: dict, n_boot=BOOT_B, seed=BOOT_SEED, alpha=0.05):
    """Re-implementation of the frozen protocol (spec §8): python random.Random(seed); per replicate draw len(keys)
    cluster keys with rng.choice over the SORTED keys; statistic = ratio of pooled sums; percentile CI taken at
    index int(q*(n-1)) of the sorted replicate list. clusters: key -> (numerator_sum, denominator_sum)."""
    keys = sorted(clusters)
    rng = random.Random(seed)
    num = sum(clusters[k][0] for k in keys)
    den = sum(clusters[k][1] for k in keys)
    point = num / den if den else None
    reps, undefined = [], 0
    for _ in range(n_boot):
        n = d = 0.0
        for _k in keys:
            k = rng.choice(keys)
            n += clusters[k][0]
            d += clusters[k][1]
        if d:
            reps.append(n / d)
        else:
            undefined += 1
    reps.sort()
    lo = reps[int((alpha / 2) * (len(reps) - 1))] if reps else None
    hi = reps[int((1 - alpha / 2) * (len(reps) - 1))] if reps else None
    return {"point": point, "ci_low": lo, "ci_high": hi, "n_boot": n_boot, "n_undefined": undefined,
            "n_clusters": len(keys), "method": "lecture-cluster percentile bootstrap (protocol replica: random.Random, seed %d)" % seed}


def boot_numpy(clusters: dict, n_boot=BOOT_B, seed=BOOT_SEED, alpha=0.05):
    """Independent second implementation: numpy PCG64 generator, vectorised cluster resampling, numpy 'linear'
    percentile. Gives a statistically equivalent but not bit-identical interval (different random stream)."""
    import numpy as np
    keys = sorted(clusters)
    num = np.array([clusters[k][0] for k in keys], dtype=float)
    den = np.array([clusters[k][1] for k in keys], dtype=float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(keys), size=(n_boot, len(keys)))
    N, D = num[idx].sum(1), den[idx].sum(1)
    ok = D > 0
    r = N[ok] / D[ok]
    return {"point": float(num.sum() / den.sum()) if den.sum() else None,
            "ci_low": float(np.quantile(r, alpha / 2)) if r.size else None,
            "ci_high": float(np.quantile(r, 1 - alpha / 2)) if r.size else None,
            "n_boot": n_boot, "n_undefined": int((~ok).sum()), "n_clusters": len(keys),
            "method": "lecture-cluster percentile bootstrap (independent: numpy PCG64, seed %d)" % seed}


def clusters_from(values_by_lecture: dict) -> dict:
    """lecture -> list of values  ==>  lecture -> (sum, count) for mean statistics."""
    return {k: (float(sum(v)), float(len(v))) for k, v in values_by_lecture.items() if len(v)}


# ----------------------------------------------------------------------------- master-results registry
MASTER_FIELDS = ["metric_id", "research_area", "metric_name", "value", "unit", "sample_size", "denominator_definition",
                 "aggregation_method", "matching_rule", "confidence_interval_lower", "confidence_interval_upper",
                 "uncertainty_method", "model", "task", "condition", "backend", "experiment_version", "source_file",
                 "source_sha256", "analysis_script", "git_commit", "verification_status", "previous_value", "notes"]
STATUSES = {"RAW-RECOMPUTED", "PIPELINE-REPRODUCED", "AGGREGATE-VERIFIED", "SOURCE-REPORTED", "UNVERIFIED", "CONTRADICTED"}


class Master:
    def __init__(self, area: str, script: str):
        self.area, self.script, self.rows = area, script, []

    def add(self, metric_id, name, value, unit, status, *, n=None, denom="", agg="", rule="", lo=None, hi=None,
            unc="", model="", task="", condition="", backend="", version="", source="", notes="", previous=None):
        assert status in STATUSES, status
        src_hash = ""
        if source:
            srcs = [s.strip() for s in str(source).split(";") if s.strip()]
            hs = []
            for s in srcs:
                p = ROOT / s if not Path(s).is_absolute() else Path(s)
                hs.append(sha256_file(p) if p.is_file() else "")
            src_hash = ";".join(hs)
        self.rows.append({"metric_id": metric_id, "research_area": self.area, "metric_name": name, "value": value,
                          "unit": unit, "sample_size": n, "denominator_definition": denom, "aggregation_method": agg,
                          "matching_rule": rule, "confidence_interval_lower": lo, "confidence_interval_upper": hi,
                          "uncertainty_method": unc, "model": model, "task": task, "condition": condition,
                          "backend": backend, "experiment_version": version, "source_file": source,
                          "source_sha256": src_hash, "analysis_script": self.script, "git_commit": GIT,
                          "verification_status": status, "previous_value": previous, "notes": notes})

    def save(self):
        PARTS.mkdir(parents=True, exist_ok=True)
        ids = [r["metric_id"] for r in self.rows]
        assert len(ids) == len(set(ids)), "duplicate metric ids in " + self.area
        write_json(PARTS / f"{self.area}.json", self.rows)


def close(a, b, tol=5e-7):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= tol
