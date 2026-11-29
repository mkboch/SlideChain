"""Preselect a separately labelled expert PILOT (second-phase subsample) from the 161 analysis slides of
annotations/sampling_manifest_FINAL.csv. Identifiers and design variables only: no slide content, no model output, no label is read.

Phase 1 (existing): stratified by lecture x content type, implicit stratification on the failure/dispersion stratum; pi1 = inclusion_prob.
Phase 2 (this script): cells = content_type x failure flag (dispersion_stratum == 'failure' or not); n = 48 allocated proportionally to
the phase-1 cell counts by largest remainder with a floor of 2 per non-empty cell; simple random sampling without replacement inside each
cell (seed 20261101). pi2 = n_h / N_h; overall inclusion probability pi = pi1 * pi2 (> 0 for every frame slide that was in phase 1).
The pilot is preliminary: it is not a substitute for the full double-annotated sample.
Writes annotations/expert_pilot_manifest_v1.csv and annotations/expert_pilot_audit_v1.json.
Usage: python3 -I scripts/select_expert_pilot.py
"""
import collections
import csv
import json
import os
import random

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SRC = os.path.join(ROOT, "annotations/sampling_manifest_FINAL.csv")
N_PILOT, SEED, FLOOR = 48, 20261101, 2


def main():
    rows = [r for r in csv.DictReader(open(SRC)) if r["role"] == "analysis"]
    cell = lambda r: (r["content_type"], "failure" if r["dispersion_stratum"] == "failure" else "non_failure")  # noqa: E731
    cells = collections.defaultdict(list)
    for r in sorted(rows, key=lambda r: (int(r["lecture"]), int(r["slide"]))):
        cells[cell(r)].append(r)
    N = len(rows)
    quota = {c: max(FLOOR, int(N_PILOT * len(v) / N)) for c, v in cells.items()}
    rem = sorted(cells, key=lambda c: -(N_PILOT * len(cells[c]) / N - int(N_PILOT * len(cells[c]) / N)))
    i = 0
    while sum(quota.values()) < N_PILOT:
        quota[rem[i % len(rem)]] += 1
        i += 1
    while sum(quota.values()) > N_PILOT:     # trim the largest cells if floors overshoot
        c = max(quota, key=lambda c: quota[c] - FLOOR)
        quota[c] -= 1
    rng = random.Random(SEED)
    out = []
    for c in sorted(cells):
        pick = rng.sample(cells[c], min(quota[c], len(cells[c])))
        for r in sorted(pick, key=lambda r: (int(r["lecture"]), int(r["slide"]))):
            pi1, pi2 = float(r["inclusion_prob"]), quota[c] / len(cells[c])
            out.append({"role": "pilot_preliminary", "lecture": r["lecture"], "slide": r["slide"], "content_type": r["content_type"],
                        "phase1_dispersion_stratum": r["dispersion_stratum"], "phase2_cell": "|".join(c), "pi1": pi1,
                        "pi2": round(pi2, 6), "pi": round(pi1 * pi2, 6), "design_weight": round(1 / (pi1 * pi2), 4), "seed": SEED})
    out.sort(key=lambda r: (int(r["lecture"]), int(r["slide"])))
    with open(os.path.join(ROOT, "annotations/expert_pilot_manifest_v1.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    # audit: coverage and 1/pi-weighted shares vs the 1,117-slide frame (Hajek)
    W = sum(r["design_weight"] for r in out)
    share = lambda key: {k: round(sum(r["design_weight"] for r in out if key(r) == k) / W, 3) for k in sorted({key(r) for r in out})}  # noqa: E731
    audit = {"n_pilot": len(out), "seed": SEED, "phase2_cells": {"|".join(c): {"N_h": len(v), "n_h": quota[c]} for c, v in sorted(cells.items())},
             "lectures_covered": len({r["lecture"] for r in out}), "failure_stratum_slides": sum(r["phase1_dispersion_stratum"] == "failure" for r in out),
             "min_pi": min(r["pi"] for r in out), "max_pi": max(r["pi"] for r in out), "sum_weights_est_frame_size": round(W, 1),
             "weighted_content_type_share": share(lambda r: r["content_type"]),
             "unweighted_content_type_share": {k: round(v / len(out), 3) for k, v in sorted(collections.Counter(r["content_type"] for r in out).items())},
             "weighted_failure_share": share(lambda r: r["phase1_dispersion_stratum"] == "failure"),
             "statement": "Preliminary pilot. Sample-level results are reported unweighted; corpus-level estimates use 1/pi (Hajek) with lecture-clustered "
                          "uncertainty. Not a substitute for the full 161-slide double annotation."}
    json.dump(audit, open(os.path.join(ROOT, "annotations/expert_pilot_audit_v1.json"), "w"), indent=1)
    print(json.dumps(audit, indent=1))


if __name__ == "__main__":
    main()
