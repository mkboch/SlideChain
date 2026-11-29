"""Build canonical provenance records (canonical-json-v1) from regenerated outputs, with embedded on-chain commitments.

One record per (lecture, slide, model) version stream, covering both tasks. canonical-json-v1 = UTF-8, keys sorted, no
whitespace, arrays keep order, integers only (non-integer numbers are encoded as strings with repr()). Byte-identical to
chain/lib/canonical.js (cross-language test: tests/test_provenance_record.py).
"""
from __future__ import annotations

import hashlib
import json

RECORD_SCHEMA = "slidechain-record-v1"
COURSE_ID = "course:medical-imaging:axis1-corpus-2025"   # opaque identifier; not a public name


def _canon_value(v):
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, int):
        if abs(v) > 2**53 - 1:
            raise ValueError("canonical-json-v1 allows only safe integers")
        return v
    if isinstance(v, float):
        return repr(v)                       # non-integers become strings, never JSON numbers
    if isinstance(v, (list, tuple)):
        return [_canon_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _canon_value(x) for k, x in v.items()}
    raise TypeError(type(v))


def canonicalize(obj) -> str:
    return json.dumps(_canon_value(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return "0x" + hashlib.sha256(data).hexdigest()


def record_hash(record: dict) -> str:
    return sha256_hex(canonicalize(record))


def commitments(gen: dict, session: dict) -> dict:
    """The four bytes32 commitments registered on-chain, derived from logged run metadata."""
    return {
        "inputsDigest": sha256_hex(canonicalize({"image_sha256": gen["image_sha256"], "transcript_sha256": gen["transcript_sha256"]})),
        "modelDigest": sha256_hex(canonicalize({"model_id": session["model"], "revision": session["revision"],
                                                "weights_sha256": dict(sorted(session["weights_sha256"].items()))})),
        "promptDigest": sha256_hex(canonicalize({"prompt_spec_sha256": session["prompt_spec_sha256"], "decoding": session["decoding"],
                                                 "seed": session["seed"], "dtype": session["dtype"],
                                                 "config_files_sha256": dict(sorted(session["config_files_sha256"].items()))})),
        "codeDigest": sha256_hex(canonicalize({"runner_version": session["runner_version"], "parser_version": session["parser_version"],
                                               "git": session["git"]})),
    }


def _task_block(gen: dict | None) -> dict:
    if gen is None:
        return {"status": "missing"}
    p = gen.get("parse") or {}
    return {
        "generation_status": gen["generation_status"],
        "attempt_number": gen.get("attempt_number"),
        "parse_status": p.get("status"),
        "layers": p.get("layers"),
        "answer_sha256": gen.get("answer_sha256"),
        "generated_ids_sha256": gen.get("generated_ids_sha256"),
        "items": [i for i in p.get("items", []) if i.get("schema_valid")],
        "n_items_schema_invalid": sum(1 for i in p.get("items", []) if not i.get("schema_valid")),
    }


def build_record(lecture: int, slide: int, concepts_gen: dict | None, triples_gen: dict | None, session: dict,
                 kind: str = "Initial") -> dict:
    """Record = semantic outputs + statuses + commitments. Semantic correctness is explicitly not asserted."""
    ref = concepts_gen or triples_gen
    return {
        "schema": RECORD_SCHEMA,
        "course": COURSE_ID,
        "lecture": lecture,
        "slide": slide,
        "stream": session["model"],
        "kind": kind,
        "model": {"id": session["model"], "revision": session["revision"]},
        "commitments": commitments(ref, session),
        "tasks": {"concepts": _task_block(concepts_gen), "triples": _task_block(triples_gen)},
        "semantic_correctness": "not_assessed",
    }
