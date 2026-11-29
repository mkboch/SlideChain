"""Strict answer parser for regenerated outputs (parser-v2).

Input is the *generated answer only* (input tokens are separated at the token level by the inference harness, so no
prompt-echo string search is ever needed). Only known wrappers are removed: surrounding whitespace and a single
markdown code fence (```json ... ``` or ``` ... ```). The remaining text must be one complete JSON value.
Nothing is repaired, completed, or reconstructed. Items are validated and FLAGGED, not silently filtered.
"""
from __future__ import annotations

import json
import math
import re

from .metrics import CATEGORIES, PREDICATES, norm, norm_predicate

PARSER_VERSION = "parser-v2.1.0"
# v2.1.0 (2026-10-28): adds layered status fields, item-cap and duplicate flags. Statuses and item validation unchanged.
ITEM_CAPS = {"concepts": 15, "triples": 10}  # from prompt spec v1/v1.1; compliance is flagged, never enforced
TASK_KEYS = {"concepts": "concepts", "triples": "triples"}

# Mutually exclusive answer-level statuses.
ANSWER_STATUSES = (
    "ok_nonempty",           # valid JSON, schema-valid container with >=1 item
    "ok_empty",              # valid JSON, schema-valid container with 0 items (a legitimate empty extraction)
    "empty_answer",          # model generated no non-whitespace text
    "truncated",             # hit max_new_tokens without EOS and JSON is incomplete
    "invalid_json",          # stopped normally but answer is not one complete JSON value
    "schema_invalid",        # JSON but not {"<task>": [...]}
)

_FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?\s*```$", re.S)


def strip_known_wrappers(answer: str) -> tuple[str, list[str]]:
    removed = []
    s = answer.strip()
    m = _FENCE.match(s)
    if m:
        s = m.group(1).strip()
        removed.append("code_fence")
    return s, removed


def _grounded(span: str, transcript_norm: str) -> bool:
    n = norm(span)
    return bool(n) and n in transcript_norm


def validate_concept(it, transcript_norm: str) -> dict:
    if not isinstance(it, dict):
        return {"schema_valid": False, "reason": "item_not_object"}
    term, cat = it.get("term"), it.get("category")
    if not isinstance(term, str) or not norm(term):
        return {"schema_valid": False, "reason": "missing_term"}
    out = {"schema_valid": True, "term": term, "category": cat,
           "category_allowed": isinstance(cat, str) and norm(cat) in CATEGORIES,
           "grounded_in_transcript": _grounded(term, transcript_norm)}
    mods = it.get("modalities")
    out["evidence"] = it.get("evidence")
    out["evidence_in_transcript"] = isinstance(it.get("evidence"), str) and _grounded(it["evidence"], transcript_norm)
    out["modalities"] = mods if isinstance(mods, list) else None
    out["modalities_valid"] = isinstance(mods, list) and len(mods) > 0 and all(m in ("text", "image") for m in mods)
    return out


def validate_triple(it, transcript_norm: str) -> dict:
    if not isinstance(it, dict):
        return {"schema_valid": False, "reason": "item_not_object"}
    s, p, o = it.get("s"), it.get("p"), it.get("o")
    if not all(isinstance(x, str) and norm(x) for x in (s, p, o)):
        return {"schema_valid": False, "reason": "missing_spo"}
    conf = it.get("confidence")
    mods = it.get("modalities")
    return {"schema_valid": True, "s": s, "p": p, "o": o,
            "predicate_allowed": norm_predicate(p) in PREDICATES,
            "s_grounded_in_transcript": _grounded(s, transcript_norm),
            "o_grounded_in_transcript": _grounded(o, transcript_norm),
            "modalities": mods if isinstance(mods, list) else None,
            "modalities_valid": isinstance(mods, list) and len(mods) > 0 and all(m in ("text", "image") for m in mods),
            "confidence": conf,
            "confidence_valid": isinstance(conf, (int, float)) and not isinstance(conf, bool)
                                and math.isfinite(conf) and 0.0 <= conf <= 1.0,
            "evidence": it.get("evidence"),
            "evidence_in_transcript": isinstance(it.get("evidence"), str) and _grounded(it["evidence"], transcript_norm)}


def parse_answer(answer: str, task: str, transcript: str, hit_token_limit: bool) -> dict:
    """Returns {status, wrappers_removed, items:[validated...], counts...}. `hit_token_limit` comes from the harness
    (generated length == max_new_tokens and last token is not EOS)."""
    key = TASK_KEYS[task]
    res = {"parser_version": PARSER_VERSION, "task": task, "hit_token_limit": bool(hit_token_limit),
           "wrappers_removed": [], "items": [], "json_error": None}
    if not isinstance(answer, str) or not answer.strip():
        res["status"] = "empty_answer"
        return _counts(res, task)
    body, res["wrappers_removed"] = strip_known_wrappers(answer)
    try:
        obj = json.loads(body)
    except ValueError as e:
        res["json_error"] = str(e)[:200]
        res["status"] = "truncated" if hit_token_limit else "invalid_json"
        return _counts(res, task)
    if not isinstance(obj, dict) or not isinstance(obj.get(key), list):
        res["status"] = "schema_invalid"
        return _counts(res, task)
    tn = norm(transcript)
    validate = validate_concept if task == "concepts" else validate_triple
    res["items"] = [validate(it, tn) for it in obj[key]]
    res["extra_top_level_keys"] = sorted(k for k in obj if k not in (key, "evidence"))
    res["status"] = "ok_nonempty" if obj[key] else "ok_empty"
    return _counts(res, task)


def _identity(i: dict, task: str):
    if task == "concepts":
        return norm(i.get("term"))
    return (norm(i.get("s")), norm_predicate(i.get("p")), norm(i.get("o")))


def _counts(res: dict, task: str) -> dict:
    items = res["items"]
    valid = [i for i in items if i.get("schema_valid")]
    res["n_items_raw"] = len(items)
    res["n_items_schema_valid"] = len(valid)
    if task == "concepts":
        res["n_category_violations"] = sum(not i["category_allowed"] for i in valid)
        res["n_ungrounded"] = sum(not i["grounded_in_transcript"] for i in valid)
    else:
        res["n_predicate_violations"] = sum(not i["predicate_allowed"] for i in valid)
        res["n_ungrounded"] = sum(not (i["s_grounded_in_transcript"] and i["o_grounded_in_transcript"]) for i in valid)
        res["n_confidence_invalid"] = sum(not i["confidence_valid"] for i in valid)
    res["n_evidence_not_in_transcript"] = sum(not i.get("evidence_in_transcript", False) for i in valid)
    res["n_modalities_invalid"] = sum(not i.get("modalities_valid", False) for i in valid)
    ids = [_identity(i, task) for i in valid]
    res["n_duplicate_items"] = len(ids) - len(set(ids))
    res["item_cap"] = ITEM_CAPS[task]
    res["exceeds_item_cap"] = len(items) > ITEM_CAPS[task]
    st = res["status"]
    permitted = res.get("n_category_violations", res.get("n_predicate_violations", 0))
    # Layered view (each layer is conditional on the previous one; correctness is never assessed here)
    res["layers"] = {
        "response_complete": not res["hit_token_limit"],
        "json_valid": st in ("ok_nonempty", "ok_empty", "schema_invalid"),
        "schema_valid": st in ("ok_nonempty", "ok_empty"),
        "n_items_schema_valid": len(valid),
        "n_items_permitted_type": len(valid) - permitted,
        "n_items_transcript_grounded": len(valid) - res["n_ungrounded"],
        "semantic_correctness": "not_assessed",
    }
    return res
