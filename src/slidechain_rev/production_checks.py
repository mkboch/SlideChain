"""Integrity gates for the production inference queue (docs/17). Pure file checks; no torch, no GPU.

A *unit* is (model, lecture) and lives in `<run_root>/L<lec>/` (one exp dir per lecture, so no two processes ever share a ledger).
Infrastructure problems returned by these functions halt the queue. Model-behaviour outcomes (truncation, invalid JSON, predicate
violations, empty extractions) are never problems here; they are recorded data.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os

AUTH_ENV = "SLIDECHAIN_PRODUCTION_AUTHORIZED"
AUTH_TOKEN = "OPERATOR-AUTHORIZED-PRODUCTION-V2"
AUTH_SCHEMA = "slidechain-operator-authorization-v1"
AUTH_FIELDS = ("schema", "authorization_source", "authorized_by", "scope", "allowed_operations", "reference", "recorded_on",
               "recorded_by", "config_digest", "host", "run_root", "lectures")
# Operator authorization is not PI approval: a record that claims a PI approval or signature is refused rather than trusted.
AUTH_FORBIDDEN_KEYS = ("approver", "approved_on", "pi_approval", "pi_signature", "approved_by_pi", "signed_by", "signature")
OP_PRODUCTION = "vlm_inference_production_v2"


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def canonical_digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def load_config(path):
    """Frozen config + digest; the digest must equal the committed sidecar."""
    cfg = json.load(open(path))
    digest = canonical_digest(cfg)
    recorded = open(path + ".sha256").read().split()[0]
    if digest != recorded:
        raise ValueError(f"config digest {digest} != recorded {recorded}")
    return cfg, digest


def code_mismatches(cfg, root) -> list:
    return sorted(p for p, h in cfg["code_sha256"].items() if not os.path.isfile(os.path.join(root, p))
                  or sha256_file(os.path.join(root, p)) != h)


def authorization_problems(auth_path, digest, environ, operation=OP_PRODUCTION, lectures=None, host=None, run_root=None) -> list:
    """Operator-authorization gate (docs/18). The record is written by a person from the operator's instruction; this code never
    creates it. Checks the token, the record's fields, the frozen-config digest and the requested workload against the scope."""
    probs = []
    if environ.get(AUTH_ENV) != AUTH_TOKEN:
        probs.append(f"environment variable {AUTH_ENV} not set to the authorization token")
    if not os.path.isfile(auth_path):
        return probs + [f"authorization record {auth_path} missing"]
    try:
        rec = json.load(open(auth_path))
    except ValueError as e:
        return probs + [f"authorization record unreadable: {e}"]
    if rec.get("schema") != AUTH_SCHEMA:
        probs.append(f"authorization schema {rec.get('schema')!r} != {AUTH_SCHEMA!r}")
    probs += [f"authorization field '{k}' missing or empty" for k in AUTH_FIELDS if not rec.get(k)]
    probs += [f"authorization record carries PI-approval field '{k}'" for k in AUTH_FORBIDDEN_KEYS if k in rec]
    if rec.get("config_digest") and rec["config_digest"] != digest:
        probs.append("authorization config_digest does not match the frozen config")
    if operation not in (rec.get("allowed_operations") or []):
        probs.append(f"operation {operation!r} outside the authorized scope")
    if lectures is not None and not set(lectures) <= set(rec.get("lectures") or []):
        probs.append(f"lectures {sorted(set(lectures) - set(rec.get('lectures') or []))} outside the authorized scope")
    if host is not None and rec.get("host") != host:
        probs.append(f"host {host!r} != authorized host {rec.get('host')!r}")
    if run_root is not None and rec.get("run_root") != run_root:
        probs.append(f"run root {run_root!r} != authorized run root {rec.get('run_root')!r}")
    return probs


def load_manifest(path) -> dict:
    lines = open(path, encoding="utf-8").read().splitlines()
    return {l.split("\t")[3]: l.split("\t")[0] for l in lines[2:] if l}


def source_problems(manifest, source_root, lecture, slides) -> list:
    probs = []
    for s in slides:
        for rel in (f"Lecture {lecture}/Images/Slide{s}.JPG", f"Lecture {lecture}/Texts/Slide{s}.txt"):
            p = os.path.join(source_root, rel)
            if rel not in manifest:
                probs.append(f"{rel}: not in manifest")
            elif not os.path.isfile(p) or sha256_file(p) != manifest[rel]:
                probs.append(f"{rel}: differs from manifest")
    return probs


def check_unit(lec_dir, model, lecture, slides, cfg, manifest) -> dict:
    """Ledger/output/record consistency for one (model, lecture). Returns {ok, problems, counts}."""
    msafe = model.replace("/", "__")
    gdir = os.path.join(lec_dir, "generations", msafe)
    lp = os.path.join(lec_dir, "ledger", msafe + ".jsonl")
    probs, counts = [], collections.Counter()
    if not os.path.isfile(lp):
        return {"ok": False, "problems": ["ledger missing"], "counts": {}}
    events = []
    for i, line in enumerate(open(lp)):
        try:
            events.append(json.loads(line))
        except ValueError:
            probs.append(f"ledger line {i + 1} unparseable (incomplete write)")
    by_job = collections.defaultdict(list)
    for e in events:
        by_job[e.get("job")].append(e)
    expected = {f"L{lecture}_S{s}_{t}" for s in slides for t in cfg["tasks"]}
    outputs = {f[:-5] for f in os.listdir(gdir) if f.endswith(".json")} if os.path.isdir(gdir) else set()
    tmps = [f for f in os.listdir(gdir) if ".tmp." in f] if os.path.isdir(gdir) else []
    probs += [f"temp file left: {t}" for t in tmps]
    probs += [f"{j}: missing output" for j in sorted(expected - outputs)]
    probs += [f"{j}: unexpected output" for j in sorted(outputs - expected)]
    probs += [f"{j}: unexpected ledger job" for j in sorted(set(by_job) - expected)]
    ck = cfg["models"][model]
    for job in sorted(expected & outputs):
        es = by_job.get(job, [])
        starts = [e for e in es if e["event"] == "start"]
        closers = [e for e in es if e["event"] in ("end", "recovered_on_resume")]
        interrupted = [e for e in es if e["event"] == "interrupted_detected"]
        if len(closers) != 1:
            probs.append(f"{job}: {len(closers)} closing ledger events")
            continue
        if len(starts) != len(interrupted) + 1:
            probs.append(f"{job}: starts={len(starts)} interrupted={len(interrupted)}")
        path = os.path.join(gdir, job + ".json")
        if sha256_file(path) != closers[0].get("output_sha256"):
            probs.append(f"{job}: output sha256 != ledger")
            continue
        try:
            r = json.load(open(path))
        except ValueError:
            probs.append(f"{job}: output not valid JSON (truncated file)")
            continue
        _, s, t = job.split("_")
        want = {"model": model, "revision": ck["revision"], "lecture": lecture, "slide": int(s[1:]), "task": t,
                "attempt_id": closers[0]["attempt_id"], "max_new_tokens": cfg["decoding"]["max_new_tokens"],
                "runner_version": cfg["runner_version"], "prompt_spec_sha256": cfg["code_sha256"][cfg["prompt_spec"]]}
        probs += [f"{job}: {k}={r.get(k)!r} expected {v!r}" for k, v in want.items() if r.get(k) != v]
        for kind, rel in (("image_sha256", f"Lecture {lecture}/Images/Slide{s[1:]}.JPG"),
                          ("transcript_sha256", f"Lecture {lecture}/Texts/Slide{s[1:]}.txt")):
            if r.get(kind) != manifest.get(rel):
                probs.append(f"{job}: {kind} differs from source manifest")
        status = r.get("generation_status")
        counts[f"generation_status:{status}"] += 1
        counts[f"attempt_number:{r.get('attempt_number')}"] += 1
        if status == "generation_error":
            probs.append(f"{job}: harness error {r.get('error_class')}: {str(r.get('error'))[:200]}")
            continue
        parse = r.get("parse") or {}
        if parse.get("parser_version") != cfg["parser_version"]:
            probs.append(f"{job}: parser_version {parse.get('parser_version')!r}")
        counts[f"parse_status:{parse.get('status')}"] += 1
        if r.get("nonfinite_logit_steps"):
            counts["nonfinite_logits"] += 1
    return {"ok": not probs, "problems": probs, "counts": dict(counts), "n_expected": len(expected), "n_outputs": len(outputs)}
