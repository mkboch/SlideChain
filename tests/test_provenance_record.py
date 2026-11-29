import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from slidechain_rev.provenance_record import build_record, canonicalize, commitments, record_hash  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NODE = shutil.which("node") or "node"

SESSION = {"model": "synthetic/model", "revision": "a" * 40, "weights_sha256": {"w2.safetensors": "2" * 64, "w1.safetensors": "1" * 64},
           "prompt_spec_sha256": "p" * 64, "decoding": {"max_new_tokens": 1536, "do_sample": False, "temperature": None},
           "seed": 20261028, "dtype": "bfloat16", "config_files_sha256": {"config.json": "c" * 64},
           "runner_version": "run-inference-1.0.0", "parser_version": "parser-v2.1.0", "git": {"commit": "d" * 40, "dirty_tracked_files": False}}
GEN = {"image_sha256": "i" * 64, "transcript_sha256": "t" * 64, "generation_status": "completed_eos", "attempt_number": 1,
       "answer_sha256": "x", "generated_ids_sha256": "y",
       "parse": {"status": "ok_nonempty", "layers": {"json_valid": True},
                 "items": [{"schema_valid": True, "s": "CT", "p": "uses", "o": "X-ray", "confidence": 0.9, "evidence": "ü – “quote”\n"},
                           {"schema_valid": False, "reason": "missing_spo"}]}}


class TestCanonical(unittest.TestCase):
    def test_floats_become_strings_and_keys_sorted(self):
        self.assertEqual(canonicalize({"b": 1, "a": 0.9, "c": [1.0, None, True]}), '{"a":"0.9","b":1,"c":["1.0",null,true]}')
        with self.assertRaises(ValueError):
            canonicalize({"x": 2**60})

    def test_record_structure(self):
        r = build_record(18, 4, None, GEN, SESSION)
        self.assertEqual(r["tasks"]["concepts"], {"status": "missing"})
        self.assertEqual(len(r["tasks"]["triples"]["items"]), 1)
        self.assertEqual(r["tasks"]["triples"]["n_items_schema_invalid"], 1)
        self.assertEqual(r["semantic_correctness"], "not_assessed")
        c = commitments(GEN, SESSION)
        self.assertEqual(r["commitments"], c)
        self.assertTrue(all(v.startswith("0x") and len(v) == 66 for v in c.values()))
        s2 = dict(SESSION, revision="b" * 40)
        self.assertNotEqual(commitments(GEN, s2)["modelDigest"], c["modelDigest"])
        self.assertEqual(commitments(GEN, s2)["promptDigest"], c["promptDigest"])

    @unittest.skipUnless(os.path.exists(NODE) and os.path.isdir(os.path.join(ROOT, "chain", "node_modules", "viem")),
                         "node or chain dependencies not installed (run npm ci in chain/)")
    def test_python_and_node_hash_identically(self):
        rec = build_record(18, 4, GEN, GEN, SESSION)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rec.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(json.loads(canonicalize(rec)), f, ensure_ascii=False, indent=2)   # non-canonical on disk
            js = ("import {readFileSync} from 'node:fs'; import {canonicalize, recordHash} from '" + ROOT +
                  "/chain/lib/canonical.js'; const r = JSON.parse(readFileSync(process.argv[1], 'utf8'));"
                  "process.stdout.write(JSON.stringify({c: canonicalize(r), h: recordHash(r)}));")
            out = subprocess.check_output([NODE, "--input-type=module", "-e", js, p], cwd=os.path.join(ROOT, "chain"), text=True)
        got = json.loads(out)
        self.assertEqual(got["c"], canonicalize(rec))
        self.assertEqual(got["h"], record_hash(rec))


if __name__ == "__main__":
    unittest.main()
