"""Tests use SYNTHETIC FIXTURES ONLY. No human annotation exists; nothing here is or represents expert data."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.annotation_analysis import (  # noqa: E402
    clustered_ci, cohen_kappa, concept_positive, f1, krippendorff_alpha_nominal, per_model, precision, recall_against_reference,
    support_summary, triple_positive,
)
from slidechain_rev.metrics import equivalence_from_table  # noqa: E402


class TestAgreement(unittest.TestCase):
    def test_kappa_perfect_and_chance(self):
        self.assertEqual(cohen_kappa(["y", "n", "y", "n"], ["y", "n", "y", "n"])["kappa"], 1.0)
        r = cohen_kappa(["y", "y", "n", "n"], ["y", "n", "y", "n"])
        self.assertAlmostEqual(r["kappa"], 0.0)
        self.assertEqual(r["percent_agreement"], 0.5)

    def test_kappa_known_value(self):
        # Textbook 2x2: a=20 yes/yes, b=5, c=10, d=15 -> po=0.7, pe=0.5 -> kappa=0.4
        a = ["y"] * 25 + ["n"] * 25
        b = ["y"] * 20 + ["n"] * 5 + ["y"] * 10 + ["n"] * 15
        self.assertAlmostEqual(cohen_kappa(a, b)["kappa"], 0.4)

    def test_kappa_excludes_unsure(self):
        r = cohen_kappa(["y", "unsure", "n"], ["y", "y", "n"])
        self.assertEqual((r["n_used"], r["n_excluded"]), (2, 1))

    def test_alpha(self):
        self.assertEqual(krippendorff_alpha_nominal({1: ["a", "a"], 2: ["b", "b"], 3: ["a", "a"]})["alpha"], 1.0)
        # Krippendorff (2011) nominal example subset: disagreement lowers alpha below 1
        r = krippendorff_alpha_nominal({1: ["a", "b"], 2: ["a", "a"], 3: ["b", "b"], 4: ["a", None, "a"]})
        self.assertLess(r["alpha"], 1.0)
        self.assertIsNone(krippendorff_alpha_nominal({1: ["a"]})["alpha"])

    def test_alpha_published_example(self):
        # Krippendorff (2011), "Computing Krippendorff's alpha-reliability", 4 coders x 12 units with missing values: nominal alpha = 0.743
        N = None
        coders = [[1, 2, 3, 3, 2, 1, 4, 1, 2, N, N, N], [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, N, 3],
                  [N, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, N], [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, N]]
        units = {i: [c[i] for c in coders] for i in range(12)}
        self.assertAlmostEqual(krippendorff_alpha_nominal(units)["alpha"], 0.743, places=3)


class TestPRF(unittest.TestCase):
    def test_precision_unsure(self):
        js = [{"v": True}, {"v": False}, {"v": None}, {"v": True}]
        r = precision(js, lambda j: j["v"])
        self.assertAlmostEqual(r["precision"], 2 / 3)
        self.assertEqual(r["precision_unsure_as_negative"], 0.5)
        self.assertEqual(r["n_unsure"], 1)

    def test_recall_exact_vs_validated(self):
        ref = {"computed tomography", "attenuation"}
        model = {"CT", "Attenuation"}
        eq = equivalence_from_table([("ct", "computed tomography", "equivalent")])
        r = recall_against_reference(model, ref, eq)
        self.assertEqual(r["recall_exact"], 0.5)
        self.assertEqual(r["recall_validated"], 1.0)
        self.assertIsNone(recall_against_reference(model, ref)["recall_validated"])
        self.assertIsNone(recall_against_reference(model, set())["recall_exact"])

    def test_f1(self):
        self.assertAlmostEqual(f1(0.5, 1.0), 2 / 3)
        self.assertIsNone(f1(None, 1.0))
        self.assertIsNone(f1(0.0, 0.0))

    def test_clustered_ci(self):
        rows = {L: [{"tp": L % 2, "n": 1}] * 4 for L in range(1, 11)}
        r = clustered_ci(rows, lambda x: x["tp"], lambda x: x["n"], n_boot=300, seed=3)
        self.assertAlmostEqual(r["point"], 0.5)
        self.assertEqual(r["n_clusters"], 10)



class TestSchemaV02(unittest.TestCase):
    """Synthetic rows only."""
    def test_concept_positive(self):
        ok = {"correct": "yes", "relevance": "key", "support": "image"}
        self.assertTrue(concept_positive(ok))
        self.assertFalse(concept_positive({**ok, "support": "none"}))      # hallucinated
        self.assertFalse(concept_positive({**ok, "relevance": "irrelevant"}))
        self.assertIsNone(concept_positive({**ok, "correct": "unsure"}))

    def test_triple_positive_requires_direction(self):
        ok = {"subject_ok": "yes", "object_ok": "yes", "predicate_ok": "yes", "direction_ok": "yes", "relation": "supported"}
        self.assertTrue(triple_positive(ok))
        self.assertFalse(triple_positive({**ok, "direction_ok": "no"}))    # reversed relation
        self.assertFalse(triple_positive({**ok, "relation": "contradicted"}))
        self.assertIsNone(triple_positive({**ok, "relation": ""}))

    def test_support_summary_and_unsealing(self):
        rows = [{"item_id": "a", "support": "transcript"}, {"item_id": "b", "support": "image"}, {"item_id": "c", "support": "none"},
                {"item_id": "d", "support": "unsure"}]
        s = support_summary(rows)
        self.assertAlmostEqual(s["groundedness"], 2 / 3)
        self.assertAlmostEqual(s["unsupported_rate"], 1 / 3)
        self.assertEqual(s["n_unsure_or_blank"], 1)
        pm = per_model(rows, {"a": ["M1", "M2"], "c": ["M2"]})
        self.assertEqual([r["item_id"] for r in pm["M2"]], ["a", "c"])
        self.assertEqual(len(pm["M1"]), 1)

if __name__ == "__main__":
    unittest.main()
