"""Phase A (no GPU, no inference): recompute from the on-disk ledgers and records the counts the new-submission manuscript cites.

  A1  Qwen3-VL preprocessing: cached snapshot config vs. upstream (files fetched separately into --upstream), the installed
      transformers mapping, and the preprocessing block recorded in every Qwen3-VL generation record.
  A2  model-lecture units: production (prod_v2) and qualification (qual_L18_v1_1), from ledgers, with record counts.
  A4  sensitivity schedule: every pre-registered (condition, model) unit of scripts/run_sensitivity.py CONDITIONS, with ledgered
      `end` events vs. expected records (core 69 slides x 2 tasks; sampling subset 23 x 2) and open `start` events.

Reads only; writes results/submission_evidence/v1/{qwen3_preprocessing.json, unit_ledger.json, sensitivity_grid.csv}.
Usage: python3 -I scripts/verify_submission_ledgers.py [--upstream DIR]
"""
import argparse
import csv
import glob
import hashlib
import json
import os
import re
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "results/submission_evidence/v1")
QWEN3 = "Qwen/Qwen3-VL-4B-Instruct"
SNAP = os.path.join(os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface")), "models--Qwen--Qwen3-VL-4B-Instruct/snapshots/ebb281ec70b05090aa6165b016eac8ec08e71b17")
TF = os.environ.get("TRANSFORMERS_SRC", "")  # site-packages/transformers of the inference environment
CFG_FILES = ("preprocessor_config.json", "video_preprocessor_config.json", "chat_template.json", "config.json")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def ledger_counts(path):
    ends, starts = set(), {}
    for line in open(path):
        e = json.loads(line)
        if e["event"] == "start":
            starts[e["attempt_id"]] = e["job"]
        elif e["event"] == "end":
            ends.add(e["job"])
            starts.pop(e["attempt_id"], None)
    open_jobs = sorted(j for j in starts.values() if j not in ends)
    return ends, open_jobs


def a1(upstream):
    files = {}
    for f in CFG_FILES:
        row = {"cached_sha256": sha(os.path.join(SNAP, f))}
        if upstream and os.path.exists(os.path.join(upstream, f)):
            row["upstream_sha256"] = sha(os.path.join(upstream, f))
            row["identical"] = row["upstream_sha256"] == row["cached_sha256"]
        files[f] = row
    pre = json.load(open(os.path.join(SNAP, "preprocessor_config.json")))
    src = open(os.path.join(TF, "models/auto/image_processing_auto.py")).read()
    m = re.search(r'\("qwen3_vl", \(([^)]*)\)\)', src)
    di = json.load(open(glob.glob(TF + "-*.dist-info/direct_url.json")[0])) if glob.glob(TF + "-*.dist-info/direct_url.json") else {}
    recs, combos, bad = 0, {}, []
    for f in sorted(glob.glob(os.path.join(ROOT, "results/runs/*/L*/generations/Qwen__Qwen3-VL-4B-Instruct/*.json"))
                    + glob.glob(os.path.join(ROOT, "results/runs/*/generations/Qwen__Qwen3-VL-4B-Instruct/*.json"))):
        d = json.load(open(f))
        p = d.get("preprocessing", {})
        recs += 1
        run = os.path.relpath(f, ROOT).split("/")[2]
        k = f"{run}|{d.get('revision')}|{p.get('image_processor')}|patch={p.get('patch_size')}|merge={p.get('merge_size')}|size={p.get('size')}"
        combos[k] = combos.get(k, 0) + 1
        g = p.get("image_grid_thw")
        if g:
            n = g[0][0] * g[0][1] * g[0][2]
            if p.get("image_tokens") != n // 4 or p.get("pixel_values_shape") != [n, 3 * 2 * 16 * 16]:
                bad.append(os.path.relpath(f, ROOT))
    return {
        "snapshot": SNAP, "revision": os.path.basename(SNAP), "files": files,
        "preprocessor_config": pre,
        "processor_class_in_config": pre.get("processor_class"), "image_processor_type_in_config": pre.get("image_processor_type"),
        "transformers_version": "5.0.0.dev0", "transformers_git_commit": di.get("vcs_info", {}).get("commit_id"),
        "transformers_auto_mapping_qwen3_vl": m.group(1) if m else None,
        "transformers_mapping_source": "transformers/models/auto/image_processing_auto.py",
        "runner_code": "scripts/pilot_infer.py HFRunner: AutoProcessor.from_pretrained(snapshot); proc.apply_chat_template(...); proc(text, images); "
                       "no override of size/min_pixels/max_pixels in the primary runs (scripts/run_inference.py imports it unchanged)",
        "qwen3_generation_records": recs, "record_preprocessing_combinations": combos,
        "records_with_inconsistent_token_or_patch_shape": bad,
        "consistency_rule": "image_tokens == T*H*W/4 (merge 2x2) and pixel_values_shape == [T*H*W, 3*2*16*16] (patch 16, temporal 2)",
        "conclusion": None,
    }


def a2():
    units, recs = [], 0
    for run in sorted(glob.glob(os.path.join(ROOT, "results/runs/prod_v2/L*"))) + [os.path.join(ROOT, "results/runs/qual_L18_v1_1")]:
        lec = 18 if run.endswith("qual_L18_v1_1") else int(run.rsplit("L", 1)[1])
        for lp in sorted(glob.glob(os.path.join(run, "ledger", "*.jsonl"))):
            ends, open_jobs = ledger_counts(lp)
            n = len(glob.glob(os.path.join(run, "generations", os.path.basename(lp)[:-6], "*.json")))
            units.append({"run": os.path.relpath(run, ROOT), "lecture": lec, "model": os.path.basename(lp)[:-6].replace("__", "/", 1),
                          "phase": "qualification" if lec == 18 else "production", "ended_jobs": len(ends), "record_files": n,
                          "open_jobs": open_jobs})
            recs += n
    prod = [u for u in units if u["phase"] == "production"]
    qual = [u for u in units if u["phase"] == "qualification"]
    return {"units": units, "n_units_total": len(units), "n_production_units": len(prod),
            "n_production_lectures": len({u["lecture"] for u in prod}), "n_qualification_units": len(qual),
            "qualification_lectures": sorted({u["lecture"] for u in qual}), "n_models": len({u["model"] for u in units}),
            "records_production": sum(u["record_files"] for u in prod), "records_qualification": sum(u["record_files"] for u in qual),
            "records_total": recs, "units_with_open_jobs": [u["run"] + ":" + u["model"] for u in units if u["open_jobs"]]}


def a4():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    src = open(os.path.join(ROOT, "scripts/run_sensitivity.py")).read()
    ns = {}
    exec(src[src.index("INTERNVL, QWEN2"):src.index("\n\n\ndef apply_hf_overrides")], ns)   # the CONDITIONS table only
    samp = json.load(open(os.path.join(ROOT, "configs/sensitivity_sample_v1.json")))
    deferred = {(d["run"], d["model"]) for d in json.load(open(os.path.join(ROOT, "configs/sensitivity_deferred_v1.json")))["deferred"]}
    rows = []
    for cond, models in ns["CONDITIONS"].items():
        subset = "sampling_subset" if cond.startswith("sample_") else "core"
        exp = 2 * len(samp[subset])   # slides in the pre-registered subset x 2 tasks
        for m in sorted(models):
            lp = os.path.join(ROOT, "results/runs/sens_v1", cond, subset, "ledger", m.replace("/", "__") + ".jsonl")
            ends, open_jobs = ledger_counts(lp) if os.path.exists(lp) else (set(), [])
            n = len(ends)
            st = "complete" if n == exp and not open_jobs else ("deferred_partial" if n else "deferred_not_started")
            rows.append({"condition": cond, "subset": subset, "model": m, "records_expected": exp, "records_ended": n,
                         "open_jobs": ";".join(open_jobs), "status": st,
                         "declared_deferred": (f"{cond}/{subset}", m) in deferred, "ledger_exists": os.path.exists(lp)})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--upstream", default=os.path.join(ROOT, "export/generated/phaseA/upstream"))
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    q = a1(a.upstream)
    ok = (all(r.get("identical") for r in q["files"].values()) and not q["records_with_inconsistent_token_or_patch_shape"]
          and q["image_processor_type_in_config"] in (q["transformers_auto_mapping_qwen3_vl"] or "")
          and all(k.split("|")[2] == "Qwen2VLImageProcessorFast" for k in q["record_preprocessing_combinations"]))
    q["conclusion"] = ("consistent: the cached revision equals the upstream files, Qwen3VLProcessor officially uses a Qwen2VL image processor "
                       "class (transformers auto mapping), and every Qwen3-VL record used it at patch 16 / merge 2 with consistent shapes; "
                       "no rerun needed") if ok else "INCONSISTENT: see fields"
    q["generated_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    json.dump(q, open(os.path.join(OUT, "qwen3_preprocessing.json"), "w"), indent=1)
    u = a2()
    json.dump(u, open(os.path.join(OUT, "unit_ledger.json"), "w"), indent=1)
    rows = a4()
    with open(os.path.join(OUT, "sensitivity_grid.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    st = {s: sum(r["status"] == s for r in rows) for s in ("complete", "deferred_partial", "deferred_not_started")}
    print(json.dumps({"A1_ok": ok, "qwen3_records": q["qwen3_generation_records"], "units": u["n_units_total"],
                      "production_units": u["n_production_units"], "qualification_units": u["n_qualification_units"],
                      "records": u["records_total"], "sensitivity_units": len(rows), **st}))


if __name__ == "__main__":
    main()
