import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.parser_v2 import parse_answer, strip_known_wrappers  # noqa: E402

T = "Computed tomography (CT) uses X-ray projections. MRI measures magnetization."


class TestParserV2(unittest.TestCase):
    def test_wrappers(self):
        self.assertEqual(strip_known_wrappers('```json\n{"a": 1}\n```'), ('{"a": 1}', ["code_fence"]))
        self.assertEqual(strip_known_wrappers('  {"a": 1} '), ('{"a": 1}', []))

    def test_ok_concepts_with_flags(self):
        r = parse_answer('{"concepts": [{"term": "CT", "category": "modality", "modalities": ["text"]},'
                         '{"term": "PET", "category": "modality", "modalities": ["image"]},'
                         '{"term": "MRI", "category": "magic", "modalities": ["text"]}]}', "concepts", T, False)
        self.assertEqual(r["status"], "ok_nonempty")
        self.assertEqual((r["n_items_raw"], r["n_items_schema_valid"]), (3, 3))
        self.assertEqual(r["n_ungrounded"], 1)          # PET not in transcript: flagged, not removed
        self.assertEqual(r["n_category_violations"], 1)  # 'magic' flagged, not removed
        self.assertEqual(r["n_evidence_not_in_transcript"], 3)  # no evidence field given

    def test_ok_empty_is_not_failure(self):
        r = parse_answer('{"concepts": []}', "concepts", T, False)
        self.assertEqual(r["status"], "ok_empty")

    def test_empty_answer(self):
        self.assertEqual(parse_answer("   ", "concepts", T, False)["status"], "empty_answer")
        self.assertEqual(parse_answer(None, "concepts", T, False)["status"], "empty_answer")

    def test_truncated_not_reconstructed(self):
        txt = '{"concepts": [{"term": "CT", "category": "modality"}, {"term": "MRI", "categ'
        r = parse_answer(txt, "concepts", T, hit_token_limit=True)
        self.assertEqual(r["status"], "truncated")
        self.assertEqual(r["items"], [])   # no partial item recovery
        r = parse_answer(txt, "concepts", T, hit_token_limit=False)
        self.assertEqual(r["status"], "invalid_json")

    def test_last_inner_object_not_taken(self):
        # the legacy defect: an answer ending in an inner '}' must not yield a single item
        r = parse_answer('{"concepts": [{"term": "CT", "category": "modality"}', "concepts", T, True)
        self.assertEqual(r["status"], "truncated")
        self.assertEqual(r["n_items_raw"], 0)

    def test_prose_wrapper_is_invalid(self):
        r = parse_answer('Here is the JSON: {"concepts": []}', "concepts", T, False)
        self.assertEqual(r["status"], "invalid_json")

    def test_schema_invalid(self):
        self.assertEqual(parse_answer('{"term": "CT", "category": "modality"}', "concepts", T, False)["status"],
                         "schema_invalid")
        self.assertEqual(parse_answer('[{"term": "CT"}]', "concepts", T, False)["status"], "schema_invalid")

    def test_triples_flags(self):
        r = parse_answer('{"triples": [{"s": "CT", "p": "uses", "o": "X-ray projections", "modalities": ["text"],'
                         ' "confidence": 0.9, "evidence": "uses X-ray projections"},'
                         '{"s": "MRI", "p": "detects", "o": "spins", "modalities": ["text"], "confidence": 2},'
                         '{"s": "MRI", "p": "uses"}]}', "triples", T, False)
        self.assertEqual(r["status"], "ok_nonempty")
        self.assertEqual((r["n_items_raw"], r["n_items_schema_valid"]), (3, 2))
        self.assertEqual(r["n_predicate_violations"], 1)
        self.assertEqual(r["n_ungrounded"], 1)          # 'spins' not in transcript
        self.assertEqual(r["n_confidence_invalid"], 1)
        self.assertTrue(r["items"][0]["evidence_in_transcript"])
        self.assertEqual(r["n_evidence_not_in_transcript"], 1)
        self.assertEqual(r["items"][2], {"schema_valid": False, "reason": "missing_spo"})


if __name__ == "__main__":
    unittest.main()
