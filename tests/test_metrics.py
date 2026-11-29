import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.loader import Record, classify  # noqa: E402
from slidechain_rev.metrics import (  # noqa: E402
    Ineligible, candidate_alignment, cluster_bootstrap, concept_key, equivalence_from_table, item_set,
    jaccard_distance, norm, relative_strata, slide_agreement, triple_key, union_relative_omission,
    validated_equivalence_distance,
)
from slidechain_rev.views import legacy_view, strict_view  # noqa: E402

F = frozenset
M4 = ("A", "B", "C", "D")


class TestNormalization(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(norm("  Computed Tomography. "), "computed tomography")
        self.assertEqual(norm("“Fourier”"), "fourier")
        self.assertEqual(norm("ＣＴ"), "ct")  # NFKC full-width
        self.assertEqual(norm(None), "")
        self.assertEqual(norm("Images", "norm-v1p"), "image")
        # Known over-stripping of the crude plural rule; documented reason norm-v1p is sensitivity-only.
        self.assertEqual(norm("Lens", "norm-v1p"), "len")
        self.assertEqual(norm("analysis", "norm-v1p"), "analysis")
        self.assertEqual(norm("class", "norm-v1p"), "class")

    def test_keys(self):
        self.assertEqual(concept_key({"term": "CT ", "category": "Modality"}), "ct")
        self.assertEqual(concept_key({"term": "CT", "category": "Modality"}, "term+cat"), ("ct", "modality"))
        self.assertIsNone(concept_key({"term": "  "}))
        self.assertEqual(triple_key({"s": "CT", "p": "Depends On", "o": "X-ray"}), ("ct", "depends_on", "x-ray"))
        self.assertEqual(triple_key({"s": "CT", "p": "uses", "o": "X"}, "so"), ("ct", "x"))
        self.assertIsNone(triple_key({"s": "CT", "p": "uses"}))

    def test_item_set_counts(self):
        s, c = item_set([{"term": "CT"}, {"term": "ct"}, {"term": ""}, "junk"], concept_key)
        self.assertEqual(s, F({"ct"}))
        self.assertEqual(c, {"n_items_in": 4, "n_dropped_unusable": 2, "n_within_model_duplicates": 1})


class TestPairwise(unittest.TestCase):
    def test_identical_disjoint_empty(self):
        self.assertEqual(jaccard_distance(F("ab"), F("ab")), 0.0)
        self.assertEqual(jaccard_distance(F("ab"), F("cd")), 1.0)
        self.assertAlmostEqual(jaccard_distance(F("abc"), F("bcd")), 0.5)
        self.assertEqual(jaccard_distance(F(), F()), 0.0)   # both empty: no observed divergence
        self.assertEqual(jaccard_distance(F(), F("a")), 1.0)  # one empty: maximal

    def test_slide_all_identical(self):
        r = slide_agreement({m: F("xy") for m in M4}, M4)
        self.assertEqual((r.n_pairs, r.dispersion, r.union_breadth), (6, 0.0, 2))
        self.assertEqual(r.support_share[4], 1.0)

    def test_slide_disjoint(self):
        r = slide_agreement({"A": F("a"), "B": F("b"), "C": F("c"), "D": F("d")}, M4)
        self.assertEqual(r.dispersion, 1.0)
        self.assertEqual(r.union_breadth, 4)  # breadth != disagreement: same breadth possible with low dispersion
        self.assertEqual(r.support_share[2], 0.0)

    def test_breadth_is_not_disagreement(self):
        wide_agree = slide_agreement({m: F("abcdefgh") for m in M4}, M4)
        narrow_disagree = slide_agreement({"A": F("a"), "B": F("b"), "C": F(), "D": F()}, M4)
        self.assertGreater(wide_agree.union_breadth, narrow_disagree.union_breadth)
        self.assertLess(wide_agree.dispersion, narrow_disagree.dispersion)

    def test_both_empty_reported(self):
        r = slide_agreement({"A": F(), "B": F(), "C": F("x"), "D": F("x")}, M4)
        self.assertEqual(r.n_pairs_both_empty, 1)
        self.assertAlmostEqual(r.dispersion, 4 / 6)                  # AB=0, CD=0, four one-empty pairs=1
        self.assertAlmostEqual(r.dispersion_excl_both_empty, 4 / 5)
        self.assertEqual(r.n_blank, 2)

    def test_all_empty(self):
        r = slide_agreement({m: F() for m in M4}, M4)
        self.assertEqual(r.dispersion, 0.0)
        self.assertIsNone(r.dispersion_excl_both_empty)
        self.assertEqual(r.union_breadth, 0)
        self.assertIsNone(r.support_share[2])

    def test_ineligible_not_empty(self):
        r = slide_agreement({"A": F("x"), "B": Ineligible("parse_null"), "C": F("x")}, M4)
        self.assertEqual(r.n_models_eligible, 2)
        self.assertEqual(r.n_pairs, 1)
        self.assertEqual(r.dispersion, 0.0)
        self.assertEqual(r.ineligible, {"B": "parse_null", "D": "missing_observation"})

    def test_all_ineligible(self):
        r = slide_agreement({m: Ineligible("generation_empty") for m in M4}, M4)
        self.assertIsNone(r.dispersion)
        self.assertIsNone(r.union_breadth)
        self.assertEqual(r.n_pairs, 0)

    def test_synonyms_exact_vs_validated(self):
        a, b = F({"ct", "mri"}), F({"computed tomography", "mri"})
        self.assertAlmostEqual(jaccard_distance(a, b), 2 / 3)   # exact match: synonym counts as disagreement
        eq = equivalence_from_table([("ct", "computed tomography", "equivalent")])
        self.assertEqual(validated_equivalence_distance(a, b, eq), 0.0)
        self.assertEqual(validated_equivalence_distance(F(), F(), eq), 0.0)
        self.assertEqual(validated_equivalence_distance(F({"ct"}), F(), eq), 1.0)

    def test_equivalence_not_transitive_and_one_to_one(self):
        eq = equivalence_from_table([("a", "b", "equivalent"), ("b", "c", "equivalent"), ("a", "z", "not_equivalent")])
        self.assertTrue(eq("b", "a"))
        self.assertFalse(eq("a", "c"))
        self.assertFalse(eq("a", "z"))
        # one-to-one: 'a' may match only one of {b, b2}
        eq2 = equivalence_from_table([("a", "b", "equivalent"), ("a", "b2", "equivalent")])
        self.assertAlmostEqual(validated_equivalence_distance(F({"a"}), F({"b", "b2"}), eq2), 1 - 1 / 2)

    def test_candidate_alignment(self):
        al = candidate_alignment({"fourier transform", "ct"}, {"fourier transforms", "computed tomography", "ct"})
        self.assertIn(("ct", "ct", 1.0), al)
        self.assertTrue(any(x == "fourier transform" and y == "fourier transforms" for x, y, _ in al))
        self.assertFalse(any(y == "computed tomography" for _, y, _ in al))  # lexical aligner cannot see synonyms
        self.assertEqual(len({y for _, y, _ in al}), len(al))


class TestOmission(unittest.TestCase):
    def test_macro_micro_and_undefined(self):
        per = {
            1: {"A": F("ab"), "B": F("abcd")},          # U=4, omitted 2 -> 0.5
            2: {"A": F("a"), "B": F("a")},              # 0.0
            3: {"A": F(), "B": F()},                    # empty union -> undefined
            4: {"A": Ineligible("generation_empty"), "B": F("x")},  # baseline ineligible
        }
        r = union_relative_omission(per, "A", ("A", "B"))
        self.assertEqual((r.n_defined, r.n_union_empty, r.n_baseline_ineligible), (2, 1, 1))
        self.assertAlmostEqual(r.macro, 0.25)
        self.assertAlmostEqual(r.micro, 2 / 5)
        self.assertNotEqual(r.macro, r.micro)

    def test_all_undefined(self):
        r = union_relative_omission({1: {"A": F(), "B": F()}}, "A", ("A", "B"))
        self.assertIsNone(r.macro)
        self.assertIsNone(r.micro)


class TestUncertaintyAndStrata(unittest.TestCase):
    def test_bootstrap_deterministic(self):
        clusters = {i: [float(i)] * 3 for i in range(1, 6)}
        stat = lambda rows: sum(rows) / len(rows) if rows else None  # noqa: E731
        a = cluster_bootstrap(clusters, stat, n_boot=500, seed=1)
        b = cluster_bootstrap(clusters, stat, n_boot=500, seed=1)
        self.assertEqual(a, b)
        self.assertEqual(a["point"], 3.0)
        self.assertLessEqual(a["ci_low"], 3.0)
        self.assertGreaterEqual(a["ci_high"], 3.0)
        self.assertEqual(a["n_clusters"], 5)

    def test_strata_labels_are_relative(self):
        s = relative_strata({"x": 0.1, "y": 0.5, "z": 0.9})
        self.assertEqual(s["x"], "relative_dispersion_stratum_1_of_3")
        self.assertEqual(s["z"], "relative_dispersion_stratum_3_of_3")
        self.assertFalse(any("stable" in v for v in s.values()))


class TestLegacyViews(unittest.TestCase):
    def _rec(self, raw, parsed, task="concepts"):
        status, items, _ = classify({"raw_output": raw, "parsed": parsed}, task)
        return Record(1, 1, "A", task, "p", status, items)

    def test_singleton_parsed_object(self):
        rec = self._rec('{"concepts": [{"term": "a", "category": "x"}, {"term": "b", "category": "x"}',
                        {"term": "b", "category": "x"})
        self.assertEqual(rec.status, "legacy_single_item")
        self.assertEqual(legacy_view(rec, concept_key), F({"b"}))       # naive view keeps 1 of 2
        self.assertEqual(strict_view(rec, concept_key), Ineligible("legacy_single_item"))

    def test_null_and_malformed(self):
        rec = self._rec("prose only", None)
        self.assertEqual(legacy_view(rec, concept_key), F())               # naive: failure -> empty (wrong)
        self.assertEqual(strict_view(rec, concept_key), Ineligible("parse_null"))
        rec = self._rec("", None)
        self.assertEqual(strict_view(rec, concept_key), Ineligible("generation_empty"))
        rec = self._rec("x y z", {"weird": 1})
        self.assertEqual(strict_view(rec, concept_key), Ineligible("unexpected_shape"))

    def test_triple_singleton(self):
        rec = self._rec('{"triples": [{"s":"a","p":"uses","o":"b"}, {"s":"c","p":"bogus","o":"d"}',
                        {"s": "c", "p": "bogus", "o": "d"}, task="triples")
        self.assertEqual(rec.status, "legacy_single_item")
        self.assertEqual(legacy_view(rec, triple_key), F({("c", "bogus", "d")}))  # unfiltered predicate leaks in

    def test_accepted_empty_is_observation(self):
        rec = self._rec('{"concepts": []}', {"concepts": []})
        self.assertEqual(strict_view(rec, concept_key), F())


if __name__ == "__main__":
    unittest.main()
