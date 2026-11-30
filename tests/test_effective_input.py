"""Tests for the proposed condition-aware effective-input commitment (Section VI; synthetic metadata only)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.effective_input import SCHEMA, effective_input_descriptor, effective_inputs_digest  # noqa: E402
from slidechain_rev.provenance_record import canonicalize, sha256_hex  # noqa: E402

BASE = {"image_sha256": "i" * 64, "transcript_sha256": "t" * 64, "blank_image_pixels_sha256": "b" * 64}
CONDITIONS = {
    "M_combined": {"image_input": "original", "modality_guard": {"transcript_in_prompt": True, "image_tokens": 1196}, "prompt_spec_sha256": "1" * 64},
    "M_image_only": {"image_input": "original", "modality_guard": {"transcript_in_prompt": False, "image_tokens": 1196}, "prompt_spec_sha256": "2" * 64},
    "M_transcript_only": {"image_input": "none_text_only_message", "modality_guard": {"transcript_in_prompt": True, "image_tokens": 0}, "prompt_spec_sha256": "3" * 64},
    # same prompt spec as the combined condition: only the effective image differs
    "M_blank_image": {"image_input": "blank_white_same_size", "modality_guard": {"transcript_in_prompt": True, "image_tokens": 1196}, "prompt_spec_sha256": "1" * 64},
}
GENS = {c: {**BASE, **v} for c, v in CONDITIONS.items()}


class TestEffectiveInput(unittest.TestCase):
    def test_source_file_commitment_cannot_distinguish_conditions(self):
        # what provenance_record.commitments() hashes for inputsDigest: identical in all four conditions
        src = {sha256_hex(canonicalize({"image_sha256": g["image_sha256"], "transcript_sha256": g["transcript_sha256"]})) for g in GENS.values()}
        self.assertEqual(len(src), 1)

    def test_effective_commitment_distinguishes_every_condition(self):
        digests = {c: effective_inputs_digest(g) for c, g in GENS.items()}
        self.assertEqual(len(set(digests.values())), 4)
        self.assertNotEqual(digests["M_combined"], digests["M_blank_image"])   # same prompt spec, different effective image

    def test_descriptor_fields(self):
        d = effective_input_descriptor(GENS["M_image_only"])
        self.assertEqual(d["schema"], SCHEMA)
        self.assertIsNone(d["transcript_sha256"])                               # transcript not given -> not committed
        self.assertEqual(effective_input_descriptor(GENS["M_transcript_only"])["effective_image_sha256"], None)
        self.assertEqual(effective_input_descriptor(GENS["M_blank_image"])["effective_image_sha256"], "b" * 64)
        self.assertEqual(effective_input_descriptor({**GENS["M_combined"], "image_input": "other"})["effective_image_sha256"], "UNKNOWN")

    def test_deterministic_and_bytes32(self):
        a = effective_inputs_digest(GENS["M_combined"])
        self.assertEqual(a, effective_inputs_digest(dict(reversed(list(GENS["M_combined"].items())))))
        self.assertRegex(a, r"^0x[0-9a-f]{64}$")

    def test_known_answer(self):
        # pins the canonical encoding of the descriptor (canonical-json-v1, SHA-256)
        self.assertEqual(effective_inputs_digest(GENS["M_combined"]), KNOWN_COMBINED)


KNOWN_COMBINED = "0x6fcc1c135f9b93cfd8ebabe17d6e8d4341dd9bcd7f9d811100219cb9f7d27129"

if __name__ == "__main__":
    unittest.main()
