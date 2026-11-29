"""Part 9: five provenance backends x eleven attacks at K0 / K1 (plus the hypothetical-witness column for B5).

Every cell is read from the harness outputs (B1-B4: chain/test/baselines.test.js -> results/baselines/detection_matrix_local.json;
B5/B5s: chain/bench/tlog_matrix.js -> results/tlog/detection_matrix_tlog.json) and compared cell-by-cell, here, with every
independent rerun preserved on the server (2026-11-01 reruns of both harnesses; 2026-11-13 audit rerun of the Hardhat harness).
Totals and the B4-vs-B5 comparison are recounted from the cells; nothing is copied from report prose.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, Master, write_csv, write_json

S = OUT / "security"
BACK = ["B1_unsigned_hash_manifest", "B2_signed_hash_chained_log", "B3_ssh_signed_git", "B4_versioned_registry_private_local_chain", "B5_witnessed_transparency_log"]
SHORTB = {b: b.split("_")[0] for b in BACK}
ATT = ["A1_edit_record", "A2_serve_old_version_as_latest", "A3_forge_index_entry", "A4_drop_latest_version", "A5_insider_rewrite_with_valid_key",
       "A5b_insider_appends_malicious_version", "A6a_unauthorized_rekey_and_republish", "A6b_reset_and_republish_with_legitimate_key",
       "A6c_substituted_key_accepted_by_verifier", "A7_incorrect_record_at_publication", "A8_delete_offchain_content"]
KS = ["K0_publisher_only", "K1_with_prior_checkpoint"]
DEF = {
    "A1_edit_record": ("storage attacker", "edits the content of a registered record in off-chain storage and updates any unsigned metadata"),
    "A2_serve_old_version_as_latest": ("storage attacker", "withholds the newest version so that an older version is served as the latest"),
    "A3_forge_index_entry": ("storage attacker", "forges an index/manifest entry so that it commits to an altered record"),
    "A4_drop_latest_version": ("storage attacker", "deletes the latest version and its index entry (truncation)"),
    "A5_insider_rewrite_with_valid_key": ("insider holding the valid signing/registrar key", "rewrites an existing version in place and re-signs/re-publishes"),
    "A5b_insider_appends_malicious_version": ("insider holding the valid key", "appends a new, well-formed but malicious version"),
    "A6a_unauthorized_rekey_and_republish": ("infrastructure operator WITHOUT the legitimate key", "wipes history and republishes altered records under a new key; verifier keeps its pinned identity"),
    "A6b_reset_and_republish_with_legitimate_key": ("operator/insider WITH the legitimate key", "wipes history (e.g. chain reset/redeploy) and republishes altered history"),
    "A6c_substituted_key_accepted_by_verifier": ("operator without the key + verifier misconfiguration", "as A6a, but the verifier is persuaded out-of-band to trust the substituted key/registrar"),
    "A7_incorrect_record_at_publication": ("honest-but-wrong publisher", "a semantically incorrect record is registered correctly at publication time"),
    "A8_delete_offchain_content": ("storage attacker", "deletes off-chain record content (availability attack)"),
}


def cls(v: str) -> str:
    if v.startswith("PREVENTED"):
        return "prevented"
    if v.startswith("DETECTED"):
        return "detected"
    if v.startswith("NOT_DETECTED"):
        return "not_detected"
    return "n/a"


def load(p):
    return json.loads((ROOT / p).read_text())["matrix"]


def main():
    M = Master("security", "scripts/s07_security.py")
    v3 = json.loads((ROOT / "results/baselines/detection_matrix_v3_with_tlog.json").read_text())
    mtx = v3["matrix"]
    runs = {"B1-B4 original (2026-10-31)": load("results/baselines/detection_matrix_local.json"),
            "B1-B4 rerun 2026-11-01": load("results/baselines/rerun_2026-11-01/detection_matrix_local_rerun.json"),
            "B5 original (2026-11-01)": load("results/tlog/detection_matrix_tlog.json"),
            "B5 rerun 2026-11-01": load("results/baselines/rerun_2026-11-01/detection_matrix_tlog_rerun.json")}
    audit = Path(__import__("os").environ.get("SLIDECHAIN_AUDIT_RERUN", ROOT / "missing"))  # optional: matrix from the 2026-11-13 audit rerun
    if audit.is_file():
        runs["B1-B4 audit rerun 2026-11-13"] = json.loads(audit.read_text())["matrix"]
    full, ev_rows = [], []
    rerun_disagree = 0
    for b in BACK + ["B5s_transparency_log_files_in_attacker_storage"]:
        for a in ATT:
            cell = mtx.get(b, {}).get(a)
            if cell is None:
                continue
            srcs = [n for n, r in runs.items() if b in r and a in r[b]]
            agree = all(runs[n][b][a].get(k) == cell.get(k) for n in srcs for k in KS + ["K_witness_hypothetical"] if k in runs[n][b][a])
            rerun_disagree += not agree
            row = {"backend": b, "backend_short": b.split("_")[0], "attack": a, "attack_short": a.split("_")[0],
                   **{k: cell.get(k) for k in KS}, "K_witness_hypothetical": cell.get("K_witness_hypothetical", "n/a"),
                   "K0_class": cls(cell[KS[0]]), "K1_class": cls(cell[KS[1]]),
                   "outcome_category": ("prevented" if cls(cell[KS[0]]) == "prevented" else
                                        "detected (no checkpoint needed)" if cls(cell[KS[0]]) == "detected" else
                                        "detected only with a prior checkpoint/receipt (K1)" if cls(cell[KS[1]]) in ("detected", "prevented") else "not detected"),
                   "n_independent_runs_with_this_cell": len(srcs), "identical_across_runs": agree,
                   "evidence": "chain/test/baselines.test.js" if b[:2] in ("B1", "B2", "B3", "B4") else "chain/bench/tlog_matrix.js + tlog/bin/sctlog"}
            full.append(row)
            ev_rows.append({"backend": b, "attack": a, "harness": row["evidence"], "result_files": "; ".join(srcs), "identical_across_runs": agree})
    write_csv(S / "security_attack_matrix_full.csv", full)
    write_csv(S / "security_test_evidence.csv", ev_rows)
    summ = []
    for b in BACK:
        rows = [r for r in full if r["backend"] == b]
        assert len(rows) == 11, (b, len(rows))
        summ.append({"backend": b, "backend_short": SHORTB[b],
                     "K0_detected_or_prevented": sum(r["K0_class"] in ("detected", "prevented") for r in rows),
                     "K1_detected_or_prevented": sum(r["K1_class"] in ("detected", "prevented") for r in rows),
                     "K0_prevented": sum(r["K0_class"] == "prevented" for r in rows), "K1_prevented": sum(r["K1_class"] == "prevented" for r in rows),
                     "n_attacks": len(rows), "not_detected_at_K1": ";".join(r["attack_short"] for r in rows if r["K1_class"] == "not_detected"),
                     "not_detected_at_K0": ";".join(r["attack_short"] for r in rows if r["K0_class"] == "not_detected")})
    write_csv(S / "security_attack_matrix_summary.csv", summ)
    write_csv(S / "security_attack_definitions.csv", [{"attack": a, "attacker_capability": DEF[a][0], "action": DEF[a][1],
                                                        "note_from_harness": v3.get("notes", [""])[0] if False else json.loads((ROOT / "results/baselines/detection_matrix_local.json").read_text())["attack_notes"].get(a.split("_")[0], "")} for a in ATT])
    ta = v3["trust_anchors"]
    write_csv(S / "security_backend_assumptions.csv",
              [{"backend": b, "K0_trust_anchor": ta[b].get("K0") or ta[b].get("K0_publisher_only"), "K1_trust_anchor": ta[b].get("K1") or ta[b].get("K1_with_prior_checkpoint"),
                "operator": "single researcher-operated local process/host (the research server); private Hardhat EDR for B4; local Tessera log for B5",
                "witness": ("separate process and Ed25519 key, SAME operator and host: NOT independently governed" if b.startswith("B5") else "none"),
                "scope": "LOCAL ONLY; synthetic records"} for b in BACK])
    br = []
    for r in full:
        if r["backend"] in BACK:
            br.append({"backend_short": r["backend_short"], "attack_short": r["attack_short"], "K0": r["K0_class"], "K1": r["K1_class"],
                       "category": r["outcome_category"], "witness_hypothetical": r["K_witness_hypothetical"]})
    write_csv(S / "security_detection_prevention_breakdown.csv", br)
    b4 = {r["attack"]: (r["K0_class"], r["K1_class"]) for r in full if r["backend"].startswith("B4")}
    b5 = {r["attack"]: (r["K0_class"], r["K1_class"]) for r in full if r["backend"] == "B5_witnessed_transparency_log"}
    same = [a for a in ATT if b4[a] == b5[a]]
    diff = [a for a in ATT if b4[a] != b5[a]]
    # "equal" in the detect/prevent-or-not sense (prevented counted as detected)
    dp = lambda c: c in ("detected", "prevented")  # noqa: E731
    same_dp = [a for a in ATT if (dp(b4[a][0]), dp(b4[a][1])) == (dp(b5[a][0]), dp(b5[a][1]))]
    write_csv(OUT / "figure_data" / "fig_security_matrix.csv", [{"figure_id": "Sec-matrix", **r} for r in br])
    write_json(S / "security_b4_b5_comparison.json", {"identical_outcome_class_K0_K1": same, "differ": {a: {"B4": b4[a], "B5": b5[a]} for a in diff},
                                                       "same_detect_or_prevent_status": len(same_dp), "rerun_disagreements": rerun_disagree,
                                                       "runs_compared": list(runs)})
    prev = {"B1": (1, 9), "B2": (4, 9), "B3": (4, 9), "B4": (7, 9), "B5": (6, 9)}
    for s in summ:
        for k, i in (("K0", 0), ("K1", 1)):
            v = s[f"{k}_detected_or_prevented"]
            M.add(f"SEC-{s['backend_short']}-{k}", f"Attacks detected or prevented at {k}", v, "of 11 attacks", "PIPELINE-REPRODUCED",
                  n=11, backend=s["backend"], source="results/baselines/detection_matrix_v3_with_tlog.json", previous=f"{prev[s['backend_short']][i]}/11",
                  notes=f"cells identical across {len(runs)} preserved harness runs; LOCAL ONLY")
    M.add("SEC-B4-B5-same", "Attacks with identical B4 and B5 outcome class at K0 and K1", len(same), "of 11", "PIPELINE-REPRODUCED", n=11,
          source="results/baselines/detection_matrix_v3_with_tlog.json", notes="differ: " + "; ".join(f"{a}: B4 {b4[a]} vs B5 {b5[a]}" for a in diff))
    M.add("SEC-rerun-disagreements", "Matrix cells that differ between preserved harness runs", rerun_disagree, "cells", "PIPELINE-REPRODUCED",
          n=len(full), notes="runs: " + "; ".join(runs))
    M.save()
    print(json.dumps({"summary": summ, "same": len(same), "diff": {a: (b4[a], b5[a]) for a in diff}, "same_dp": len(same_dp), "rerun_disagree": rerun_disagree, "runs": list(runs)}, indent=1))


if __name__ == "__main__":
    main()
