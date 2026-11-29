"""Optional bounded truncation-rescue PILOT (configs/truncation_rescue_v1.json). Separately versioned; never touches the primary corpus.

  select   CPU: draw the predeclared stratified pilot from the 418 truncated primary generations (identifiers only) and write
           results/truncation_rescue_v1/selection.csv
  run      GPU (one of GPUs 0-1 via CUDA_VISIBLE_DEVICES): regenerate ONLY the selected jobs of one model with the frozen runner
           (scripts/run_inference.py, unchanged) and max_new_tokens from the config, into results/runs/trunc_rescue_v1/ (gitignored
           generations; ledger and sessions kept). The primary 1,536-token records are only read; their missing outputs are never filled.
  analyze  CPU: per cell, completion within the larger cap, parse status, extra generated tokens and wall time, and the predeclared
           decision on whether a full rescue would be justified; writes results/truncation_rescue_v1/summary.json
Usage: python3 -I scripts/run_truncation_rescue.py select | analyze
       CUDA_VISIBLE_DEVICES=0 python -I scripts/run_truncation_rescue.py run --model M
"""
import argparse
import collections
import csv
import hashlib
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
CFG = os.path.join(ROOT, "configs/truncation_rescue_v1.json")
OUT = os.path.join(ROOT, "results/truncation_rescue_v1")
EXP = "trunc_rescue_v1"


def truncated():
    rows = [r for r in csv.DictReader(open(os.path.join(ROOT, "results/analysis/publication_v1/inventory.csv")))
            if r["parse_status"] == "truncated" or r["generation_status"] == "hit_token_limit"]
    return sorted(rows, key=lambda r: (r["model"], r["task"], int(r["lecture"]), int(r["slide"])))


def select(cfg):
    rows = truncated()
    cells = collections.defaultdict(list)
    for r in rows:
        cells[(r["model"], r["task"])].append(r)
    n, floor = cfg["n_pilot"], cfg["floor_per_cell"]
    quota = {c: floor for c in cells}
    rest = n - floor * len(cells)
    big = {c: len(v) for c, v in cells.items() if len(v) > floor}
    tot = sum(big.values())
    for c in big:
        quota[c] += int(rest * big[c] / tot)
    order = sorted(big, key=lambda c: -(rest * big[c] / tot - int(rest * big[c] / tot)))
    i = 0
    while sum(quota.values()) < n:
        quota[order[i % len(order)]] += 1
        i += 1
    rng = random.Random(cfg["seed"])
    out = []
    for c in sorted(cells):
        for r in sorted(rng.sample(cells[c], min(quota[c], len(cells[c]))), key=lambda r: (int(r["lecture"]), int(r["slide"]))):
            out.append({"model": r["model"], "task": r["task"], "lecture": r["lecture"], "slide": r["slide"],
                        "primary_generated_tokens": r["generated_token_count"], "primary_output_sha256": r["output_sha256"],
                        "cell_N": len(cells[c]), "cell_n": quota[c], "pi": round(quota[c] / len(cells[c]), 6)})
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "selection.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print(json.dumps({"truncated_total": len(rows), "cells": {f"{m}|{t}": len(v) for (m, t), v in sorted(cells.items())},
                      "pilot": len(out), "quota": {f"{m}|{t}": q for (m, t), q in sorted(quota.items())}}, indent=1))


def run(cfg, model):
    vis = os.environ.get("CUDA_VISIBLE_DEVICES", "")
    if not vis or any(g.strip() not in cfg["allowed_gpus"] for g in vis.split(",")):
        sys.exit(f"CUDA_VISIBLE_DEVICES={vis!r}: only GPUs {cfg['allowed_gpus']} may be used")
    sel = [r for r in csv.DictReader(open(os.path.join(OUT, "selection.csv"))) if r["model"] == model]
    jobs = sorted({(int(r["lecture"]), int(r["slide"]), r["task"]) for r in sel})
    sys.path.insert(0, HERE)
    import run_inference as R
    R.jobs_for = lambda lectures: [j for j in jobs if j[0] in lectures]
    sys.argv = ["run_inference.py", "--model", model, "--exp-id", EXP, "--lectures", *sorted({str(j[0]) for j in jobs}),
                "--max-new-tokens", str(cfg["max_new_tokens"])]
    R.main()


def analyze(cfg):
    sel = list(csv.DictReader(open(os.path.join(OUT, "selection.csv"))))
    by = collections.defaultdict(list)
    for r in sel:
        p = os.path.join(ROOT, "results/runs", EXP, "generations", r["model"].replace("/", "__"), f"L{r['lecture']}_S{r['slide']}_{r['task']}.json")
        if not os.path.exists(p):
            by[(r["model"], r["task"])].append({"status": "not_run"})
            continue
        g = json.load(open(p))
        by[(r["model"], r["task"])].append({"generation_status": g["generation_status"], "parse_status": (g.get("parse") or {}).get("status"),
                                            "tokens": g["generated_token_count"], "primary_tokens": int(r["primary_generated_tokens"] or 0),
                                            "seconds": g.get("generate_seconds"), "max_repeat": g.get("diag_max_repeat")})
    cells = {}
    for (m, t), xs in sorted(by.items()):
        ran = [x for x in xs if "generation_status" in x]
        ok = [x for x in ran if x["generation_status"] == "completed_eos" and x["parse_status"] in ("ok_nonempty", "ok_empty")]
        cells[f"{m}|{t}"] = {"n_selected": len(xs), "n_run": len(ran), "completed_within_cap": sum(x["generation_status"] == "completed_eos" for x in ran),
                             "eligible_after_rescue": len(ok), "still_hit_cap": sum(x["generation_status"] == "hit_token_limit" for x in ran),
                             "parse_status": dict(collections.Counter(x["parse_status"] for x in ran)),
                             "extra_tokens_mean": (sum(x["tokens"] - x["primary_tokens"] for x in ran) / len(ran)) if ran else None,
                             "generate_seconds_total": sum(x["seconds"] or 0 for x in ran),
                             "full_rescue_justified": (len(ok) / len(ran) >= cfg["decision_rule"]["min_eligible_share"]) if ran else None}
    rep = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "config": os.path.relpath(CFG, ROOT),
           "config_sha256": hashlib.sha256(open(CFG, "rb").read()).hexdigest(), "max_new_tokens": cfg["max_new_tokens"], "cells": cells,
           "decision_rule": cfg["decision_rule"], "selection_effects": cfg["selection_effects"],
           "statement": "Separately versioned pilot. The primary corpus and its 1,536-token missingness are unchanged; rescued outputs are never "
                        "substituted into primary analyses."}
    json.dump(rep, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
    print(json.dumps(rep, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["select", "run", "analyze"])
    ap.add_argument("--model")
    a = ap.parse_args()
    cfg = json.load(open(CFG))
    {"select": lambda: select(cfg), "run": lambda: run(cfg, a.model), "analyze": lambda: analyze(cfg)}[a.cmd]()


if __name__ == "__main__":
    main()
