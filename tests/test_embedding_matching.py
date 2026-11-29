"""Pure rules of scripts/embedding_matching_sensitivity.py (no model needed). Skipped where numpy/scipy are not installed."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
try:
    import numpy as np
    import embedding_matching_sensitivity as E
except ImportError:  # base interpreter without numpy/scipy
    E = None


@unittest.skipIf(E is None, "numpy/scipy not installed in this interpreter")
class EmbeddingMatchingRules(unittest.TestCase):
    def test_canonical_predicate(self):
        self.assertEqual(E.canonical_predicate("uses"), "use")
        self.assertEqual(E.canonical_predicate("depends_on"), E.canonical_predicate("depend_on"))
        self.assertEqual(E.canonical_predicate("is"), E.canonical_predicate("are"))
        self.assertEqual(E.canonical_predicate("has"), "have")
        self.assertEqual(E.canonical_predicate("process"), "process")        # "ss" ending kept
        self.assertNotEqual(E.canonical_predicate("increases"), E.canonical_predicate("decreases"))

    def test_polarity(self):
        self.assertEqual(E.polarity("uses", "x-rays"), "pos")
        self.assertEqual(E.polarity("does_not_use", "x-rays"), "neg")
        self.assertEqual(E.polarity("uses", "no ionizing radiation"), "neg")
        self.assertEqual(E.polarity("doesn't_use", "x"), "neg")
        self.assertEqual(E.polarity("annotates", "nothing"), "pos")          # token match, not substring

    def test_match_count_is_max_cardinality_one_to_one(self):
        # greedy on similarity would take (0,0) and leave 1 match; maximum cardinality takes (0,1) and (1,0)
        adm = np.array([[True, True], [True, False]])
        sim = np.array([[0.99, 0.80], [0.81, 0.0]])
        self.assertEqual(E.match_count(adm, sim), 2)
        self.assertEqual(E.match_count(np.zeros((2, 3), bool), np.zeros((2, 3))), 0)
        self.assertEqual(E.match_count(np.zeros((0, 3), bool), np.zeros((0, 3))), 0)
        # each item used at most once: one row cannot match two columns
        self.assertEqual(E.match_count(np.array([[True, True, True]]), np.array([[0.9, 0.9, 0.9]])), 1)

    def test_distance(self):
        self.assertEqual(E.distance(0, 0, 0), 0.0)
        self.assertEqual(E.distance(3, 0, 0), 1.0)
        self.assertAlmostEqual(E.distance(3, 3, 3), 0.0)
        self.assertAlmostEqual(E.distance(2, 3, 1), 1 - 1 / 4)

    def test_admissible_guards(self):
        S = {"s": np.array([[0.95]]), "o": np.array([[0.95]]), "p": np.array([[0.97]]), "f": np.array([[0.96]]),
             "cp": np.array([[False]]), "pol": np.array([[False]])}
        self.assertTrue(E.admissible("T_emb_so", S, 0.9)[0, 0])
        self.assertTrue(E.admissible("T_emb_full", S, 0.9)[0, 0])
        self.assertFalse(E.admissible("T_pred_strict", S, 0.9)[0, 0])        # predicate differs
        self.assertFalse(E.admissible("T_pred_emb", S, 0.9)[0, 0])           # polarity differs


if __name__ == "__main__":
    unittest.main()
