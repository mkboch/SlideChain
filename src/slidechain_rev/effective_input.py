"""Condition-aware effective-input commitment: a PROPOSED record-builder variant (paper Section VI).

`provenance_record.commitments()` commits `inputsDigest` to the hashes of the source files only (slide image and
transcript). Those hashes are identical across input conditions that change what the model actually received (image
only, transcript only, a blank image with the transcript), so such a change is not visible in `inputsDigest`.

`effective_inputs_digest()` instead commits to the effective input of one generation:
- the image mode, and the hash of the image actually given to the model
  (the source image, the blank-pixel image, or none);
- the number of image tokens;
- whether the transcript was in the prompt, and its hash only if it was;
- the prompt-specification hash.

It is used ONLY by the retrospective modality registrations of Section VI (`scripts/section6/s6_build_modality_records.py`,
variant "extended"). The registered 9,102-version history uses `provenance_record.commitments()` unchanged, and the
contract is not affected: `inputsDigest` remains an opaque bytes32.
"""
from __future__ import annotations

from .provenance_record import canonicalize, sha256_hex

SCHEMA = "slidechain-input-condition-v0-proposed"


def effective_input_descriptor(gen: dict) -> dict:
    """The canonical descriptor committed by `effective_inputs_digest` (field names as logged by run_inference.py)."""
    img_mode = gen.get("image_input")
    eff_img = {"original": gen["image_sha256"], "blank_white_same_size": gen.get("blank_image_pixels_sha256"),
               "none_text_only_message": None}.get(img_mode, "UNKNOWN")
    guard = gen.get("modality_guard") or {}
    tr_in = guard.get("transcript_in_prompt")
    return {"schema": SCHEMA, "image_mode": img_mode, "effective_image_sha256": eff_img,
            "image_tokens": guard.get("image_tokens"),
            "transcript_in_prompt": tr_in, "transcript_sha256": gen["transcript_sha256"] if tr_in else None,
            "prompt_spec_sha256": gen["prompt_spec_sha256"]}


def effective_inputs_digest(gen: dict) -> str:
    """0x-prefixed SHA-256 of the canonical-json-v1 descriptor; a drop-in value for `inputsDigest`."""
    return sha256_hex(canonicalize(effective_input_descriptor(gen)))
