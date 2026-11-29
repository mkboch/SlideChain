"""Semantic agreement metrics (spec: docs/04_metrics_spec.md, v1.0).

Inputs are per-(slide, model) observations: a frozenset of canonical item identities, or an `Ineligible(reason)`
marker for any record that failed (generation/parse/missing). Ineligible records are never coerced to empty sets.

Nothing here measures correctness. Exact-match functions are the reproducible primary; semantic-equivalence matching is
in a separate section and only produces *candidate* alignments unless an expert-adjudicated equivalence table is supplied.
"""
from __future__ import annotations

import itertools
import random
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Optional

METRICS_VERSION = "1.0.0"
NORM_VERSION = "norm-v1"

PREDICATES = frozenset({"uses", "via", "represents", "depends_on", "measures", "produces", "reconstructs_with"})
CATEGORIES = frozenset({"software", "workflow", "mathematics", "signal_processing", "frequency_domain", "physics",
                        "instrumentation", "data_processing", "reconstruction", "quality_metric", "communication",
                        "modality", "anatomy", "algorithm", "ai_ml"})


@dataclass(frozen=True)
class Ineligible:
    reason: str


Obs = "frozenset | Ineligible"

# ---------------------------------------------------------------- normalization

_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"})
_STRIP = " \t\n.,;:!?\"'`()[]{}"


def norm(s: object, variant: str = NORM_VERSION) -> str:
    """norm-v1: NFKC, legacy quote/dash map, casefold, collapse whitespace, strip edge punctuation.
    norm-v1p: additionally strips a trailing plural 's' from tokens longer than 3 chars (not ss/us/is endings)."""
    if not isinstance(s, str):
        return ""
    t = unicodedata.normalize("NFKC", s).translate(_QUOTES).casefold()
    t = re.sub(r"\s+", " ", t).strip(_STRIP)
    if variant == "norm-v1p":
        t = " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w
                     for w in t.split(" "))
    elif variant != NORM_VERSION:
        raise ValueError(variant)
    return t


def norm_predicate(p: object) -> str:
    return re.sub(r"\s+", "_", norm(p)) if isinstance(p, str) else ""


def concept_key(item: Mapping, identity: str = "term", variant: str = NORM_VERSION):
    """identity='term' -> norm(term); 'term+cat' -> (norm(term), casefolded category). None if unusable."""
    term = norm(item.get("term"), variant)
    if not term:
        return None
    if identity == "term":
        return term
    if identity == "term+cat":
        return (term, norm(item.get("category")))
    raise ValueError(identity)


def triple_key(item: Mapping, identity: str = "spo", variant: str = NORM_VERSION):
    """identity='spo' -> (s, p, o); 'so' -> (s, o) predicate-agnostic sensitivity. None if any part empty."""
    s, p, o = norm(item.get("s"), variant), norm_predicate(item.get("p")), norm(item.get("o"), variant)
    if not s or not o or (identity == "spo" and not p):
        return None
    if identity == "spo":
        return (s, p, o)
    if identity == "so":
        return (s, o)
    raise ValueError(identity)


def item_set(items: Iterable[Mapping], key_fn: Callable) -> tuple[frozenset, dict]:
    """Canonical set + counts of dropped (unusable) and within-model duplicate items."""
    keys, dropped = [], 0
    for it in items:
        k = key_fn(it) if isinstance(it, Mapping) else None
        if k is None:
            dropped += 1
        else:
            keys.append(k)
    s = frozenset(keys)
    return s, {"n_items_in": len(keys) + dropped, "n_dropped_unusable": dropped, "n_within_model_duplicates": len(keys) - len(s)}

# ---------------------------------------------------------------- pairwise exact-match disagreement


def jaccard_distance(a: frozenset, b: frozenset) -> float:
    """1 - |a∩b|/|a∪b|. Both empty -> 0.0 (no observed divergence; callers flag it). One empty -> 1.0."""
    u = a | b
    if not u:
        return 0.0
    return 1.0 - len(a & b) / len(u)


@dataclass
class SlideAgreement:
    n_models_eligible: int
    n_pairs: int
    n_pairs_both_empty: int
    dispersion: Optional[float]               # mean pairwise distance over eligible pairs; None if no pair
    dispersion_excl_both_empty: Optional[float]
    union_breadth: Optional[int]              # |union| over eligible models (descriptive, NOT disagreement)
    mean_set_size: Optional[float]
    n_blank: int                              # eligible models with empty set
    support_share: dict                       # k -> |items in >=k models| / |union|; None if union empty
    pair_distances: dict                      # (m1, m2) -> distance
    ineligible: dict                          # model -> reason


def slide_agreement(obs: Mapping[str, object], models: Iterable[str]) -> SlideAgreement:
    models = list(models)
    elig = {m: obs[m] for m in models if isinstance(obs.get(m), frozenset)}
    inel = {m: (obs[m].reason if isinstance(obs.get(m), Ineligible) else "missing_observation")
            for m in models if m not in elig}
    pairs = {}
    both_empty = 0
    for a, b in itertools.combinations([m for m in models if m in elig], 2):
        pairs[(a, b)] = jaccard_distance(elig[a], elig[b])
        both_empty += (not elig[a] and not elig[b])
    nonboth = [d for (a, b), d in pairs.items() if elig[a] or elig[b]]
    union = frozenset().union(*elig.values()) if elig else None
    support = {}
    if union:
        counts = {x: sum(x in s for s in elig.values()) for x in union}
        for k in range(2, len(models) + 1):
            support[k] = sum(c >= k for c in counts.values()) / len(union)
    else:
        support = {k: None for k in range(2, len(models) + 1)}
    return SlideAgreement(
        n_models_eligible=len(elig), n_pairs=len(pairs), n_pairs_both_empty=both_empty,
        dispersion=(sum(pairs.values()) / len(pairs)) if pairs else None,
        dispersion_excl_both_empty=(sum(nonboth) / len(nonboth)) if nonboth else None,
        union_breadth=len(union) if union is not None else None,
        mean_set_size=(sum(len(s) for s in elig.values()) / len(elig)) if elig else None,
        n_blank=sum(not s for s in elig.values()),
        support_share=support, pair_distances=pairs, ineligible=inel,
    )

# ---------------------------------------------------------------- union-relative lexical omission


@dataclass
class OmissionResult:
    n_slides: int
    n_baseline_ineligible: int
    n_union_empty: int          # undefined: no union content
    n_defined: int
    macro: Optional[float]      # mean over defined slides of |U\B|/|U|
    micro: Optional[float]      # sum|U\B| / sum|U|
    sum_union: int
    sum_omitted: int


def union_relative_omission(per_slide: Mapping[object, Mapping[str, object]], baseline: str,
                            models: Iterable[str]) -> OmissionResult:
    """Share of union items (over eligible models) absent from the baseline model. Not recall; not false negatives."""
    models = list(models)
    vals, su, so, inel, empty = [], 0, 0, 0, 0
    for obs in per_slide.values():
        b = obs.get(baseline)
        if not isinstance(b, frozenset):
            inel += 1
            continue
        sets = [obs[m] for m in models if isinstance(obs.get(m), frozenset)]
        u = frozenset().union(*sets)
        if not u:
            empty += 1
            continue
        om = len(u - b)
        vals.append(om / len(u))
        su += len(u)
        so += om
    return OmissionResult(len(per_slide), inel, empty, len(vals),
                          (sum(vals) / len(vals)) if vals else None, (so / su) if su else None, su, so)

# ---------------------------------------------------------------- uncertainty


def cluster_bootstrap(clusters: Mapping[object, list], stat: Callable[[list], Optional[float]],
                      n_boot: int = 10000, seed: int = 20261028, alpha: float = 0.05) -> dict:
    """Percentile CI resampling whole clusters (lectures) with replacement. `stat` receives the pooled row list
    (so ratio estimators are recomputed per replicate). Replicates where stat is None are counted, not dropped silently."""
    keys = sorted(clusters)
    rng = random.Random(seed)
    point = stat([r for k in keys for r in clusters[k]])
    reps, undefined = [], 0
    for _ in range(n_boot):
        rows = [r for k in (rng.choice(keys) for _ in keys) for r in clusters[k]]
        v = stat(rows)
        if v is None:
            undefined += 1
        else:
            reps.append(v)
    reps.sort()
    lo = reps[int((alpha / 2) * (len(reps) - 1))] if reps else None
    hi = reps[int((1 - alpha / 2) * (len(reps) - 1))] if reps else None
    return {"point": point, "ci_low": lo, "ci_high": hi, "n_boot": n_boot, "n_undefined_replicates": undefined,
            "n_clusters": len(keys), "seed": seed}


def relative_strata(values: Mapping[object, float], n: int = 3) -> dict:
    """Rank-based strata of dispersion labelled 'relative dispersion stratum k/n'. Definitional by construction:
    NOT validated stability classes and carrying no predictive meaning."""
    order = sorted(values, key=lambda k: (values[k], str(k)))
    return {k: f"relative_dispersion_stratum_{1 + (i * n) // len(order)}_of_{n}" for i, k in enumerate(order)}

# ---------------------------------------------------------------- semantic equivalence (separate layer)


def char_ngram_similarity(a: str, b: str, n: int = 3) -> float:
    """Deterministic lexical similarity used only to propose candidates (Dice over padded char n-grams)."""
    def grams(s):
        s = f"  {s} "
        return {s[i:i + n] for i in range(len(s) - n + 1)}
    ga, gb = grams(a), grams(b)
    return 2 * len(ga & gb) / (len(ga) + len(gb)) if ga and gb else 0.0


def candidate_alignment(a: Iterable[str], b: Iterable[str], sim: Callable[[str, str], float] = char_ngram_similarity,
                        threshold: float = 0.8) -> list[tuple[str, str, float]]:
    """Symmetric one-to-one candidate matches between two sets: greedy on descending similarity with deterministic
    tie-breaks; exact identities are matched first. No transitive merging (each item used at most once).
    Output is a CANDIDATE list for expert audit, never ground truth."""
    a, b = sorted(set(a)), sorted(set(b))
    scored = sorted(((1.0 if x == y else sim(x, y), x, y) for x in a for y in b), key=lambda t: (-t[0], t[1], t[2]))
    used_a, used_b, out = set(), set(), []
    for s, x, y in scored:
        if s < threshold:
            break
        if x in used_a or y in used_b:
            continue
        used_a.add(x)
        used_b.add(y)
        out.append((x, y, s))
    return out


def validated_equivalence_distance(a: frozenset, b: frozenset, equivalent: Callable[[object, object], bool]) -> float:
    """Jaccard-style distance where cross-set matches come from an EXPERT-ADJUDICATED equivalence predicate.
    One-to-one: matched items count once. Both empty -> 0.0, one empty -> 1.0 (same conventions as exact match)."""
    if not a and not b:
        return 0.0
    used_b, matches = set(), 0
    for x in sorted(a, key=str):
        for y in sorted(b - used_b, key=str):
            if x == y or equivalent(x, y):
                used_b.add(y)
                matches += 1
                break
    return 1.0 - matches / (len(a) + len(b) - matches)


def equivalence_from_table(rows: Iterable[tuple[str, str, str]]) -> Callable[[object, object], bool]:
    """Build an equivalence predicate from adjudicated rows (item_a, item_b, verdict in {'equivalent', ...}).
    Symmetric, NOT transitive (a~b and b~c does not imply a~c)."""
    eq = set()
    for x, y, verdict in rows:
        if verdict == "equivalent":
            eq.add((x, y))
            eq.add((y, x))
    return lambda x, y: (x, y) in eq
