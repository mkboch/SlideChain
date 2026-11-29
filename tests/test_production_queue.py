"""Production queue: authorization gate, unit integrity check, and GPU dispatch invariants (simulated runner, no GPU)."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
from slidechain_rev import production_checks as C  # noqa: E402
import run_production as RP  # noqa: E402

MODEL = "Qwen/Qwen2-VL-7B-Instruct"
CFG = {"tasks": ["concepts", "triples"], "decoding": {"max_new_tokens": 1536}, "runner_version": "run-inference-1.0.0",
       "parser_version": "parser-v2.1.0", "prompt_spec": "p.json", "code_sha256": {"p.json": "PS"},
       "models": {MODEL: {"revision": "REV"}}}
MAN = {"Lecture 2/Images/Slide1.JPG": "IMG", "Lecture 2/Texts/Slide1.txt": "TXT"}


def write_unit(d, mutate=None, ledger_extra=None):
    g = os.path.join(d, "generations", MODEL.replace("/", "__"))
    os.makedirs(g)
    os.makedirs(os.path.join(d, "ledger"))
    lines = []
    for t in ("concepts", "triples"):
        job, aid = f"L2_S1_{t}", f"a{t}"
        rec = {"model": MODEL, "revision": "REV", "lecture": 2, "slide": 1, "task": t, "attempt_id": aid, "attempt_number": 1,
               "max_new_tokens": 1536, "runner_version": "run-inference-1.0.0", "prompt_spec_sha256": "PS",
               "image_sha256": "IMG", "transcript_sha256": "TXT", "generation_status": "hit_token_limit",
               "parse": {"parser_version": "parser-v2.1.0", "status": "truncated"}}
        if mutate:
            mutate(t, rec)
        p = os.path.join(g, job + ".json")
        json.dump(rec, open(p, "w"))
        lines += [{"event": "start", "job": job, "attempt_id": aid},
                  {"event": "end", "job": job, "attempt_id": aid, "output_sha256": hashlib.sha256(open(p, "rb").read()).hexdigest()}]
    with open(os.path.join(d, "ledger", MODEL.replace("/", "__") + ".jsonl"), "w") as f:
        f.writelines(json.dumps(x) + "\n" for x in lines + (ledger_extra or []))


class TestUnitCheck(unittest.TestCase):
    def run_check(self, **kw):
        with tempfile.TemporaryDirectory() as d:
            write_unit(d, **kw)
            return C.check_unit(d, MODEL, 2, [1], CFG, MAN)

    def test_model_failures_do_not_halt(self):
        r = self.run_check()  # truncation is a recorded outcome, not an infrastructure problem
        self.assertTrue(r["ok"], r["problems"])

    def test_harness_error_halts(self):
        r = self.run_check(mutate=lambda t, rec: rec.update(generation_status="generation_error", error_class="cuda_oom"))
        self.assertFalse(r["ok"])

    def test_source_hash_change_detected(self):
        r = self.run_check(mutate=lambda t, rec: rec.update(image_sha256="OTHER"))
        self.assertTrue(any("image_sha256" in p for p in r["problems"]))

    def test_prompt_or_parser_drift_detected(self):
        r = self.run_check(mutate=lambda t, rec: rec.update(prompt_spec_sha256="X"))
        self.assertFalse(r["ok"])
        r = self.run_check(mutate=lambda t, rec: rec["parse"].update(parser_version="parser-v2.0.0"))
        self.assertFalse(r["ok"])

    def test_duplicate_closing_event_detected(self):
        r = self.run_check(ledger_extra=[{"event": "end", "job": "L2_S1_concepts", "attempt_id": "x", "output_sha256": "y"}])
        self.assertTrue(any("closing" in p for p in r["problems"]))

    def test_missing_output_detected(self):
        with tempfile.TemporaryDirectory() as d:
            write_unit(d)
            os.remove(os.path.join(d, "generations", MODEL.replace("/", "__"), "L2_S1_triples.json"))
            r = C.check_unit(d, MODEL, 2, [1], CFG, MAN)
        self.assertIn("L2_S1_triples: missing output", r["problems"])


class TestAuthorization(unittest.TestCase):
    """Operator authorization (docs/18): local record + token, digest, scope; never a PI-approval claim."""
    REAL = os.path.join(HERE, "..", "configs", "authorizations", "production_v2_operator.json")

    def rec(self, **kw):
        r = {k: "x" for k in C.AUTH_FIELDS}
        r.update(schema=C.AUTH_SCHEMA, config_digest="D", allowed_operations=[C.OP_PRODUCTION], lectures=[1, 2], host="h", run_root="rr")
        r.update(kw)
        return r

    def probs(self, rec, env=None, **kw):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            json.dump(rec, open(p, "w"))
            return C.authorization_problems(p, "D", {C.AUTH_ENV: C.AUTH_TOKEN} if env is None else env, **kw)

    def test_authorized_run_proceeds(self):
        self.assertEqual(self.probs(self.rec(), lectures=[1, 2], host="h", run_root="rr"), [])

    def test_refuses_without_record_or_token(self):
        self.assertTrue(C.authorization_problems("/nonexistent.json", "D", {C.AUTH_ENV: C.AUTH_TOKEN}))
        self.assertTrue(any(C.AUTH_ENV in x for x in self.probs(self.rec(), env={})))
        self.assertTrue(self.probs(self.rec(), env={C.AUTH_ENV: "GPU-RUN-APPROVED-BY-PI"}))  # obsolete PI token no longer accepted

    def test_digest_must_match(self):
        self.assertTrue(any("digest" in x for x in self.probs(self.rec(config_digest="OTHER"))))

    def test_scope_is_checked(self):
        self.assertTrue(any("scope" in x for x in self.probs(self.rec(allowed_operations=["local_cpu_analysis"]))))
        self.assertTrue(any("lectures" in x for x in self.probs(self.rec(), lectures=[1, 3])))
        self.assertTrue(any("host" in x for x in self.probs(self.rec(), host="other")))
        self.assertTrue(any("run root" in x for x in self.probs(self.rec(), run_root="elsewhere")))
        self.assertTrue(self.probs(self.rec(reference="")))

    def test_pi_approval_fields_refused(self):
        for k in C.AUTH_FORBIDDEN_KEYS:
            self.assertTrue(any("PI-approval" in x for x in self.probs(self.rec(**{k: "Prof. X"}))), k)

    @unittest.skipUnless(os.path.exists(os.path.join(os.path.dirname(__file__), "..", "configs", "authorizations", "production_v2_operator.json")),
                         "operator authorization record is an internal record and is not part of the public release")
    def test_recorded_authorization_is_truthful_and_valid(self):
        cfg, digest = C.load_config(os.path.join(HERE, "..", "configs", "production_v2.json"))
        rec = json.load(open(self.REAL))
        self.assertFalse(set(C.AUTH_FORBIDDEN_KEYS) & set(rec))
        self.assertNotIn("Wang", json.dumps({k: v for k, v in rec.items() if k != "not_claimed"}))
        self.assertEqual(C.authorization_problems(self.REAL, digest, {C.AUTH_ENV: C.AUTH_TOKEN}, lectures=cfg["production_lectures"],
                                                  host="axis1", run_root=cfg["production_run_root"]), [])

    def test_authorization_change_does_not_touch_frozen_code(self):
        cfg, _ = C.load_config(os.path.join(HERE, "..", "configs", "production_v2.json"))
        self.assertNotIn("src/slidechain_rev/production_checks.py", cfg["code_sha256"])
        self.assertNotIn("scripts/run_production.py", cfg["code_sha256"])
        # data_manifests/original_sha256.tsv (inventory of the restricted course files) is withheld from the public release;
        # it is tolerated only when ABSENT. Every pinned file that is published must still match its frozen SHA-256.
        withheld = {"data_manifests/original_sha256.tsv"}
        bad = [m for m in C.code_mismatches(cfg, os.path.join(HERE, "..")) if not (m in withheld and not os.path.exists(os.path.join(HERE, "..", m)))]
        self.assertEqual(bad, [])
        for p in cfg["code_sha256"]:
            if p.endswith(".py"):  # no frozen generation/parsing file imports the gate module
                self.assertNotIn("production_checks", open(os.path.join(HERE, "..", p)).read(), p)
        self.assertEqual(cfg["decoding"]["max_new_tokens"], 1536)
        self.assertIs(cfg["decoding"]["do_sample"], False)
        self.assertEqual(cfg["seed"], 20261028)


class FakeProc:
    def __init__(self, ticks):
        self.ticks = ticks

    def poll(self):
        self.ticks -= 1
        return 0 if self.ticks <= 0 else None


class SimQueue(RP.Queue):
    """Dispatch logic only: launches are simulated, every unit passes unless told to fail."""
    def __init__(self, lectures, fail=None):
        self.cfg, self.digest, self.gpus = {}, "D", [0, 1, 2, 3]
        self.multi = [(RP.MULTI, l) for l in lectures]
        self.single = [(m, l) for l in lectures for m in RP.SINGLE_ORDER]
        self._tmp = tempfile.TemporaryDirectory()      # removed when the fake queue is garbage-collected
        self.d = self._tmp.name
        self.halt_path, self.events = os.path.join(self.d, "HALT"), os.path.join(self.d, "ev.jsonl")
        self.run_root = self.d
        self.fail, self.done, self.trace, self.busy = fail, set(), [], {}

    def passed(self, m, l):
        return (m, l) in self.done

    def predispatch(self, m, l):
        return []

    def launch(self, m, l, gpus):
        for g in gpus:
            assert g not in self.busy, f"GPU {g} double-booked"
            self.busy[g] = m
        self.trace.append((m, l, tuple(gpus)))
        return FakeProc(3 if m == RP.MULTI else 2)

    def finish(self, m, l, rc):
        for g in [g for g, mm in self.busy.items() if mm == m]:
            del self.busy[g]
        if (m, l) == self.fail:
            self.halt("simulated failure")
        else:
            self.done.add((m, l))


class TestDispatch(unittest.TestCase):
    def test_gpu_layout_and_order(self):
        q = SimQueue([1, 2, 4])
        with mock.patch("time.sleep"):
            self.assertEqual(q.run(), "complete")
        self.assertEqual(len(q.done), 12)
        for m, l, g in q.trace:
            if m == RP.MULTI:
                self.assertEqual(g, (0, 1, 2))
            else:
                self.assertEqual(len(g), 1)
        # single-GPU models use GPU 3 while InternVL is pending/running
        last_multi = max(i for i, t in enumerate(q.trace) if t[0] == RP.MULTI)
        self.assertTrue(all(t[2] == (3,) for t in q.trace[:last_multi] if t[0] != RP.MULTI))
        for m in RP.SINGLE_ORDER + [RP.MULTI]:
            lecs = [l for mm, l, _ in q.trace if mm == m]
            self.assertEqual(lecs, sorted(lecs))

    def test_halt_stops_dispatch(self):
        q = SimQueue([1, 2, 4], fail=(RP.SINGLE_ORDER[0], 1))
        with mock.patch("time.sleep"):
            self.assertEqual(q.run(), "halted")
        self.assertLess(len(q.trace), 12)
        self.assertTrue(os.path.exists(q.halt_path))


if __name__ == "__main__":
    unittest.main()
