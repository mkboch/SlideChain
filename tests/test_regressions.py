"""Regression tests: every failure class found in the legacy (Nov 2025) outputs, checked against
(a) the legacy-record classifier (loader) and (b) the corrected parser-v2.1 used for regenerated outputs.
Fixtures are synthetic strings shaped like the observed failures (no lecture content)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.loader import classify  # noqa: E402
from slidechain_rev.parser_v2 import parse_answer  # noqa: E402

T = "CT uses X-ray projections and filtered backprojection. MRI measures magnetization."
LEGACY_ECHO = ("system\nYou are...\nSTRICT INSTRUCTIONS:\n{\"concepts\": [{\"term\": \"<exact term from slide>\"}]}\n"
               "\nassistant\n")


class TestIncompleteJson(unittest.TestCase):
    TRUNC = '{"concepts": [{"term": "CT", "category": "modality"}, {"term": "MRI", "category": "modality"}'

    def test_legacy_classifies_single_item_truncation(self):
        st, items, diag = classify({"raw_output": self.TRUNC, "parsed": {"term": "MRI", "category": "modality"}}, "concepts")
        self.assertEqual(st, "legacy_single_item")
        self.assertFalse(diag["completion_closed"])

    def test_v2_never_returns_last_inner_object(self):
        r = parse_answer(self.TRUNC, "concepts", T, hit_token_limit=True)
        self.assertEqual(r["status"], "truncated")
        self.assertEqual(r["n_items_raw"], 0)
        self.assertFalse(r["layers"]["response_complete"])
        self.assertFalse(r["layers"]["json_valid"])

    def test_v2_incomplete_without_limit_is_invalid_json(self):
        self.assertEqual(parse_answer(self.TRUNC, "concepts", T, hit_token_limit=False)["status"], "invalid_json")


class TestSingleObject(unittest.TestCase):
    def test_bare_item_is_schema_invalid(self):
        r = parse_answer('{"term": "CT", "category": "modality"}', "concepts", T, False)
        self.assertEqual(r["status"], "schema_invalid")
        self.assertTrue(r["layers"]["json_valid"])
        self.assertFalse(r["layers"]["schema_valid"])

    def test_bare_triple_is_schema_invalid(self):
        self.assertEqual(parse_answer('{"s": "CT", "p": "uses", "o": "X-ray"}', "triples", T, False)["status"], "schema_invalid")


class TestPromptEcho(unittest.TestCase):
    def test_legacy_echo_detected_and_stripped(self):
        st, _, diag = classify({"raw_output": LEGACY_ECHO + '{"concepts": []}', "parsed": {"concepts": []}}, "concepts")
        self.assertTrue(diag["prompt_echoed"])
        self.assertEqual(st, "accepted_empty")

    def test_v2_answer_containing_echo_is_not_parsed(self):
        # parser-v2 receives generated tokens only; if a model itself re-emits prompt text, it is invalid, not searched.
        r = parse_answer(LEGACY_ECHO + '{"concepts": []}', "concepts", T, False)
        self.assertEqual(r["status"], "invalid_json")


class TestRepetition(unittest.TestCase):
    def test_loop_to_limit_is_truncated(self):
        item = '{"term": "CT", "category": "modality"}, '
        r = parse_answer('{"concepts": [' + item * 40, "concepts", T, hit_token_limit=True)
        self.assertEqual(r["status"], "truncated")

    def test_complete_with_duplicates_flagged_and_cap(self):
        items = ",".join(['{"term": "CT", "category": "modality"}'] * 12 + ['{"term": "MRI", "category": "modality"}'] * 5)
        r = parse_answer('{"concepts": [' + items + "]}", "concepts", T, False)
        self.assertEqual(r["status"], "ok_nonempty")
        self.assertEqual(r["n_duplicate_items"], 15)
        self.assertTrue(r["exceeds_item_cap"])


class TestMissingFields(unittest.TestCase):
    def test_missing_fields_items_flagged_not_dropped_silently(self):
        r = parse_answer('{"triples": [{"s": "CT", "p": "uses"}, {"s": "CT", "p": "uses", "o": "X-ray projections"}]}',
                         "triples", T, False)
        self.assertEqual((r["n_items_raw"], r["n_items_schema_valid"]), (2, 1))
        self.assertEqual(r["items"][0]["reason"], "missing_spo")
        r = parse_answer('{"concepts": [{"category": "modality"}]}', "concepts", T, False)
        self.assertEqual(r["n_items_schema_valid"], 0)


class TestTemplateEcho(unittest.TestCase):
    def test_copied_template_items_are_flagged(self):
        tpl = ('{"triples": [{"s": "<verbatim subject>", "p": "uses|via|represents|depends_on|measures|produces|reconstructs_with",'
               ' "o": "<verbatim object>", "modalities": ["text", "image"], "confidence": 0.0, "evidence": "<short quote>"}]}')
        r = parse_answer(tpl, "triples", T, False)
        self.assertEqual(r["n_predicate_violations"], 1)
        self.assertEqual(r["n_ungrounded"], 1)
        self.assertEqual(r["layers"]["n_items_permitted_type"], 0)
        dots = parse_answer('{"concepts": [{"term": "...", "category": "..."}]}', "concepts", T, False)
        self.assertEqual(dots["n_items_schema_valid"], 0)   # '...' normalises to empty -> missing_term


class TestFilteredTriples(unittest.TestCase):
    def test_legacy_filter_removed_all_is_distinguished(self):
        raw = '{"triples": [{"s": "CT", "p": "detects", "o": "spins"}]}'
        st, _, diag = classify({"raw_output": raw, "parsed": {"triples": []}}, "triples")
        self.assertEqual(st, "accepted_empty")
        self.assertEqual(diag["raw_item_markers"], 1)   # filter_removed_all, not model_emitted_none

    def test_v2_keeps_and_flags_what_legacy_filtered(self):
        r = parse_answer('{"triples": [{"s": "CT", "p": "detects", "o": "spins", "modalities": ["text"], "confidence": 0.5}]}',
                         "triples", T, False)
        self.assertEqual(r["n_items_schema_valid"], 1)
        self.assertEqual(r["n_predicate_violations"], 1)
        self.assertEqual(r["layers"]["n_items_permitted_type"], 0)
        self.assertEqual(r["layers"]["semantic_correctness"], "not_assessed")


class TestEmptyIsNotFailure(unittest.TestCase):
    def test_empty_extraction_vs_failed_generation(self):
        ok = parse_answer('{"triples": []}', "triples", T, False)
        bad = parse_answer("", "triples", T, False)
        self.assertEqual(ok["status"], "ok_empty")
        self.assertTrue(ok["layers"]["schema_valid"])
        self.assertEqual(bad["status"], "empty_answer")
        self.assertFalse(bad["layers"]["schema_valid"])


if __name__ == "__main__":
    unittest.main()
