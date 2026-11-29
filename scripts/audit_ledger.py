"""Audit a run directory: every expected job has exactly one final record whose SHA-256 matches the ledger; no orphan temp files;
no duplicated job outputs; attempt accounting (first-attempt vs resumed). Usage: python3 -I scripts/audit_ledger.py results/runs/<exp>"""
import collections
import glob
import hashlib
import json
import os
import sys


def main(run):
    report = {"run": run, "models": {}}
    ok_all = True
    for lp in sorted(glob.glob(os.path.join(run, "ledger", "*.jsonl"))):
        m = os.path.basename(lp)[:-6]
        evs = [json.loads(l) for l in open(lp)]
        gdir = os.path.join(run, "generations", m)
        outputs = {os.path.basename(p)[:-5]: p for p in glob.glob(os.path.join(gdir, "*.json"))}
        tmps = glob.glob(os.path.join(gdir, "*.tmp.*"))
        by_job = collections.defaultdict(list)
        for e in evs:
            by_job[e["job"]].append(e)
        problems, attempts, final_attempt = [], collections.Counter(), collections.Counter()
        for job, es in by_job.items():
            starts = [e for e in es if e["event"] == "start"]
            closers = [e for e in es if e["event"] in ("end", "recovered_on_resume")]
            interrupted = [e for e in es if e["event"] == "interrupted_detected"]
            attempts[len(starts)] += 1
            if len(closers) != 1:
                problems.append(f"{job}: {len(closers)} closing events")
                continue
            if job not in outputs:
                problems.append(f"{job}: no output file")
                continue
            rec = json.load(open(outputs[job]))
            if hashlib.sha256(open(outputs[job], "rb").read()).hexdigest() != closers[0]["output_sha256"]:
                problems.append(f"{job}: output sha mismatch")
            if rec.get("attempt_id") != closers[0]["attempt_id"]:
                problems.append(f"{job}: output attempt_id != ledger")
            if len(starts) != len(interrupted) + 1:
                problems.append(f"{job}: starts={len(starts)} interrupted={len(interrupted)}")
            final_attempt[rec.get("attempt_number")] += 1
        orphans = sorted(set(outputs) - set(by_job))
        if orphans:
            problems.append(f"outputs without ledger: {orphans[:5]}")
        report["models"][m] = {"jobs_in_ledger": len(by_job), "output_files": len(outputs), "temp_files": len(tmps),
                               "jobs_by_n_starts": dict(attempts), "final_records_by_attempt_number": dict(final_attempt),
                               "problems": problems}
        ok_all &= not problems and not tmps
    report["ok"] = ok_all
    print(json.dumps(report, indent=1))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
