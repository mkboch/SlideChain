"""B2 (CPU only): build real multi-version provenance histories per configs/provenance_histories_v1.json (declared in ef51bb9).

  v1 Initial     the 4,468 records of results/e2e/store, re-read and re-hashed against results/e2e/manifest.tsv (never rewritten)
  v2 Correction  metadata correction for subjects with an established checked-code-file commitment (scripts/build_code_commitments.py):
                 parent record + `correction` block; tasks and items are byte-for-byte the parent's; no new model inference
  v3 Revision    real alternative generations of the pre-registered sensitivity condition B2_low (69 core slides x 4 models)

Every generation file read is re-hashed against its ledger `end` event (output_sha256). Content-free manifest committed; record bytes
go to results/provenance_v2/store/ (gitignored, lecture-derived).
Writes results/provenance_v2/histories/{manifest.tsv, build_report.json}.
Usage: python3 -I scripts/build_version_histories.py
"""
import collections
import csv
import hashlib
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import provenance_record as PR  # noqa: E402

PLAN = os.path.join(ROOT, "configs/provenance_histories_v1.json")
OUT = os.path.join(ROOT, "results/provenance_v2/histories")
STORE = "results/provenance_v2/store"
SENS = os.path.join(ROOT, "results/runs/sens_v1/B2_low/core")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def write_record(rel, rec):
    body = PR.canonicalize(rec)
    os.makedirs(os.path.dirname(os.path.join(ROOT, rel)), exist_ok=True)
    with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as f:
        f.write(body)
    return len(body.encode("utf-8"))


def main():
    t0 = time.time()
    plan = json.load(open(PLAN))
    problems = []
    man = list(csv.DictReader(open(os.path.join(ROOT, "results/e2e/manifest.tsv")), delimiter="\t"))
    code = {(int(r["lecture"]), int(r["slide"]), r["model"]): r
            for r in csv.DictReader(open(os.path.join(ROOT, "results/provenance_v2/code_commitments/subject_code_commitments.tsv")), delimiter="\t")}
    rows = []
    heads = {}
    # ---- v1: read-only initial records
    for r in man:
        k = (int(r["lecture"]), int(r["slide"]), r["model"])
        b = open(os.path.join(ROOT, r["store_path"]), "rb").read()
        rec = json.loads(b)
        if PR.sha256_hex(b) != r["record_hash"] or PR.canonicalize(rec).encode() != b:
            problems.append(("v1_hash_mismatch", r["store_path"]))
        rows.append({"lecture": k[0], "slide": k[1], "model": k[2], "version": 1, "kind": "Initial", "parent_version": 0,
                     "record_hash": r["record_hash"], **rec["commitments"], "record_bytes": len(b), "store_path": r["store_path"],
                     "source": "results/e2e/store (frozen-derived, read-only)"})
        heads[k] = (1, rec)
    # ---- v2: metadata correction (checked code files)
    n2 = 0
    for k, (ver, parent) in list(heads.items()):
        c = code[k]
        if c["evidence_class"] == "not_established":
            continue
        rec = json.loads(PR.canonicalize(parent))
        rec["kind"] = "Correction"
        rec["commitments"]["codeDigest"] = PR.sha256_hex(PR.canonicalize({"schema": "slidechain-code-commitment-v2",
                                                                         "sessionCodeDigest": parent["commitments"]["codeDigest"],
                                                                         "checkedCodeFilesDigest": c["checkedCodeFilesDigest"]}))
        rec["correction"] = {"type": "metadata_correction", "adds": "checkedCodeFilesDigest",
                             "checkedCodeFilesDigest": c["checkedCodeFilesDigest"], "evidence_class": c["evidence_class"],
                             "parent_codeDigest": parent["commitments"]["codeDigest"],
                             "statement": "No new model inference: tasks and items are identical to the parent version. Adds a commitment to the "
                                          "exact SHA-256 of the nine checked code/config files; a pre-unit check is not remote attestation."}
        if rec["tasks"] != parent["tasks"]:
            problems.append(("v2_tasks_changed", str(k)))
        rel = f"{STORE}/L{k[0]}/{k[2].replace('/', '__')}/S{k[1]}_v2.json"
        nb = write_record(rel, rec)
        rows.append({"lecture": k[0], "slide": k[1], "model": k[2], "version": 2, "kind": "Correction", "parent_version": ver,
                     "record_hash": PR.record_hash(rec), **rec["commitments"], "record_bytes": nb, "store_path": rel,
                     "source": "metadata correction (checked code files)"})
        heads[k] = (2, rec)
        n2 += 1
    # ---- v3: real alternative generations, sensitivity B2_low
    core = [tuple(x) for x in json.load(open(os.path.join(ROOT, "configs/sensitivity_sample_v1.json")))["core"]]
    sessions = {}
    for f in os.listdir(os.path.join(SENS, "sessions")):
        s = json.load(open(os.path.join(SENS, "sessions", f)))
        sessions[s["session_id"]] = s
    n3, skipped = 0, []
    for m in sorted({k[2] for k in heads}):
        md = m.replace("/", "__")
        ends = {}
        for line in open(os.path.join(SENS, "ledger", md + ".jsonl")):
            e = json.loads(line)
            if e["event"] == "end":
                ends[e["job"]] = e["output_sha256"]
        cond = json.load(open(os.path.join(SENS, f"sens_condition_{md}.json")))
        cond_sha = sha(os.path.join(SENS, f"sens_condition_{md}.json"))
        for lec, sl in core:
            k = (lec, sl, m)
            gens = {}
            for t in ("concepts", "triples"):
                p = os.path.join(SENS, "generations", md, f"L{lec}_S{sl}_{t}.json")
                job = f"L{lec}_S{sl}_{t}"
                if not os.path.exists(p) or job not in ends:
                    break
                if sha(p) != ends[job]:
                    problems.append(("sens_output_hash_mismatch", os.path.relpath(p, ROOT)))
                gens[t] = json.load(open(p))
            if len(gens) != 2 or k not in heads:
                skipped.append(str(k))
                continue
            sc, st = sessions[gens["concepts"]["session_id"]], sessions[gens["triples"]["session_id"]]
            if PR.commitments(gens["concepts"], sc) != PR.commitments(gens["triples"], st):
                problems.append(("v3_split_session", str(k)))
            rec = json.loads(PR.canonicalize(PR.build_record(lec, sl, gens["concepts"], gens["triples"], sc, kind="Revision")))
            rec["derivation"] = {"type": "real_alternative_generation", "source_run": "results/runs/sens_v1/B2_low/core",
                                 "condition": cond["condition"], "overrides": cond["overrides"], "condition_file_sha256": cond_sha,
                                 "wrapper_sha256": cond.get("wrapper_sha256"), "frozen_runner_sha256": cond.get("frozen_runner_sha256"),
                                 "statement": "Regenerated under the pre-registered B2_low image budget; not a correction of the parent."}
            ver, _ = heads[k]
            rel = f"{STORE}/L{lec}/{md}/S{sl}_v{ver + 1}.json"
            nb = write_record(rel, rec)
            rows.append({"lecture": lec, "slide": sl, "model": m, "version": ver + 1, "kind": "Revision", "parent_version": ver,
                         "record_hash": PR.record_hash(rec), **rec["commitments"], "record_bytes": nb, "store_path": rel,
                         "source": "sens_v1/B2_low/core (real generation)"})
            heads[k] = (ver + 1, rec)
            n3 += 1
    os.makedirs(OUT, exist_ok=True)
    rows.sort(key=lambda r: (r["version"], r["lecture"], r["slide"], r["model"]))
    with open(os.path.join(OUT, "manifest.tsv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    depth = collections.Counter(v for v, _ in heads.values())
    rep = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "plan": os.path.relpath(PLAN, ROOT), "plan_sha256": sha(PLAN),
           "subjects": len(heads), "versions_total": len(rows), "v1_initial": len(man), "v2_metadata_correction": n2, "v3_real_revision": n3,
           "v3_skipped": skipped, "subjects_by_history_length": dict(sorted(depth.items())),
           "kinds": dict(collections.Counter(r["kind"] for r in rows)), "problems": problems,
           "manifest_sha256": sha(os.path.join(OUT, "manifest.tsv")), "seconds": round(time.time() - t0, 1)}
    json.dump(rep, open(os.path.join(OUT, "build_report.json"), "w"), indent=1)
    print(json.dumps({k: rep[k] for k in ("subjects", "versions_total", "v2_metadata_correction", "v3_real_revision", "subjects_by_history_length", "problems")}))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
