"""B1 (CPU only, read-only on run data): exact checked-code-file commitments for the 4,468 registered subjects, where the evidence exists.

The registered `codeDigest` binds runner/parser versions and the session's {git commit, dirty_tracked_files}; for most subjects the tree
was dirty, so it does not commit the exact code files. This script builds a SEPARATELY NAMED commitment,
`checkedCodeFilesDigest = SHA-256(canonical {"schema": ..., "files": {path: sha256}})` over the nine files of the frozen config's
`code_sha256` map, and assigns it to a subject only when an independent piece of evidence ties that subject's two generation sessions to
exactly those file hashes:

  pre_dispatch_check_logged   production unit (prod_v2): the scheduler logged `dispatch` for (model, lecture) and no HALT; its source at
                              the session's commit runs `code_mismatches` (on-disk SHA-256 of the nine files == frozen map) before every
                              dispatch and halts otherwise; both sessions started after that dispatch.
  clean_tracked_tree          session logged dirty_tracked_files = false, all nine files are tracked at the logged commit and equal the
                              frozen hashes there (so the working copy equalled the commit for these files).
  not_established             neither holds (qualification sessions on a dirty tree, run before the freeze without a pre-unit check).
                              Consistency facts are reported but no commitment is assigned.

A pre-unit check is a statement about the files on disk when the unit was dispatched. It is NOT remote attestation that the running
process executed them. No diff is invented for dirty trees.
Writes results/provenance_v2/code_commitments/{code_files_map.json, subject_code_commitments.tsv, report.json} (content-free).
Usage: python3 -I scripts/build_code_commitments.py
"""
import collections
import csv
import glob
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import provenance_record as PR  # noqa: E402

OUT = os.path.join(ROOT, "results/provenance_v2/code_commitments")
SCHEMA = "slidechain-checked-code-files-v1"
GATE_FILES = ("scripts/run_production.py", "src/slidechain_rev/production_checks.py")


def git(*a, binary=False):
    return subprocess.check_output(["git", "-C", ROOT, *a], stderr=subprocess.DEVNULL, text=not binary)


def at_commit(commit, path):
    try:
        return hashlib.sha256(git("show", f"{commit}:{path}", binary=True)).hexdigest()
    except subprocess.CalledProcessError:
        return None


def main():
    cfg = json.load(open(os.path.join(ROOT, "configs/production_v2.json")))
    files = dict(sorted(cfg["code_sha256"].items()))
    cmap = {"schema": SCHEMA, "files": files}
    digest = PR.sha256_hex(PR.canonicalize(cmap))
    # git history of the nine files (informative): last commit that touched any of them
    last_touch = git("log", "-1", "--format=%H %cI", "--", *files).split()
    frozen = {r["relpath"]: r["sha256"] for r in csv.DictReader(open(os.path.join(ROOT, "results/production/freeze_v1/analysis_input_manifest.tsv")), delimiter="\t")}

    sessions = {}
    for f in glob.glob(os.path.join(ROOT, "results/runs/prod_v2/L*/sessions/*.json")) + glob.glob(os.path.join(ROOT, "results/runs/qual_L18_v1_1/sessions/*.json")):
        s = json.load(open(f))
        s["_run"] = os.path.relpath(os.path.dirname(os.path.dirname(f)), ROOT)
        sessions[s["session_id"]] = s
    sched = [json.loads(l) for l in open(os.path.join(ROOT, "results/runs/prod_v2/scheduler.jsonl"))]
    halts = [e for e in sched if e["event"] == "HALT"]
    dispatch = {(e["model"], e["lecture"]): e["utc"] for e in sched if e["event"] == "dispatch"}

    commit_cache = {}

    def commit_facts(c):
        if c not in commit_cache:
            fm = {p: at_commit(c, p) for p in files}
            commit_cache[c] = {"files_match_frozen": all(fm[p] == h for p, h in files.items()),
                               "files_untracked": sorted(p for p, v in fm.items() if v is None),
                               "gate_sha256": {p: at_commit(c, p) for p in GATE_FILES},
                               "commit_time": git("log", "-1", "--format=%cI", c).strip()}
        return commit_cache[c]

    def session_evidence(s, lec, model):
        c, dirty = s["git"].get("commit"), s["git"].get("dirty_tracked_files")
        cf = commit_facts(c)
        run = s["_run"]
        if run.startswith("results/runs/prod_v2/"):
            d = dispatch.get((model, lec))
            gate = (cf["gate_sha256"]["scripts/run_production.py"] is not None and
                    "C.code_mismatches(self.cfg, ROOT)" in git("show", f"{c}:scripts/run_production.py"))
            if d and not halts and gate and s["started_utc"] >= d and cf["files_match_frozen"]:
                return "pre_dispatch_check_logged", {"dispatch_utc": d}
        if dirty is False and cf["files_match_frozen"] and not cf["files_untracked"]:
            return "clean_tracked_tree", {}
        return "not_established", {}

    gens = collections.defaultdict(dict)
    for rel in frozen:
        if "/generations/" in rel:
            g = json.load(open(os.path.join(ROOT, rel)))
            gens[(g["lecture"], g["slide"], g["model"])][g["task"]] = g["session_id"]
    manifest = list(csv.DictReader(open(os.path.join(ROOT, "results/e2e/manifest.tsv")), delimiter="\t"))
    rows, unit_ev = [], collections.defaultdict(collections.Counter)
    for r in manifest:
        lec, sl, m = int(r["lecture"]), int(r["slide"]), r["model"]
        ss = [sessions[gens[(lec, sl, m)][t]] for t in ("concepts", "triples")]
        evs = [session_evidence(s, lec, m) for s in ss]
        classes = {e[0] for e in evs}
        cls = classes.pop() if len(classes) == 1 else "not_established"
        covered = cls != "not_established"
        unit_ev[(ss[0]["_run"], m)][cls] += 1
        rows.append({"lecture": lec, "slide": sl, "model": m, "registered_codeDigest": r["codeDigest"], "evidence_class": cls,
                     "checkedCodeFilesDigest": digest if covered else "",
                     "session_commit": ss[0]["git"].get("commit"), "session_dirty_tracked_files": ss[0]["git"].get("dirty_tracked_files"),
                     "commit_files_match_frozen": commit_facts(ss[0]["git"]["commit"])["files_match_frozen"],
                     "dispatch_utc": evs[0][1].get("dispatch_utc", "")})
    os.makedirs(OUT, exist_ok=True)
    json.dump({**cmap, "checkedCodeFilesDigest": digest, "digest_rule": "0x + SHA-256(canonical JSON of {schema, files}) (sorted keys, no spaces)",
               "source": "configs/production_v2.json code_sha256 (config digest 97ecbc21...)"},
              open(os.path.join(OUT, "code_files_map.json"), "w"), indent=1)
    with open(os.path.join(OUT, "subject_code_commitments.tsv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    by_class = collections.Counter(r["evidence_class"] for r in rows)
    rep = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "subjects": len(rows), "by_evidence_class": dict(by_class),
           "covered": sum(r["checkedCodeFilesDigest"] != "" for r in rows), "checkedCodeFilesDigest": digest,
           "registered_codeDigest_dirty_subjects": sum(r["session_dirty_tracked_files"] is True for r in rows),
           "scheduler": {"dispatch_events": len(dispatch), "halt_events": len(halts)},
           "nine_files_last_changed_in_commit": last_touch,
           "session_commits": {c: v for c, v in commit_cache.items()},
           "units": [{"run": k[0], "model": k[1], **v} for k, v in sorted(unit_ev.items())],
           "statement": "A pre-unit check attests the on-disk files at dispatch time; it is not remote attestation of runtime execution. "
                        "not_established subjects keep only the registered codeDigest; their commit-level file hashes match but uncommitted "
                        "changes at run time cannot be excluded.",
           "outputs_sha256": {"subject_code_commitments.tsv": hashlib.sha256(open(os.path.join(OUT, "subject_code_commitments.tsv"), "rb").read()).hexdigest()}}
    json.dump(rep, open(os.path.join(OUT, "report.json"), "w"), indent=1)
    print(json.dumps({k: rep[k] for k in ("subjects", "by_evidence_class", "covered", "checkedCodeFilesDigest", "registered_codeDigest_dirty_subjects", "scheduler")}))


if __name__ == "__main__":
    main()
