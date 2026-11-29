"""analyze_corpus.py on a synthetic 1-lecture run: failures are ineligible (never empty sets), valid empty extractions are eligible,
denominators are preserved, and duplicate records across runs are refused."""
import csv
import json
import os
import subprocess
import sys
import shutil
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "analyze_corpus.py")
MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]


def concept(term):
    return {"schema_valid": True, "term": term, "category": "physics", "category_allowed": True, "grounded_in_transcript": True}


def triple(s, p, o):
    return {"schema_valid": True, "s": s, "p": p, "o": o, "predicate_allowed": p == "uses",
            "s_grounded_in_transcript": True, "o_grounded_in_transcript": True}


def write(run, model, slide, task, status, items):
    g = os.path.join(run, "generations", model.replace("/", "__"))
    os.makedirs(g, exist_ok=True)
    gen = "hit_token_limit" if status == "truncated" else "completed_eos"
    rec = {"model": model, "lecture": 1, "slide": slide, "task": task, "attempt_number": 1, "generation_status": gen,
           "parse": {"parser_version": "parser-v2.1.0", "status": status, "items": items, "n_items_raw": len(items),
                     "layers": {"json_valid": status.startswith("ok"), "schema_valid": status.startswith("ok"),
                                "n_items_schema_valid": len(items), "n_items_permitted_type": len(items), "n_items_transcript_grounded": len(items)}}}
    json.dump(rec, open(os.path.join(g, f"L1_S{slide}_{task}.json"), "w"))


class TestAnalyzeCorpus(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.run = os.path.join(self.d, "run")
        self.cfg = os.path.join(self.d, "cfg.json")
        json.dump({"slides_per_lecture": {"1": 1}}, open(self.cfg, "w"))
        for m in MODELS:
            write(self.run, m, 1, "triples", "ok_nonempty", [triple("a", "uses", "b")])
        write(self.run, MODELS[0], 1, "concepts", "ok_nonempty", [concept("mri"), concept("mri")])
        write(self.run, MODELS[1], 1, "concepts", "truncated", [])           # failure: must be ineligible
        write(self.run, MODELS[2], 1, "concepts", "ok_empty", [])            # valid empty extraction
        write(self.run, MODELS[3], 1, "concepts", "ok_nonempty", [concept("MRI"), concept("ct")])

    def analyze(self, runs):
        out = os.path.join(self.d, "out")
        p = subprocess.run([sys.executable, "-I", SCRIPT, "--runs", *runs, "--out", out, "--n-boot", "20", "--config", self.cfg],
                           capture_output=True, text=True)
        return p, out

    def rows(self, out, name):
        return list(csv.DictReader(open(os.path.join(out, name))))

    def test_failure_is_not_empty_set(self):
        p, out = self.analyze([self.run])
        self.assertEqual(p.returncode, 0, p.stderr)
        sa = [r for r in self.rows(out, "slide_agreement.csv") if r["task"] == "concepts" and r["identity"] == "term" and r["itemset"] == "primary"][0]
        self.assertEqual(sa["n_models_eligible"], "3")
        self.assertEqual(sa["n_pairs"], "3")
        self.assertIn("Qwen2-VL-7B:truncated", sa["ineligible"])
        self.assertEqual(sa["n_blank"], "1")               # the ok_empty model
        self.assertEqual(float(sa["d[InternVL3-14B|LLaVA-OV-7B]"]), 0.5)   # {mri} vs {mri, ct}
        self.assertEqual(sa["union_breadth"], "2")
        om = [r for r in self.rows(out, "omission.csv") if r["task"] == "concepts" and r["identity"] == "term" and r["itemset"] == "primary"]
        q2 = [r for r in om if r["baseline"] == MODELS[1]][0]
        self.assertEqual(q2["n_baseline_ineligible"], "1")
        self.assertEqual(q2["n_defined"], "0")

    def test_outcome_denominators(self):
        p, out = self.analyze([self.run])
        rows = {(r["model"], r["task"]): r for r in self.rows(out, "outcomes_by_model_task.csv") if r["scope"] == "all_final"}
        self.assertEqual(rows[(MODELS[1], "concepts")]["truncated"], "1")
        self.assertEqual(rows[(MODELS[1], "concepts")]["eligible"], "0")
        self.assertEqual(rows[(MODELS[2], "concepts")]["ok_empty"], "1")
        self.assertEqual(rows[(MODELS[2], "concepts")]["eligible"], "1")

    def test_duplicate_record_across_runs_refused(self):
        p, _ = self.analyze([self.run, self.run])
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("duplicate record", p.stderr)


if __name__ == "__main__":
    unittest.main()
