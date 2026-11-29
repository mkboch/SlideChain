"""Integrity audit of the sensitivity / reproducibility runs (results/runs/sens_v1, docs/21, docs/25). Read-only.

Per run directory <condition>/<subset> and model:
  condition  sens_condition_<model>.json: condition == directory, overrides == run_sensitivity.CONDITIONS (pre-registered),
             frozen_runner_sha256 == scripts/run_inference.py now, wrapper_sha256 == scripts/run_sensitivity.py now
  ledger     scripts/audit_ledger.py; the only accepted problem is an open start declared in configs/sensitivity_deferred_v1.json
  records    the frozen per-record checks of scripts/audit_dataset.check_record (identity, revision, inputs vs source manifest, ids/answer
             hashes, token count, stop consistency, frozen parser re-run == stored parse), with the condition's prompt-spec hash
  scope      every record key is in the pre-registered sample (configs/sensitivity_sample_v1.json, subset x tasks); no duplicates
  applied    replay / sampling: input_ids identical to the primary record; B1 / B2: input tokens <= primary and InternVL max_num == override;
             prompt_v1_1p: rendered prompt differs from the primary record
  complete   records == |subset| x 2, unless declared deferred with the same records_done
Coverage: every (condition, model) pre-registered in CONDITIONS is complete, deferred (declared) or reported as not run.
Frozen primary: every file in results/production/freeze_v1/analysis_input_manifest.tsv re-hashed; manifest SHA-256 == the frozen value.
Usage: python3 -I scripts/audit_sensitivity.py results/runs/sens_v1 results/sensitivity/v1/sensitivity_audit.json
"""
import collections
import glob
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "src"))
from audit_dataset import TASKS, check_record, load_manifest  # noqa: E402
from run_sensitivity import CONDITIONS  # noqa: E402

FREEZE_MANIFEST_SHA = "574ec5035c9f3420f50b78d9704aad5b030a38f0127369e86213acd8cff0bf62"
PRIMARY_RUNS = ["results/runs/qual_L18_v1_1"] + sorted(glob.glob(os.path.join(ROOT, "results/runs/prod_v2/L*")))


def fsha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def subset_of(cond):
    return "sampling_subset" if cond.startswith("sample_") else "core"


def primary_records():
    out = {}
    for run in PRIMARY_RUNS:
        for f in glob.glob(os.path.join(ROOT, run, "generations", "*", "L*.json")):
            r = json.load(open(f))
            out[(r["lecture"], r["slide"], r["model"], r["task"])] = r
    return out


def check_frozen_primary():
    d = os.path.join(ROOT, "results/production/freeze_v1")
    man = os.path.join(d, "analysis_input_manifest.tsv")
    bad, n = [], 0
    for line in open(man).read().splitlines()[1:]:
        h, _, rel = line.split("\t")
        n += 1
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p) or fsha(p) != h:
            bad.append(rel)
    return {"manifest_sha256": fsha(man), "manifest_sha256_expected": FREEZE_MANIFEST_SHA, "files_checked": n, "files_changed": bad,
            "ok": fsha(man) == FREEZE_MANIFEST_SHA and not bad}


def main(sens, out):
    cfg = json.load(open(os.path.join(ROOT, "configs/production_v2.json")))
    sample = json.load(open(os.path.join(ROOT, "configs/sensitivity_sample_v1.json")))
    decl = json.load(open(os.path.join(ROOT, "configs/sensitivity_deferred_v1.json")))
    open_ok = {(d["run"], d["model"]): set(d["open_start_jobs"]) for d in decl["interrupted"]}
    deferred = {(d["run"], d["model"]): d for d in decl["deferred"]}
    runner_sha, wrapper_sha = fsha(os.path.join(ROOT, "scripts/run_inference.py")), fsha(os.path.join(ROOT, "scripts/run_sensitivity.py"))
    man, transcripts, prim = load_manifest(), {}, primary_records()
    units, seen = [], set()
    for cdir in sorted(glob.glob(os.path.join(sens, "*", "*"))):
        if not os.path.isdir(os.path.join(cdir, "ledger")):
            continue
        cond, subset = cdir.split(os.sep)[-2:]
        run = f"{cond}/{subset}"
        lres = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts/audit_ledger.py"), cdir], capture_output=True, text=True)
        lrep = json.loads(lres.stdout)["models"]
        pairs = {tuple(x) for x in sample[subset]}
        for lp in sorted(glob.glob(os.path.join(cdir, "ledger", "*.jsonl"))):
            msafe = os.path.basename(lp)[:-6]
            model = msafe.replace("__", "/", 1)
            seen.add((cond, model))
            p = collections.defaultdict(list)
            # condition file
            cf = os.path.join(cdir, f"sens_condition_{msafe}.json")
            c = json.load(open(cf)) if os.path.exists(cf) else {}
            if c.get("condition") != cond or cond not in CONDITIONS or c.get("overrides") != CONDITIONS[cond].get(model):
                p["condition: file missing or overrides != pre-registered"].append(run)
            if c.get("frozen_runner_sha256") != runner_sha:
                p["condition: frozen runner changed since run"].append(run)
            if c.get("wrapper_sha256") != wrapper_sha:
                p["condition: wrapper changed since run"].append(run)
            ov = CONDITIONS.get(cond, {}).get(model, {})
            # ledger
            lp_rep = lrep.get(msafe, {})
            allowed = open_ok.get((run, model), set())
            for prob in lp_rep.get("problems", []):
                job = prob.split(":")[0]
                if not (prob.endswith("0 closing events") and job in allowed):
                    p["ledger: " + prob].append(run)
            if lp_rep.get("temp_files"):
                p["ledger: temp files"].append(run)
            # records
            prompt_sha = fsha(os.path.join(ROOT, ov["prompt_spec"])) if "prompt_spec" in ov else cfg["code_sha256"][cfg["prompt_spec"]]
            keys, applied = set(), collections.Counter()
            for path in sorted(glob.glob(os.path.join(cdir, "generations", msafe, "L*.json"))):
                r = json.load(open(path))
                rel = os.path.relpath(path, ROOT)
                k = (r.get("lecture"), r.get("slide"), r.get("model"), r.get("task"))
                if k in keys:
                    p["scope: duplicate key"].append(rel)
                keys.add(k)
                if (k[0], k[1]) not in pairs or k[3] not in TASKS or k[2] != model:
                    p["scope: record outside the pre-registered sample"].append(rel)
                if r.get("exp_id") != f"sens_v1/{run}":
                    p["identity: exp_id"].append(rel)
                for msg in check_record(path, r, cfg, prompt_sha, man, transcripts):
                    p[msg].append(rel)
                q = prim.get(k)
                if q is None:
                    p["applied: no primary record"].append(rel)
                    continue
                if cond == "replay" or cond.startswith("sample_"):
                    ok = r.get("input_ids_sha256") == q.get("input_ids_sha256")
                elif cond in ("B1_matched_medium", "B2_low"):
                    ok = (r.get("input_token_count") or 0) <= (q.get("input_token_count") or 0)
                    if "internvl_max_num" in ov:
                        ok &= (r.get("preprocessing") or {}).get("max_num") == ov["internvl_max_num"]
                    applied["input_tokens_reduced"] += (r.get("input_token_count") or 0) < (q.get("input_token_count") or 0)
                elif cond == "prompt_v1_1p":
                    ok = r.get("rendered_prompt") != q.get("rendered_prompt")
                else:
                    ok = False
                if not ok:
                    p["applied: condition not reflected in record"].append(rel)
                applied["records_checked"] += 1
            exp_n = 2 * len(pairs)
            d = deferred.get((run, model))
            if len(keys) != exp_n and not (d and d["records_done"] == len(keys) and d["records_expected"] == exp_n):
                p[f"complete: {len(keys)}/{exp_n} records and not declared deferred"].append(run)
            units.append({"run": run, "model": model, "records": len(keys), "expected": exp_n,
                          "status": "complete" if len(keys) == exp_n else ("deferred_partial" if d else "incomplete"),
                          "final_records_by_attempt_number": lp_rep.get("final_records_by_attempt_number"),
                          "declared_open_starts": sorted(allowed), "applied": dict(applied),
                          "problems": {m: v[:10] for m, v in p.items()}, "n_problems": sum(len(v) for v in p.values())})
    coverage = []
    for cond, ms in CONDITIONS.items():
        for model in ms:
            run = f"{cond}/{subset_of(cond)}"
            st = next((u["status"] for u in units if u["run"] == run and u["model"] == model), None)
            if st is None:
                st = "deferred_not_started" if (run, model) in deferred else "not_run"
            coverage.append({"condition": cond, "model": model, "status": st})
    frozen = check_frozen_primary()
    rep = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sens_root": sens,
           "script_sha256": fsha(os.path.abspath(__file__)), "deferred_declaration_sha256": fsha(os.path.join(ROOT, "configs/sensitivity_deferred_v1.json")),
           "n_units": len(units), "n_records": sum(u["records"] for u in units), "n_problems": sum(u["n_problems"] for u in units),
           "coverage": coverage, "coverage_counts": dict(collections.Counter(c["status"] for c in coverage)),
           "frozen_primary": frozen, "units": units}
    rep["ok"] = rep["n_problems"] == 0 and frozen["ok"] and not any(c["status"] in ("not_run", "incomplete") for c in coverage)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(rep, open(out, "w"), indent=1)
    for u in units:
        print(f"{u['run']:40s} {u['model']:42s} {u['records']:4d}/{u['expected']:<4d} {u['status']:17s} problems={u['n_problems']}")
    print("coverage:", rep["coverage_counts"], "| frozen primary ok:", frozen["ok"], f"({frozen['files_checked']} files) | ok:", rep["ok"])
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
