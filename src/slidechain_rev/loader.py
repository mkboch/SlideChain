"""Null-safe loader and failure-state classifier for the original per-slide VLM outputs on axis1.

Source layout (read-only):  <root>/Lecture N/Outputs/<org>__<model>/{concepts,triples}/SlideK.json
Each file: {slide_id, model, prompt, raw_output, parsed[, text_length, timestamp_utc]}.

This module never re-parses raw text into semantic items. It reads the frozen legacy `parsed`
field as-is and attaches raw-text *diagnostics* (truncation, template echo, degenerate output)
so that parser failures are counted explicitly instead of being silently treated as empty semantics.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Iterator, Optional

LOADER_VERSION = "0.1.0"
TASKS = ("concepts", "triples")
ITEM_KEYS = {"concepts": ("term",), "triples": ("s", "p", "o")}

# Inferred from lecture_outputs.jsonl (the export sent to the Windows analysis machine).
# UNVERIFIED against the manuscript text until main.tex is available on this server.
LEGACY_FOUR_MODELS = (
    "OpenGVLab/InternVL3-14B",
    "Qwen/Qwen2-VL-7B-Instruct",
    "Qwen/Qwen3-VL-4B-Instruct",
    "llava-hf/llava-onevision-qwen2-7b-ov-hf",
)

# Mutually exclusive primary status, in precedence order.
STATUSES = (
    "missing_file",           # no output file for (lecture, slide, model, task)
    "invalid_json",           # output file not loadable
    "generation_empty",       # raw_output empty / whitespace
    "generation_degenerate",  # completion is token garbage (e.g. '!!!!' streams)
    "template_echo",          # completion reproduces prompt placeholders instead of content
    "parse_null",             # raw non-empty but legacy parser returned null
    "legacy_single_item",     # legacy parser returned one bare item (truncated outer object)
    "accepted_empty",         # container present with zero items after legacy post-filter
    "ok_nonempty",            # container present with >=1 item
    "unexpected_shape",       # anything else
)

PLACEHOLDERS = ("<exact term from slide>", "<verbatim subject>", "<verbatim object>",
                "<short quote from SLIDE_TEXT>", "<short supporting phrase from SLIDE_TEXT>")
PROMPT_TEMPLATE_TAILS = ('"evidence": ["<short supporting phrase from SLIDE_TEXT>"]\n}',
                         '"evidence":"<short quote from SLIDE_TEXT>"}\n  ]\n}',
                         '"evidence": "<short quote>"}\n  ]\n}')  # Idefics2 script uses a different triples prompt
_LECTURE_RE =re.compile(r"^Lecture (\d+)$")
_SLIDE_RE = re.compile(r"^Slide(\d+)\.json$")


@dataclass
class Record:
    lecture: int
    slide: int
    model: str
    task: str
    path: Optional[str]
    status: str
    items: list = field(default_factory=list)   # legacy items, as frozen (single item -> [item])
    completion_chars: int = 0
    completion_closed: Optional[bool] = None    # completion ends with '}' (fences stripped)
    raw_item_markers: int = 0                   # regex count of item keys in completion (diagnostic only)
    prompt_echoed: bool = False


def completion_text(raw: str) -> tuple[str, bool]:
    """Strip an echoed chat prompt (Qwen/LLaVA decode the full sequence). Returns (completion, echoed)."""
    if not raw:
        return "", False
    marker = "\nassistant\n"
    i = raw.rfind(marker)
    if i != -1 and "STRICT INSTRUCTIONS" in raw[:i]:
        return raw[i + len(marker):], True
    # Idefics2 decodes prompt + completion with no role marker: cut after the prompt's own template block
    # (first occurrence after STRICT INSTRUCTIONS), so a template echoed by the model is still detected.
    j = raw.find("STRICT INSTRUCTIONS")
    if raw.startswith("System:") and j != -1:
        for tail in PROMPT_TEMPLATE_TAILS:
            k = raw.find(tail, j)
            if k != -1:
                return raw[k + len(tail):], True
    return raw, False


def _is_degenerate(text: str) -> bool:
    s = re.sub(r"\s", "", text)
    if not s:
        return False
    return s.count("!") / len(s) > 0.2 or not re.search(r"[A-Za-z]{3}", s)


def _is_complete_json(text: str) -> bool:
    """True if the completion (code fences removed) is a single complete JSON object.
    A truncated output can still end in '}' (closing an inner item), so a suffix check is not enough."""
    s = re.sub(r"^```(?:json)?\s*|\s*```\s*$", "", text.strip())
    start = s.find("{")
    if start == -1:
        return False
    try:
        json.loads(s[start:])
        return True
    except ValueError:
        return False


def legacy_items(parsed, task: str) -> tuple[str, list]:
    """Classify the frozen `parsed` value. Returns (shape, items)."""
    if parsed is None:
        return "null", []
    if isinstance(parsed, dict):
        if task in parsed:
            v = parsed[task]
            if isinstance(v, list):
                return ("container_empty" if not v else "container"), [x for x in v if isinstance(x, dict)]
            return "unexpected", []
        if all(k in parsed for k in ITEM_KEYS[task]):
            return "single_item", [parsed]
        return "unexpected", []
    if isinstance(parsed, list):
        return ("container_empty" if not parsed else "list"), [x for x in parsed if isinstance(x, dict)]
    return "unexpected", []


def classify(doc: Optional[dict], task: str) -> tuple[str, list, dict]:
    raw = doc.get("raw_output") or ""
    comp, echoed = completion_text(raw)
    key = r'"term"\s*:' if task == "concepts" else r'"s"\s*:'
    diag = dict(completion_chars=len(comp), prompt_echoed=echoed,
                completion_closed=_is_complete_json(comp) if comp.strip() else None,
                raw_item_markers=len(re.findall(key, comp)))
    shape, items = legacy_items(doc.get("parsed"), task)
    if not raw.strip():
        return "generation_empty", [], diag
    if _is_degenerate(comp):
        return "generation_degenerate", [], diag
    if any(p in comp for p in PLACEHOLDERS):
        return "template_echo", items, diag
    if shape == "null":
        return "parse_null", [], diag
    if shape == "single_item":
        return "legacy_single_item", items, diag
    if shape == "container_empty":
        return "accepted_empty", [], diag
    if shape in ("container", "list"):
        return ("ok_nonempty" if items else "unexpected_shape"), items, diag
    return "unexpected_shape", [], diag


def model_dir_name(model_id: str) -> str:
    return model_id.replace("/", "__")


def discover_slides(root: str) -> list[tuple[int, int]]:
    """Slide keys from Images/ (the generation scripts iterate images). Never assumes 50 per lecture."""
    keys = []
    for name in os.listdir(root):
        m = _LECTURE_RE.match(name)
        if not m:
            continue
        img = os.path.join(root, name, "Images")
        if not os.path.isdir(img):
            continue
        for f in os.listdir(img):
            if f.startswith("."):
                continue
            s = re.match(r"^Slide(\d+)\.(jpe?g|png)$", f, re.I)
            if s:
                keys.append((int(m.group(1)), int(s.group(1))))
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate slide keys in Images/")
    return sorted(keys)


def iter_records(root: str, models=LEGACY_FOUR_MODELS, tasks=TASKS) -> Iterator[Record]:
    for lec, sl in discover_slides(root):
        for model in models:
            for task in tasks:
                p = os.path.join(root, f"Lecture {lec}", "Outputs", model_dir_name(model), task, f"Slide{sl}.json")
                if not os.path.isfile(p):
                    yield Record(lec, sl, model, task, None, "missing_file")
                    continue
                try:
                    with open(p, encoding="utf-8") as f:
                        doc = json.load(f)
                    if not isinstance(doc, dict):
                        raise ValueError("top-level not an object")
                except Exception:
                    yield Record(lec, sl, model, task, p, "invalid_json")
                    continue
                status, items, diag = classify(doc, task)
                yield Record(lec, sl, model, task, p, status, items, **diag)


def unexpected_output_files(root: str, models=LEGACY_FOUR_MODELS) -> list[str]:
    """Output files whose slide id has no matching image (guards against stray/duplicate records)."""
    known = set(discover_slides(root))
    stray = []
    for lec in {k[0] for k in known}:
        for model in models:
            for task in TASKS:
                d = os.path.join(root, f"Lecture {lec}", "Outputs", model_dir_name(model), task)
                if not os.path.isdir(d):
                    continue
                for f in os.listdir(d):
                    m = _SLIDE_RE.match(f)
                    if not m or (lec, int(m.group(1))) not in known:
                        stray.append(os.path.join(d, f))
    return sorted(stray)
