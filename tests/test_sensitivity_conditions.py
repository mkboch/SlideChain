"""Pre-registered sensitivity conditions (scripts/run_sensitivity.py): isolated from the primary protocol and run root."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import run_sensitivity as RS  # noqa: E402


class TestConditions(unittest.TestCase):
    def test_replay_has_no_overrides(self):
        self.assertTrue(all(v == {} for v in RS.CONDITIONS["replay"].values()))
        self.assertEqual(len(RS.CONDITIONS["replay"]), 4)

    def test_b1_reuses_native_qwen(self):
        self.assertNotIn(RS.QWEN2, RS.CONDITIONS["B1_matched_medium"])
        self.assertNotIn(RS.QWEN3, RS.CONDITIONS["B1_matched_medium"])

    def test_sampling_conditions_change_only_sampling_and_seed(self):
        for s in (1, 2, 3):
            for ov in RS.CONDITIONS[f"sample_T07_seed{s}"].values():
                self.assertEqual(set(ov), {"sampling", "seed"})
                self.assertEqual(ov["seed"], s)

    def test_paraphrase_keeps_output_schema_and_lists(self):
        a = json.load(open(os.path.join(HERE, "..", "configs", "prompt_spec_v1_1.json")))
        b = json.load(open(os.path.join(HERE, "..", "configs", "prompt_spec_v1_1p.json")))
        for t in ("concepts", "triples"):
            self.assertNotEqual(a["tasks"][t], b["tasks"][t])
            self.assertEqual(a["tasks"][t].split("Return only this JSON object")[1], b["tasks"][t].split("Return only this JSON object")[1])
            for marker in ("category\" must be exactly one of", "\"p\" must be exactly one of these seven strings", "<<SLIDE_TEXT>>"):
                self.assertEqual(marker in a["tasks"][t], marker in b["tasks"][t])

    def test_wrapper_never_targets_primary_roots(self):
        src = open(os.path.join(HERE, "..", "scripts", "run_sensitivity.py")).read()
        self.assertIn('exp = f"sens_v1/', src)
        self.assertNotIn("prod_v2", src)
        self.assertNotIn("qual_L18", src)


if __name__ == "__main__":
    unittest.main()
