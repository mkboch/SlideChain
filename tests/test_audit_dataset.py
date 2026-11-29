"""scripts/audit_dataset.py: clean qualified run passes; tampering, a missing record and a duplicate are each detected."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RUN = os.path.join(ROOT, "results/runs/qual_L18_v1_1")
SCRIPT = os.path.join(ROOT, "scripts/audit_dataset.py")


def audit(runs, out):
    rc = subprocess.run([sys.executable, "-I", SCRIPT, "--partial", "--runs", *runs, "--out", out], capture_output=True, text=True).returncode
    return rc, json.load(open(os.path.join(out, "dataset_audit.json")))


@unittest.skipUnless(os.path.isdir(os.path.join(RUN, "generations")), "qualified L18 generation records not present (gitignored primary data)")
class TestAuditDataset(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.run = os.path.join(self.tmp, "run")
        shutil.copytree(RUN, self.run)
        for d, _, fs in os.walk(self.run):  # the frozen source is read-only; the scratch copy must be writable
            os.chmod(d, 0o755)
            for f in fs:
                os.chmod(os.path.join(d, f), 0o644)
        self.gen = os.path.join(self.run, "generations", "Qwen__Qwen2-VL-7B-Instruct")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_clean_run_passes(self):
        rc, rep = audit([self.run], os.path.join(self.tmp, "o"))
        self.assertEqual(rc, 0)
        self.assertEqual((rep["n_records"], rep["problems"], rep["n_duplicates"]), (440, {}, 0))
        self.assertTrue(rep["config_digest_matches_frozen"])

    def test_tampered_answer_detected(self):
        p = os.path.join(self.gen, "L18_S10_concepts.json")
        r = json.load(open(p))
        r["answer_text"] += " "
        json.dump(r, open(p, "w"))
        rc, rep = audit([self.run], os.path.join(self.tmp, "o"))
        self.assertEqual(rc, 1)
        self.assertIn("generation: answer_sha256", rep["problems"])

    def test_tampered_parse_detected(self):
        p = os.path.join(self.gen, "L18_S10_triples.json")
        r = json.load(open(p))
        r["parse"]["status"] = "ok_empty"
        r["parse"]["items"] = []
        json.dump(r, open(p, "w"))
        rc, rep = audit([self.run], os.path.join(self.tmp, "o"))
        self.assertEqual(rc, 1)
        self.assertIn("parse: frozen parser re-run differs from stored parse", rep["problems"])

    def test_missing_and_duplicate_detected(self):
        os.remove(os.path.join(self.gen, "L18_S10_concepts.json"))
        dup = os.path.join(self.tmp, "dup")
        os.makedirs(os.path.join(dup, "generations", "Qwen__Qwen2-VL-7B-Instruct"))
        shutil.copy(os.path.join(self.gen, "L18_S11_concepts.json"), os.path.join(dup, "generations", "Qwen__Qwen2-VL-7B-Instruct"))
        rc, rep = audit([self.run, dup], os.path.join(self.tmp, "o"))
        self.assertEqual(rc, 1)
        self.assertEqual(rep["n_duplicates"], 1)
        self.assertEqual(rep["n_missing_by_lecture"].get("18"), 1)


if __name__ == "__main__":
    unittest.main()
