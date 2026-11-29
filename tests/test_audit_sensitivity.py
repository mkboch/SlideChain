"""scripts/audit_sensitivity.py: a clean completed sampling run passes; answer tampering, a changed condition file, a missing record and an
undeclared open start are each detected; the frozen primary check passes."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RUN = os.path.join(ROOT, "results/runs/sens_v1/sample_T07_seed1/sampling_subset")
SCRIPT = os.path.join(ROOT, "scripts/audit_sensitivity.py")
M = "llava-hf__llava-onevision-qwen2-7b-ov-hf"


@unittest.skipUnless(os.path.isdir(os.path.join(RUN, "generations", M)), "LLaVA seed-1 sensitivity run not present")
class TestAuditSensitivity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sens = os.path.join(self.tmp, "sens_v1")
        self.run = os.path.join(self.sens, "sample_T07_seed1", "sampling_subset")
        os.makedirs(os.path.join(self.run, "generations"))
        os.makedirs(os.path.join(self.run, "ledger"))
        shutil.copytree(os.path.join(RUN, "generations", M), os.path.join(self.run, "generations", M))
        shutil.copy(os.path.join(RUN, "ledger", M + ".jsonl"), os.path.join(self.run, "ledger"))
        shutil.copy(os.path.join(RUN, f"sens_condition_{M}.json"), self.run)
        self.gen = os.path.join(self.run, "generations", M)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def unit(self):
        out = os.path.join(self.tmp, "a.json")
        subprocess.run([sys.executable, "-I", SCRIPT, self.sens, out], capture_output=True, text=True)
        rep = json.load(open(out))
        self.assertTrue(rep["frozen_primary"]["ok"])
        (u,) = rep["units"]
        return u

    def first(self):
        return os.path.join(self.gen, sorted(os.listdir(self.gen))[0])

    def test_clean_run_passes(self):
        u = self.unit()
        self.assertEqual((u["records"], u["expected"], u["status"], u["n_problems"]), (46, 46, "complete", 0))
        self.assertEqual(u["applied"]["records_checked"], 46)

    def test_tampered_answer_detected(self):
        p = self.first()
        r = json.load(open(p))
        r["answer_text"] += " "
        json.dump(r, open(p, "w"))
        self.assertTrue(any(k.startswith("generation: answer_sha256") for k in self.unit()["problems"]))

    def test_changed_condition_detected(self):
        p = os.path.join(self.run, f"sens_condition_{M}.json")
        c = json.load(open(p))
        c["overrides"]["sampling"]["temperature"] = 1.0
        json.dump(c, open(p, "w"))
        self.assertIn("condition: file missing or overrides != pre-registered", self.unit()["problems"])

    def test_missing_record_and_open_start_detected(self):
        p = self.first()
        job = os.path.basename(p)[:-5]
        os.remove(p)
        with open(os.path.join(self.run, "ledger", M + ".jsonl")) as f:
            evs = [json.loads(line) for line in f]
        with open(os.path.join(self.run, "ledger", M + ".jsonl"), "w") as f:
            for e in evs:
                if not (e["job"] == job and e["event"] == "end"):
                    f.write(json.dumps(e) + "\n")
        u = self.unit()
        self.assertEqual((u["records"], u["status"]), (45, "incomplete"))
        self.assertIn(f"ledger: {job}: 0 closing events", u["problems"])
        self.assertIn("complete: 45/46 records and not declared deferred", u["problems"])


if __name__ == "__main__":
    unittest.main()
