"""Analysis of expert annotations (annotations/handbook.md). No annotations exist yet; this code is tested on synthetic fixtures only.

Inputs (CSV, see annotations/schema/annotation_schema.json):
  reference_inventory_adjudicated.csv : slide_key, task, ref_id, item (term or s|p|o), support (transcript|image|both)
  item_judgements_<annotator>.csv     : slide_key, task, item_id, item, label columns...
  equivalence_adjudicated.csv         : slide_key, task, model_item, ref_item, verdict
Outputs are always reported with denominators and with 'unsure' handling stated.
"""
from __future__ import annotations

import itertools
from collections import Counter
from typing import Callable, Iterable, Mapping, Optional

from .metrics import cluster_bootstrap, norm

# ---------------------------------------------------------------- agreement


def cohen_kappa(a: list, b: list, exclude: Iterable = ("unsure",)) -> dict:
    """Cohen's kappa for two raters on the same items. Items where either rater used an excluded label are dropped (counted)."""
    ex = set(exclude)
    pairs = [(x, y) for x, y in zip(a, b) if x not in ex and y not in ex]
    n = len(pairs)
    out = {"n_items": len(a), "n_used": n, "n_excluded": len(a) - n}
    if n == 0:
        return {**out, "kappa": None, "percent_agreement": None}
    po = sum(x == y for x, y in pairs) / n
    ca, cb = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    kappa = None if pe == 1 else (po - pe) / (1 - pe)
    return {**out, "kappa": kappa, "percent_agreement": po, "expected_agreement": pe}


def krippendorff_alpha_nominal(units: Mapping[object, list], exclude: Iterable = ("unsure", None, "")) -> dict:
    """Krippendorff's alpha (nominal) for any number of raters with missing values. units: item -> list of labels."""
    ex = set(exclude)
    coinc = Counter()
    n_pairable = 0
    for labels in units.values():
        vals = [v for v in labels if v not in ex]
        m = len(vals)
        if m < 2:
            continue
        n_pairable += m
        for i, j in itertools.permutations(range(m), 2):
            coinc[(vals[i], vals[j])] += 1 / (m - 1)
    if n_pairable == 0:
        return {"alpha": None, "n_pairable_values": 0}
    nc = Counter()
    for (c, _), w in coinc.items():
        nc[c] += w
    n = sum(nc.values())
    do = sum(w for (c, k), w in coinc.items() if c != k)
    de = sum(nc[c] * nc[k] for c in nc for k in nc if c != k) / (n - 1)
    return {"alpha": None if de == 0 else 1 - do / de, "n_pairable_values": n_pairable, "n_units": len(units)}

# ---------------------------------------------------------------- precision / recall / F1


def precision(judgements: list[dict], positive: Callable[[dict], Optional[bool]]) -> dict:
    """Item precision from adjudicated judgements. positive() returns True/False, or None for unsure (excluded, counted).
    Sensitivity: unsure counted as not positive."""
    vals = [positive(j) for j in judgements]
    known = [v for v in vals if v is not None]
    return {"n_items": len(vals), "n_unsure": len(vals) - len(known),
            "precision": (sum(known) / len(known)) if known else None,
            "precision_unsure_as_negative": (sum(v is True for v in vals) / len(vals)) if vals else None}


def recall_against_reference(model_items: set, reference_items: set,
                             equivalent: Optional[Callable[[str, str], bool]] = None) -> dict:
    """Recall of an ADJUDICATED reference inventory by model items. exact: norm-v1 string identity;
    validated: exact OR expert-adjudicated equivalence, one-to-one. Both always reported separately."""
    out = {"n_reference": len(reference_items), "n_model_items": len(model_items)}
    mi, ri = {norm(x) for x in model_items}, {norm(x) for x in reference_items}
    out["exact_matches"] = len(mi & ri)
    used, val = set(), 0
    for r in sorted(ri):
        for m in sorted(mi - used):
            if m == r or (equivalent is not None and equivalent(m, r)):
                used.add(m)
                val += 1
                break
    out["validated_matches"] = val if equivalent is not None else None
    out["recall_exact"] = out["exact_matches"] / len(ri) if ri else None
    out["recall_validated"] = (val / len(ri)) if (ri and equivalent is not None) else None
    return out


def f1(p: Optional[float], r: Optional[float]) -> Optional[float]:
    if p is None or r is None or p + r == 0:
        return None
    return 2 * p * r / (p + r)


def clustered_ci(rows_by_lecture: Mapping[object, list], num: Callable[[dict], float], den: Callable[[dict], float],
                 **kw) -> dict:
    """Lecture-cluster bootstrap CI for a pooled ratio sum(num)/sum(den)."""
    def stat(rows):
        d = sum(den(r) for r in rows)
        return sum(num(r) for r in rows) / d if d else None
    return cluster_bootstrap(rows_by_lecture, stat, **kw)

# ---------------------------------------------------------------- schema v0.2 definitions (annotations/schema, handbook v0.2 §5)


def concept_positive(j: Mapping) -> Optional[bool]:
    """Concept precision positive: correct == yes AND relevance in {key, peripheral} AND support in {transcript, image, both}.
    None (excluded, counted) if any of the three fields is unsure/blank."""
    if any(j.get(k) in ("unsure", "", None) for k in ("correct", "relevance", "support")):
        return None
    return j["correct"] == "yes" and j["relevance"] in ("key", "peripheral") and j["support"] in ("transcript", "image", "both")


def triple_positive(j: Mapping) -> Optional[bool]:
    """Triple precision positive: subject_ok, object_ok, predicate_ok, direction_ok all yes AND relation == supported."""
    ks = ("subject_ok", "object_ok", "predicate_ok", "direction_ok", "relation")
    if any(j.get(k) in ("unsure", "", None) for k in ks):
        return None
    return all(j[k] == "yes" for k in ks[:4]) and j["relation"] == "supported"


def support_summary(judgements: list[dict]) -> dict:
    """Expert-judged support of model items: groundedness = share with support in {transcript, image, both}; unsupported
    (hallucinated) = share with support == none; both over items with a known label (unsure counted separately)."""
    c = Counter(j.get("support") for j in judgements)
    known = sum(c[k] for k in ("transcript", "image", "both", "none"))
    g = c["transcript"] + c["image"] + c["both"]
    return {"n_items": len(judgements), "n_unsure_or_blank": len(judgements) - known, "distribution": dict(c),
            "groundedness": g / known if known else None, "unsupported_rate": c["none"] / known if known else None,
            "image_only_share_of_grounded": c["image"] / g if g else None}


def per_model(judgements: list[dict], sealed_key: Mapping[str, list]) -> dict:
    """Unseal pooled judgements: model -> the judgement rows of items that model produced (an item can belong to several models).
    Use only after adjudication is complete (annotations/sealed/item_model_key.json)."""
    out: dict = {}
    for j in judgements:
        for m in sealed_key.get(j["item_id"], []):
            out.setdefault(m, []).append(j)
    return out
