"""Tests use SYNTHETIC FIXTURES ONLY, written to temporary directories. No human evaluation exists; nothing here is or represents
participant data, and no fixture is saved in the repository."""
import csv
import io
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
from slidechain_rev import human_eval as H  # noqa: E402
import human_eval_four_rater as W  # noqa: E402
import validate_human_eval_returns as V  # noqa: E402


def synthetic_template():
    rows = []
    blank = dict.fromkeys(H.COLUMNS, "")
    for lec, sl in ((1, 2), (2, 5), (3, 7)):
        sk = f"L{lec}_S{sl}"
        rows += [{**blank, "row_id": f"{sk}_A_C{i:02d}", "row_type": "A_concept", "slide_key": sk, "handbook_version": "handbook-v0.2",
                  "content_status": H.NA} for i in (1, 2)]
        rows.append({**blank, "row_id": f"{sk}_A_R01", "row_type": "A_relation", "slide_key": sk, "handbook_version": "handbook-v0.2", "content_status": H.NA})
        for i in range(1, 5):
            rows.append({**blank, "row_id": f"{sk}_C{i:03d}", "item_id": f"{sk}_C{i:03d}", "row_type": "B_concept", "slide_key": sk,
                         "handbook_version": "handbook-v0.2", "content_status": H.WITHHELD})
            rows.append({**blank, "row_id": f"{sk}_T{i:03d}", "item_id": f"{sk}_T{i:03d}", "row_type": "B_triple", "slide_key": sk,
                         "handbook_version": "handbook-v0.2", "content_status": H.WITHHELD})
        rows.append({**blank, "row_id": f"{sk}_PC01", "row_type": "C_concept_pair", "slide_key": sk, "item_a_id": f"{sk}_C001",
                     "item_b_id": f"{sk}_C002", "handbook_version": "handbook-v0.2", "content_status": H.WITHHELD})
    return rows


def fill(rows, pid, variant=0):
    """Deterministic synthetic labels. variant != 0 flips some labels so that raters disagree."""
    out = []
    for n, r in enumerate(rows):
        r = {**r, "participant_id": pid}
        rt = r["row_type"]
        flip = variant and n % (3 + variant) == 0
        if rt == "A_concept" and r["row_id"].endswith("C01"):
            r.update(ref_item="synthetic concept " + r["slide_key"], support="both")
        elif rt == "B_concept":
            r.update(categories_correct="none", relevance="key", correct="no" if flip else "yes", support="transcript")
        elif rt == "B_triple":
            r.update(subject_ok="yes", object_ok="yes", predicate_ok="yes", direction_ok="no" if flip else "yes", relation="supported", support="both")
        elif rt.startswith("C_"):
            r["verdict"] = "unrelated" if flip else "equivalent"
        out.append(r)
    return out


def write(path, rows, bom=False, crlf=False):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=H.COLUMNS, lineterminator="\r\n" if crlf else "\n")
    w.writeheader()
    w.writerows(rows)
    open(path, "w", encoding="utf-8-sig" if bom else "utf-8", newline="").write(buf.getvalue())


class TestValidator(unittest.TestCase):
    def setUp(self):
        self.t = synthetic_template()

    def check(self, rows, pid="P01"):
        return H.validate_rows(H.COLUMNS, rows, self.t, pid)

    def test_blank_template_valid_incomplete(self):
        r = self.check([{**x, "participant_id": "P01"} for x in self.t])
        self.assertTrue(r["ok"])
        self.assertFalse(r["complete"])

    def test_complete_file(self):
        self.assertTrue(self.check(fill(self.t, "P01"))["complete"])

    def test_errors(self):
        good = fill(self.t, "P01")
        cases = {
            "bad value": lambda rs: rs[10].update(relevance="central") if rs[10]["row_type"] == "B_concept" else None,
            "wrong participant": lambda rs: rs[5].update(participant_id="P02"),
            "non-editable column": lambda rs: [r.update(verdict="equivalent") for r in rs if r["row_type"] == "B_triple"][:1],
            "partial A slot": lambda rs: [r.update(ref_item="x", support="") for r in rs if r["row_type"] == "A_concept"][:1],
            "other without notes": lambda rs: [r.update(ref_s="a", ref_p="other", ref_o="b", support="image") for r in rs if r["row_type"] == "A_relation"][:1],
        }
        for name, mutate in cases.items():
            rs = [dict(r) for r in good]
            if name == "bad value":
                next(r for r in rs if r["row_type"] == "B_concept").update(relevance="central")
            else:
                mutate(rs)
            self.assertFalse(self.check(rs)["ok"], name)

    def test_row_ids(self):
        good = fill(self.t, "P01")
        self.assertFalse(self.check(good[:-1])["ok"])                       # missing row
        self.assertFalse(self.check(good + [good[-1]])["ok"])               # duplicate
        r = self.check(list(reversed(good)))                                # reordered: warning only
        self.assertTrue(r["ok"] and r["complete"])
        self.assertTrue(any(w["check"] == "row_order" for w in r["warnings"]))

    def test_missing_judgement_is_valid_but_incomplete(self):
        rs = fill(self.t, "P01")
        next(r for r in rs if r["row_type"] == "B_triple")["relation"] = ""
        r = self.check(rs)
        self.assertTrue(r["ok"])
        self.assertFalse(r["complete"])

    def test_categories_subset_when_released(self):
        rs = fill(self.t, "P01")
        c = next(r for r in rs if r["row_type"] == "B_concept")
        c["categories_correct"] = "physics"
        released = {c["row_id"]: {"categories_proposed": "modality|algorithm"}}
        self.assertFalse(H.validate_rows(H.COLUMNS, rs, self.t, "P01", released)["ok"])
        c["categories_correct"] = "algorithm"
        self.assertTrue(H.validate_rows(H.COLUMNS, rs, self.t, "P01", released)["ok"])

    def test_files_bom_crlf_and_copy_check(self):
        d = tempfile.mkdtemp()
        try:
            for i, pid in enumerate(H.PARTICIPANTS, 1):
                write(os.path.join(d, f"output{i}.csv"), fill(self.t, pid, variant=i), bom=(i == 1), crlf=(i == 2))
            rep = V.validate(sorted(os.path.join(d, f) for f in os.listdir(d)), self.t)
            self.assertTrue(rep["ok"] and rep["complete"] and rep["cross_file"]["row_id_sets_identical"])
            write(os.path.join(d, "output2.csv"), fill(self.t, "P02", variant=1))      # same labels as P01
            rep = V.validate(sorted(os.path.join(d, f) for f in os.listdir(d)), self.t)
            self.assertEqual(rep["cross_file"]["identical_label_columns"], [("P01", "P02")])   # flagged for review
            self.assertTrue(rep["ok"])                                                         # a warning, not an error
            shutil.copy(os.path.join(d, "output1.csv"), os.path.join(d, "results.csv"))
            rep = V.validate([os.path.join(d, "results.csv")], self.t)
            self.assertFalse(rep["ok"])                                                 # wrong file name
        finally:
            shutil.rmtree(d)


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.saved = {k: getattr(W, k) for k in ("TEMPLATE", "RECEIVED", "MANIFEST", "WORK", "RESULTS")}
        W.TEMPLATE = os.path.join(self.d, "row_manifest.csv")
        W.RECEIVED, W.WORK, W.RESULTS = (os.path.join(self.d, x) for x in ("received", "work", "results"))
        W.MANIFEST = os.path.join(self.d, "MANIFEST.tsv")
        os.makedirs(W.RESULTS)
        open(W.MANIFEST, "w").write("sha256\tfile\tannotator_id\treceived_utc\n")
        self.t = synthetic_template()
        write(W.TEMPLATE, self.t)
        self.src = os.path.join(self.d, "returned")
        os.makedirs(self.src)

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(W, k, v)
        for root, _, files in os.walk(self.d):
            for f in files:
                os.chmod(os.path.join(root, f), 0o644)
        shutil.rmtree(self.d)

    def run_all(self, variants):
        for i, (pid, v) in enumerate(zip(H.PARTICIPANTS, variants), 1):
            write(os.path.join(self.src, f"output{i}.csv"), fill(self.t, pid, variant=v))
        W.receive(self.src)
        W.agreement(200)
        return W.json.load(open(os.path.join(W.RESULTS, "agreement.json")))

    def test_perfect_agreement_and_order_rules(self):
        with self.assertRaises(SystemExit):
            W.adjudication_sheet()                                            # before agreement
        ag = self.run_all([0, 0, 0, 0])
        self.assertEqual(ag["fields"]["B_triple.direction_ok"]["n_units_all_four_usable"], 12)
        self.assertEqual(ag["fields"]["B_concept.correct"]["all_four_identical_share"], 1.0)
        with self.assertRaises(SystemExit):
            W.receive(self.src)                                               # received only once
        W.adjudication_sheet()
        s = W.json.load(open(os.path.join(W.RESULTS, "adjudication_sheets.json")))
        self.assertEqual(s["fields_to_adjudicate"], 0)
        with self.assertRaises(SystemExit):
            W.merge()                                                         # reference union sheet not yet adjudicated
        ref = os.path.join(W.WORK, "reference_union_sheet.csv")
        rh, rr = H.read_csv(ref)
        for r in rr:
            r.update(keep="yes", ref_group="G1")
        W.write_csv(ref, rr, rh)
        W.merge()
        with self.assertRaises(SystemExit):
            W.agreement(10)                                                   # agreement after adjudication is refused

    def test_disagreement_adjudication_rules(self):
        ag = self.run_all([0, 1, 2, 3])
        a = ag["fields"]["B_concept.correct"]["alpha"]
        self.assertIsNotNone(a)
        self.assertLess(a, 1.0)
        W.adjudication_sheet()
        sheet = os.path.join(W.WORK, "adjudication_sheet.csv")
        hdr, rows = H.read_csv(sheet)
        self.assertGreater(len(rows), 0)
        self.assertFalse(any(p in open(sheet).read() for p in H.PARTICIPANTS))   # no participant identity on the sheet
        for r in rows:                                                           # synthetic adjudicator: wrong code on purpose
            r.update(final_label="no" if r["field"] == "correct" else "yes", rationale_code="majority_upheld")
        W.write_csv(sheet, rows, hdr)
        ref = os.path.join(W.WORK, "reference_union_sheet.csv")
        rh, rr = H.read_csv(ref)
        for r in rr:
            r.update(keep="yes", ref_group="G1")
        W.write_csv(ref, rr, rh)
        with self.assertRaises(SystemExit):
            W.merge()                                                            # 'no' is not the plurality for 'correct'
        for r in rows:
            labels = [r[f"label_R{i}"] for i in range(1, 5)]
            p = W.plurality(labels)
            r.update(final_label=p or "", rationale_code="majority_upheld" if p else "unresolved")
        W.write_csv(sheet, rows, hdr)
        W.merge()
        m = W.json.load(open(os.path.join(W.RESULTS, "merge.json")))
        self.assertEqual(m["reference_items"], 3)                                # one group per slide


if __name__ == "__main__":
    unittest.main()
