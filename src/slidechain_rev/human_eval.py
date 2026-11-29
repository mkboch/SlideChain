"""Row layout, value domains and validation of the four-participant evaluation CSVs (configs/human_eval_four_rater_pilot_v1.json,
annotations/four_rater_pilot_addendum_v1.md). Standard library only. No label is created here.

One long-format CSV per participant. Every participant receives the same row IDs; only participant_id differs.
Row types:
  A_concept     Task A blind reference concept slot (<= 15 per slide): ref_item, support
  A_relation    Task A blind reference relation slot (<= 10 per slide): ref_s, ref_p, ref_o, support
  B_concept     Task B pooled model-blind concept: categories_correct, relevance, correct, support
  B_triple      Task B pooled model-blind triple: subject_ok, object_ok, predicate_ok, direction_ok, relation, support
  C_concept_pair / C_triple_pair   Task C candidate pair: verdict
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Iterable, Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
_SCHEMA = json.load(open(os.path.join(ROOT, "annotations/schema/annotation_schema.json")))

FIXED = ["row_id", "participant_id", "handbook_version", "row_type", "slide_key", "item_id", "item_a_id", "item_b_id", "content_status"]
CONTENT = ["item", "categories_proposed", "s", "p", "o", "item_a", "item_b"]
ENTRY = ["ref_item", "ref_s", "ref_p", "ref_o", "categories_correct", "relevance", "correct", "subject_ok", "object_ok", "predicate_ok",
         "direction_ok", "relation", "support", "verdict", "notes"]
COLUMNS = FIXED + CONTENT + ENTRY

WITHHELD, RELEASED, NA = "withheld_pending_permission", "released", "not_applicable"

_CJ, _TJ = _SCHEMA["concept_judgement"], _SCHEMA["triple_judgement"]
DOMAINS = {
    "A_concept": {"support": _SCHEMA["reference_inventory"]["support"]},
    "A_relation": {"ref_p": _SCHEMA["reference_inventory"]["p"], "support": _SCHEMA["reference_inventory"]["support"]},
    "B_concept": {"relevance": _CJ["relevance"], "correct": _CJ["correct"], "support": _CJ["support"]},
    "B_triple": {k: _TJ[k] for k in ("subject_ok", "object_ok", "predicate_ok", "direction_ok", "relation", "support")},
    "C_concept_pair": {"verdict": _SCHEMA["equivalence"]["verdict"] + ["unsure"]},
    "C_triple_pair": {"verdict": _SCHEMA["equivalence"]["verdict"] + ["unsure"]},
}
# Editable columns per row type, and the ones that must be filled for the row to count as complete.
EDITABLE = {
    "A_concept": ["ref_item", "support", "notes"],
    "A_relation": ["ref_s", "ref_p", "ref_o", "support", "notes"],
    "B_concept": ["categories_correct", "relevance", "correct", "support", "notes"],
    "B_triple": ["subject_ok", "object_ok", "predicate_ok", "direction_ok", "relation", "support", "notes"],
    "C_concept_pair": ["verdict", "notes"],
    "C_triple_pair": ["verdict", "notes"],
}
REQUIRED = {
    "A_concept": [], "A_relation": [],            # optional slots; all-or-nothing when used (checked below)
    "B_concept": ["categories_correct", "relevance", "correct", "support"],
    "B_triple": ["subject_ok", "object_ok", "predicate_ok", "direction_ok", "relation", "support"],
    "C_concept_pair": ["verdict"], "C_triple_pair": ["verdict"],
}
# Fields entering agreement and adjudication (pre-adjudication agreement, then field-level adjudication).
AGREEMENT_FIELDS = {
    "B_concept": ["categories_correct", "relevance", "correct", "support"],
    "B_triple": ["subject_ok", "object_ok", "predicate_ok", "direction_ok", "relation", "support"],
    "C_concept_pair": ["verdict"], "C_triple_pair": ["verdict"],
}
PARTICIPANTS = ["P01", "P02", "P03", "P04"]
OUTPUT_NAME = {p: f"output{i}.csv" for i, p in enumerate(PARTICIPANTS, 1)}



def read_csv(path: str) -> tuple[list[str], list[dict]]:
    """Read a returned CSV tolerantly: UTF-8 with or without BOM, CRLF or LF (spreadsheet round trips)."""
    raw = open(path, "rb").read().decode("utf-8-sig")
    rd = csv.DictReader(io.StringIO(raw, newline=""))
    rows = [{k: (v if v is not None else "") for k, v in r.items()} for r in rd]
    return rd.fieldnames or [], rows


def _cats(s: str) -> set:
    return {c.strip() for c in s.split("|") if c.strip()}


def validate_rows(header: list[str], rows: list[dict], template: list[dict], participant: str,
                  released: Optional[dict] = None) -> dict:
    """Validate one participant's file against the template rows (list of dicts in template order).
    released: row_id -> content columns and content_status as distributed, when content has been released (fixed-cell comparison and
    category-subset checks use it)."""
    errors, warnings = [], []
    if header != COLUMNS:
        missing, extra = [c for c in COLUMNS if c not in header], [c for c in header if c not in COLUMNS]
        (errors if missing or extra else warnings).append(
            {"check": "header", "missing": missing, "extra": extra, "detail": "column order differs" if not (missing or extra) else None})
    tmpl = {r["row_id"]: r for r in template}
    ids = [r.get("row_id", "") for r in rows]
    dup = sorted({i for i in ids if ids.count(i) > 1}) if len(ids) != len(set(ids)) else []
    if dup:
        errors.append({"check": "duplicate_row_ids", "row_ids": dup[:20], "n": len(dup)})
    missing_ids, extra_ids = sorted(set(tmpl) - set(ids)), sorted(set(ids) - set(tmpl))
    if missing_ids or extra_ids:
        errors.append({"check": "row_id_set", "missing": missing_ids[:20], "n_missing": len(missing_ids), "unknown": extra_ids[:20], "n_unknown": len(extra_ids)})
    if not missing_ids and not extra_ids and not dup and ids != [r["row_id"] for r in template]:
        warnings.append({"check": "row_order", "detail": "rows were reordered; rows are matched by row_id"})
    complete = {t: [0, 0] for t in EDITABLE}          # row type -> [complete, total]
    fixed_changed, bad_values = [], []
    for r in rows:
        rid = r.get("row_id", "")
        t = tmpl.get(rid)
        if t is None:
            continue
        rt = t["row_type"]
        if r.get("participant_id", "") != participant:
            bad_values.append({"row_id": rid, "field": "participant_id", "value": r.get("participant_id", ""), "expected": participant})
        expect = {**t, **(released or {}).get(rid, {})}          # released copies: content as distributed
        for c in FIXED + CONTENT:
            if c == "participant_id":
                continue
            if c in r and r[c].strip() != expect[c].strip():
                fixed_changed.append({"row_id": rid, "field": c})
        for c in ENTRY:
            if c not in EDITABLE[rt] and r.get(c, "").strip():
                bad_values.append({"row_id": rid, "field": c, "value": r[c][:40], "expected": "blank for this row type"})
        for c, dom in DOMAINS.get(rt, {}).items():
            v = r.get(c, "").strip()
            if v and v not in dom:
                bad_values.append({"row_id": rid, "field": c, "value": v[:40], "expected": dom})
        if rt == "B_concept":
            v = r.get("categories_correct", "").strip()
            if v and v not in ("none", "unsure"):
                proposed = _cats((released or {}).get(rid, {}).get("categories_proposed", "")) if released else None
                if proposed is not None and not _cats(v) <= proposed:
                    bad_values.append({"row_id": rid, "field": "categories_correct", "value": v[:40], "expected": "subset of categories_proposed, none or unsure"})
        if rt in ("A_concept", "A_relation"):
            used = [c for c in EDITABLE[rt] if c != "notes" and r.get(c, "").strip()]
            need = [c for c in EDITABLE[rt] if c != "notes"]
            if used and len(used) != len(need):
                bad_values.append({"row_id": rid, "field": ",".join(sorted(set(need) - set(used))), "value": "", "expected": "a used slot needs every field"})
            if rt == "A_relation" and r.get("ref_p", "").strip() == "other" and not r.get("notes", "").strip():
                bad_values.append({"row_id": rid, "field": "notes", "value": "", "expected": "describe the relation when ref_p = other"})
            continue
        complete[rt][1] += 1
        if all(r.get(c, "").strip() for c in REQUIRED[rt]):
            complete[rt][0] += 1
    if fixed_changed:
        warnings.append({"check": "fixed_or_content_cells_changed", "n": len(fixed_changed), "examples": fixed_changed[:10],
                         "detail": "ignored: the template is authoritative for these columns"})
    if bad_values:
        errors.append({"check": "values", "n": len(bad_values), "examples": bad_values[:25]})
    a_used = {}
    for r in rows:
        t = tmpl.get(r.get("row_id", ""))
        if t and t["row_type"] in ("A_concept", "A_relation") and (r.get("ref_item", "").strip() or r.get("ref_s", "").strip()):
            a_used[t["slide_key"]] = a_used.get(t["slide_key"], 0) + 1
    slides = sorted({t["slide_key"] for t in template if t["slide_key"]})
    no_ref = [s for s in slides if not a_used.get(s)]
    if no_ref:
        warnings.append({"check": "slides_without_reference_items", "n": len(no_ref), "slides": no_ref[:20],
                         "detail": "allowed (a slide may have no key content) but should be explained in the notes of the slide's _A_C01 row"})
    is_complete = all(c == n for c, n in complete.values())
    return {"ok": not errors, "complete": is_complete and not errors,
            "completion": {k: {"complete": c, "total": n} for k, (c, n) in complete.items() if n}, "errors": errors, "warnings": warnings}


def label_vectors(files: dict, template: list[dict], row_types: Iterable[str]) -> dict:
    """participant -> row_id -> row, restricted to the given row types (rows keyed by row_id, so order does not matter)."""
    keep = {t["row_id"] for t in template if t["row_type"] in set(row_types)}
    return {p: {r["row_id"]: r for r in rows if r.get("row_id") in keep} for p, rows in files.items()}
