import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.loader import (  # noqa: E402
    classify, completion_text, discover_slides, iter_records, legacy_items, unexpected_output_files,
)

ECHO = "system\n...STRICT INSTRUCTIONS:\n{\"term\": \"<exact term from slide>\"}\nassistant\n"


class TestLegacyItems(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(legacy_items(None, "concepts"), ("null", []))
        self.assertEqual(legacy_items([], "concepts"), ("container_empty", []))
        self.assertEqual(legacy_items({"concepts": []}, "concepts"), ("container_empty", []))
        item = {"term": "CT", "category": "modality"}
        self.assertEqual(legacy_items({"concepts": [item]}, "concepts"), ("container", [item]))
        self.assertEqual(legacy_items(item, "concepts"), ("single_item", [item]))
        t = {"s": "a", "p": "uses", "o": "b"}
        self.assertEqual(legacy_items(t, "triples"), ("single_item", [t]))
        self.assertEqual(legacy_items(t, "concepts")[0], "unexpected")
        self.assertEqual(legacy_items({"concepts": "x"}, "concepts")[0], "unexpected")


class TestClassify(unittest.TestCase):
    def test_completion_strips_echo(self):
        comp, echoed = completion_text(ECHO + '{"concepts": []}')
        self.assertTrue(echoed)
        self.assertEqual(comp, '{"concepts": []}')
        self.assertEqual(completion_text('{"a":1}'), ('{"a":1}', False))
        idefics = ('System:\nx\nSTRICT INSTRUCTIONS:\n{\n  "concepts": [\n    {"term": "<exact term from slide>"}\n  ],\n'
                   '  "evidence": ["<short supporting phrase from SLIDE_TEXT>"]\n}\n.')
        self.assertEqual(completion_text(idefics), ("\n.", True))
        self.assertEqual(classify({"raw_output": idefics, "parsed": None}, "concepts")[0], "generation_degenerate")
        self.assertEqual(completion_text(""), ("", False))

    def test_statuses(self):
        c = "concepts"
        self.assertEqual(classify({"raw_output": "", "parsed": None}, c)[0], "generation_empty")
        self.assertEqual(classify({"raw_output": None, "parsed": None}, c)[0], "generation_empty")
        self.assertEqual(classify({"raw_output": '{\n! "! "!!!!!!!!!!!!', "parsed": None}, c)[0],
                         "generation_degenerate")
        self.assertEqual(classify({"raw_output": ECHO + '{"term": "<exact term from slide>"}',
                                   "parsed": {"concepts": []}}, c)[0], "template_echo")
        self.assertEqual(classify({"raw_output": "some prose answer", "parsed": None}, c)[0], "parse_null")
        st, items, diag = classify({"raw_output": '{"concepts": [{"term": "a"}, {"term": "b", "category": "x"}',
                                    "parsed": {"term": "b", "category": "x"}}, c)
        self.assertEqual(st, "legacy_single_item")
        self.assertEqual(len(items), 1)
        self.assertFalse(diag["completion_closed"])
        self.assertEqual(diag["raw_item_markers"], 2)
        self.assertEqual(classify({"raw_output": '{"concepts": []}', "parsed": {"concepts": []}}, c)[0],
                         "accepted_empty")
        st, items, diag = classify({"raw_output": '```json\n{"concepts": [{"term": "CT"}]}\n```',
                                    "parsed": {"concepts": [{"term": "CT", "category": "modality"}]}}, c)
        self.assertEqual(st, "ok_nonempty")
        self.assertTrue(diag["completion_closed"])
        self.assertEqual(classify({"raw_output": "x y z", "parsed": 5}, c)[0], "unexpected_shape")


class TestFilesystem(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.tmp.name
        for lec, slides in ((1, (1, 2)), (12, (3,))):  # spaces in paths, non-uniform slide counts
            os.makedirs(os.path.join(r, f"Lecture {lec}", "Images"))
            for s in slides:
                open(os.path.join(r, f"Lecture {lec}", "Images", f"Slide{s}.JPG"), "w").close()
        open(os.path.join(r, "Lecture 1", "Images", ".DS_Store"), "w").close()
        os.makedirs(os.path.join(r, "Lecture X"))
        d = os.path.join(r, "Lecture 1", "Outputs", "M__A", "concepts")
        os.makedirs(d)
        for name, text in (("Slide1.json", json.dumps({"raw_output": '{"concepts": []}', "parsed": {"concepts": []}})),
                           ("Slide2.json", "{not json"), ("Slide99.json", "{}")):
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        self.root = r

    def tearDown(self):
        self.tmp.cleanup()

    def test_discover(self):
        self.assertEqual(discover_slides(self.root), [(1, 1), (1, 2), (12, 3)])

    def test_iter_records(self):
        recs = {(r.lecture, r.slide, r.task): r.status for r in iter_records(self.root, models=("M/A",))}
        self.assertEqual(recs[(1, 1, "concepts")], "accepted_empty")
        self.assertEqual(recs[(1, 2, "concepts")], "invalid_json")
        self.assertEqual(recs[(12, 3, "concepts")], "missing_file")
        self.assertEqual(recs[(1, 1, "triples")], "missing_file")
        self.assertEqual(len(recs), 6)

    def test_stray(self):
        stray = unexpected_output_files(self.root, models=("M/A",))
        self.assertEqual([os.path.basename(p) for p in stray], ["Slide99.json"])


if __name__ == "__main__":
    unittest.main()
