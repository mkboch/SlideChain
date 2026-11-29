"""Before/after detection matrix (v3 = v2 unchanged + transparency-log rows), with unchanged trust assumptions per backend.

Reads results/baselines/detection_matrix_local.json (detection-matrix-v2: B1-B4, K0/K1) and results/tlog/detection_matrix_tlog.json
(B5 operator-served log, B5s log files in attacker storage; K0/K1/K_witness_hypothetical). Writes
results/baselines/detection_matrix_v3_with_tlog.{json,csv}: every cell, plus for each (attack, knowledge level) the full list of backends
that detect or prevent it (no selection). K_witness_hypothetical exists only for B5/B5s: the B4 analogue (an independently operated
chain) was not run, and B1-B3 have no witness. Optional --v2-rerun FILE checks that a fresh run of the v2 harness gives identical cells.
Usage: python3 -I scripts/build_detection_matrix_v3.py [--v2-rerun FILE]
"""
import argparse
import csv
import json
import os
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
K = ["K0_publisher_only", "K1_with_prior_checkpoint", "K_witness_hypothetical"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v2-rerun")
    a = ap.parse_args()
    v2p = os.path.join(ROOT, "results/baselines/detection_matrix_local.json")
    v2 = json.load(open(v2p))
    tl = json.load(open(os.path.join(ROOT, "results/tlog/detection_matrix_tlog.json")))
    rerun = None
    if a.v2_rerun:
        r = json.load(open(a.v2_rerun))["matrix"]
        rerun = {"file": a.v2_rerun, "identical_cells": r == v2["matrix"]}
    matrix = {b: {at: {**cells, "K_witness_hypothetical": "n/a"} for at, cells in rows.items()} for b, rows in v2["matrix"].items()}
    for b, rows in tl["matrix"].items():
        matrix[b] = rows
    attacks = list(v2["matrix"]["B4_versioned_registry_private_local_chain"])
    who = {}
    rows = []
    for at in attacks:
        for k in K:
            det = [b for b in matrix if at in matrix[b] and matrix[b][at].get(k, "n/a").startswith(("DETECTED", "PREVENTED"))]
            nd = [b for b in matrix if at in matrix[b] and matrix[b][at].get(k) == "NOT_DETECTED"]
            who[f"{at}|{k}"] = {"detect_or_prevent": det, "not_detected": nd}
        for b in matrix:
            if at in matrix[b]:
                rows.append({"attack": at, "backend": b, **{k: matrix[b][at].get(k, "n/a") for k in K}})
    out = {"schema": "detection-matrix-v3", "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "inputs": {"v2": os.path.relpath(v2p, ROOT), "tlog": "results/tlog/detection_matrix_tlog.json"}, "v2_rerun_check": rerun,
           "trust_anchors": {**v2["trust_anchors"], **{b: tl["trust_anchors"] for b in tl["matrix"]}},
           "identities": tl["identities"], "scopes": tl["scopes"],
           "notes": ["B1-B4 cells are detection-matrix-v2, unchanged; K_witness_hypothetical is n/a for them (no witness; the B4 analogue, an "
                     "independently operated chain, was not run).",
                     "K_witness_hypothetical: the witness was a separate process and key under the same operator and host; the column states what a "
                     "verifier would observe IF it were independent, not measured external trust.",
                     "B5s differs from B5 only for A2-A4 (log files in attacker storage, as B2/B3)."],
           "matrix": matrix, "who_detects": who}
    json.dump(out, open(os.path.join(ROOT, "results/baselines/detection_matrix_v3_with_tlog.json"), "w"), indent=1)
    with open(os.path.join(ROOT, "results/baselines/detection_matrix_v3_with_tlog.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["attack", "backend", *K])
        w.writeheader()
        w.writerows(rows)
    print(json.dumps({"backends": list(matrix), "attacks": len(attacks), "v2_rerun_check": rerun}))


if __name__ == "__main__":
    main()
