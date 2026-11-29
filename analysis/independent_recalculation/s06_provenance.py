"""Part 8: versioned EVM provenance history, enumerated and verified independently.

Independent checks (Python, own code):
  * every record in the history manifest re-hashed with an own canonical-json-v1 serializer (sorted keys, no whitespace);
  * commitments inside each record equal the manifest digests; v2 codeDigest recomputed from its declared formula;
  * subject/version ledger: unique subjects, contiguous version numbers, parent = previous version, kind rules;
  * every subject key and version key recomputed with an own ABI encoder + keccak-256 (pycryptodome) and compared with
    the keys READ BACK FROM CONTRACT STORAGE in the gas-ledger replay (scripts/s06a_gas_ledger_trial.mjs, fresh in-process chain).
Aggregate-verified (preserved reports): verifier results, negative controls, five matched-trial direct audits.
"""
from __future__ import annotations

import collections
import csv
import hashlib
import json
import sys
from pathlib import Path

from Crypto.Hash import keccak

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, WORK, Master, read_csv, sha256_file, write_csv, write_json

P = OUT / "provenance"
KIND = {"Initial": 0, "Revision": 1, "Correction": 2}
ZERO = "0x" + "00" * 32


def canon(v) -> str:
    if isinstance(v, dict):
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + canon(v[k]) for k in sorted(v)) + "}"
    if isinstance(v, list):
        return "[" + ",".join(canon(x) for x in v) + "]"
    if isinstance(v, float):
        raise ValueError("non-integer number in canonical record")
    return json.dumps(v, ensure_ascii=False)


def sha(b: bytes) -> str:
    return "0x" + hashlib.sha256(b).hexdigest()


def k256(b: bytes) -> str:
    h = keccak.new(digest_bits=256)
    h.update(b)
    return "0x" + h.hexdigest()


def word_uint(n: int) -> bytes:
    return int(n).to_bytes(32, "big")


def word_b32(h: str) -> bytes:
    b = bytes.fromhex(h[2:])
    assert len(b) == 32
    return b


def abi_string_tail(s: str) -> bytes:
    b = s.encode()
    return word_uint(len(b)) + b + b"\x00" * ((32 - len(b) % 32) % 32)


def slide_key(course, lecture, slide, stream):
    # abi.encode(string, uint32, uint32, string): 4 head words, dynamic tails in order
    t1 = abi_string_tail(course)
    head = word_uint(128) + word_uint(lecture) + word_uint(slide) + word_uint(128 + len(t1))
    return k256(head + t1 + abi_string_tail(stream))


def version_key(sk, rh, parent, inp, mod, prm, code, kind):
    return k256(b"".join(word_b32(x) for x in (sk, rh, parent, inp, mod, prm, code)) + word_uint(kind))


def main():
    M = Master("provenance", "scripts/s06_provenance.py")
    man = read_csv(ROOT / "results/provenance_v2/histories/manifest.tsv", "\t")
    cc = {(int(r["lecture"]), int(r["slide"]), r["model"]): r for r in read_csv(ROOT / "results/provenance_v2/code_commitments/subject_code_commitments.tsv", "\t")}
    course = json.loads((ROOT / man[0]["store_path"]).read_text())["course"]
    subj = collections.defaultdict(list)
    bad = collections.Counter()
    vkeys, last = [], {}
    for i, r in enumerate(man):
        s = (int(r["lecture"]), int(r["slide"]), r["model"])
        raw = (ROOT / r["store_path"]).read_bytes()
        rec = json.loads(raw)
        c = canon(rec).encode()
        if c != raw:
            bad["store_bytes_not_canonical"] += 1
        if sha(c) != r["record_hash"]:
            bad["record_hash_mismatch"] += 1
        if len(raw) != int(r["record_bytes"]):
            bad["record_bytes_mismatch"] += 1
        cm = rec.get("commitments", {})
        for k in ("codeDigest", "inputsDigest", "modelDigest", "promptDigest"):
            if cm.get(k) != r[k]:
                bad[f"commitment_{k}_mismatch"] += 1
        if rec.get("kind") != r["kind"]:
            bad["kind_mismatch_record_vs_manifest"] += 1
        if (rec.get("lecture"), rec.get("slide"), (rec.get("model") or {}).get("id"), rec.get("stream")) != (s[0], s[1], s[2], s[2]):
            bad["identity_mismatch"] += 1
        if rec.get("semantic_correctness") != "not_assessed":
            bad["semantic_correctness_field_not_not_assessed"] += 1
        prev = subj[s][-1] if subj[s] else None
        if int(r["version"]) != len(subj[s]) + 1:
            bad["version_not_contiguous"] += 1
        if int(r["parent_version"]) != (int(prev["version"]) if prev else 0):
            bad["parent_version_mismatch"] += 1
        if (r["kind"] == "Initial") != (int(r["version"]) == 1):
            bad["kind_rule_violation"] += 1
        if r["kind"] == "Correction":
            corr = rec.get("correction", {})
            want = sha(canon({"schema": "slidechain-code-commitment-v2", "sessionCodeDigest": prev["codeDigest"],
                              "checkedCodeFilesDigest": corr.get("checkedCodeFilesDigest")}).encode())
            if want != r["codeDigest"]:
                bad["v2_codeDigest_formula_mismatch"] += 1
            if corr.get("parent_codeDigest") != prev["codeDigest"]:
                bad["v2_parent_codeDigest_mismatch"] += 1
            if json.dumps(rec.get("tasks"), sort_keys=True) != json.dumps(json.loads((ROOT / prev["store_path"]).read_text()).get("tasks"), sort_keys=True):
                bad["v2_tasks_differ_from_parent"] += 1
            if cc[s]["evidence_class"] == "not_established":
                bad["v2_for_not_established_subject"] += 1
        sk = slide_key(course, s[0], s[1], s[2])
        vk = version_key(sk, r["record_hash"], last.get(sk, ZERO), r["inputsDigest"], r["modelDigest"], r["promptDigest"], r["codeDigest"], KIND[r["kind"]])
        vkeys.append({"order": i, "slideKey": sk, "versionKey": vk, "parentKey": last.get(sk, ZERO), "recordHash": r["record_hash"], "kind": r["kind"],
                      "version": int(r["version"]), "lecture": s[0], "slide": s[1], "model": s[2]})
        last[sk] = vk
        subj[s].append(r)
    n_v2_expected = sum(1 for s in subj if cc[s]["evidence_class"] != "not_established")
    n_v2 = sum(1 for s, v in subj.items() if any(x["kind"] == "Correction" for x in v))
    if n_v2 != n_v2_expected:
        bad["v2_coverage_mismatch"] += 1

    # ---------------------------------------------------- compare with on-chain read-back (gas-ledger replay)
    onchain = read_csv(WORK / "gas_ledger/onchain_versions.csv")
    oc = {(r["slideKey"], int(r["version_index"])): r for r in onchain}
    chain_bad = collections.Counter()
    for v in vkeys:
        o = oc.get((v["slideKey"], v["version"]))
        if o is None:
            chain_bad["missing_onchain"] += 1
            continue
        chain_bad["versionKey_mismatch"] += o["versionKey_onchain"] != v["versionKey"]
        chain_bad["parentKey_mismatch"] += o["parentKey_onchain"] != v["parentKey"]
        chain_bad["recordHash_mismatch"] += o["recordHash_onchain"] != v["recordHash"]
        chain_bad["kind_mismatch"] += o["kind_onchain"] != v["kind"]
        chain_bad["untrusted_registrar"] += o["registrar_is_trusted"] != "true"
        chain_bad["head_flag_mismatch"] += (o["is_head"] == "true") != (v["versionKey"] == last[v["slideKey"]])
    chain_bad["extra_onchain"] = len(onchain) - len(vkeys)
    chain_bad["unique_versionKeys"] = len({v["versionKey"] for v in vkeys})

    # ---------------------------------------------------- exports
    kinds = collections.Counter(r["kind"] for r in man)
    hist = collections.Counter(len(v) for v in subj.values())
    pattern = collections.Counter("-".join(x["kind"] for x in v) for v in subj.values())
    summary = [{"metric": "subjects (lecture, slide, model streams)", "value": len(subj), "previous": 4468},
               {"metric": "versions registered", "value": len(man), "previous": 9102},
               {"metric": "Initial versions", "value": kinds["Initial"], "previous": 4468},
               {"metric": "Correction versions (code-evidence metadata corrections; no new inference)", "value": kinds["Correction"], "previous": 4358},
               {"metric": "Revision versions (real alternative generations, image budget B2_low)", "value": kinds["Revision"], "previous": 276},
               {"metric": "subjects with 1 / 2 / 3 versions", "value": f"{hist[1]} / {hist[2]} / {hist[3]}", "previous": "104 / 4094 / 270"},
               {"metric": "sum check 1*n1 + 2*n2 + 3*n3", "value": hist[1] + 2 * hist[2] + 3 * hist[3], "previous": 9102},
               {"metric": "unique version keys (own keccak)", "value": chain_bad["unique_versionKeys"], "previous": ""},
               *[{"metric": f"independent check failures: {k}", "value": v, "previous": 0} for k, v in sorted(bad.items())],
               {"metric": "independent check failures (all record/ledger checks)", "value": sum(bad.values()), "previous": 0},
               *[{"metric": f"on-chain read-back vs own computation: {k}", "value": v, "previous": 0} for k, v in sorted(chain_bad.items()) if k != "unique_versionKeys"]]
    write_csv(P / "provenance_history_summary.csv", summary)
    write_csv(P / "provenance_versions_per_subject.csv",
              [{"figure_id": "P-history-length", "versions_per_subject": k, "n_subjects": hist[k], "n_versions": k * hist[k]} for k in sorted(hist)] +
              [{"figure_id": "P-history-pattern", "versions_per_subject": p, "n_subjects": n, "n_versions": n * (p.count("-") + 1)} for p, n in sorted(pattern.items())])
    by_model = collections.Counter((r["model"], r["kind"]) for r in man)
    write_csv(P / "provenance_version_types.csv",
              [{"kind": k, "version_index": vi, "n_versions": n, "definition": {
                  "Initial": "frozen-derived canonical record of the primary generation (v1)",
                  "Correction": "metadata correction adding the checked code-file digest; tasks/items byte-identical to the parent; NOT a new inference",
                  "Revision": "real alternative generation under the pre-registered B2_low image budget (69 core slides x 4 models)"}[k]}
               for (k, vi), n in sorted(collections.Counter((r["kind"], r["version"]) for r in man).items())] +
              [{"kind": k, "version_index": "all", "model": m, "n_versions": n} for (m, k), n in sorted(by_model.items())])
    # event sequence (pseudonymous: subject index, no content) with batch/tx assignment replicating the registration order
    txs = read_csv(WORK / "gas_ledger/gas_transactions.csv")
    sidx = {}
    seq = []
    order = [v for lvl in (1, 2, 3) for v in vkeys if v["version"] == lvl]
    batch_tx = [t for t in txs if t["operation"] == "registerBatch"]
    for j, v in enumerate(order):
        t = batch_tx[[i for i, t in enumerate(batch_tx) if int(t["version_level"]) == v["version"]][0] + sum(1 for x in order[:j] if x["version"] == v["version"]) // 50]
        sidx.setdefault(v["slideKey"], len(sidx) + 1)
        seq.append({"registration_order": j + 1, "subject_index": sidx[v["slideKey"]], "lecture": v["lecture"], "slide": v["slide"], "model": v["model"],
                    "version_index": v["version"], "kind": v["kind"], "tx_index": int(t["tx_index"]), "block_number_replay": int(t["block"]),
                    "versionKey": v["versionKey"], "parentKey": v["parentKey"]})
    write_csv(P / "provenance_registration_events.csv", seq)
    reg = json.loads((ROOT / "results/provenance_v2/history_registration_report.json").read_text())
    trials = read_csv(ROOT / "results/bench/matched_perf_v1/trials.csv")
    ver_rows = [{"check": "own canonical re-hash of all records", "scope": len(man), "failures": bad["record_hash_mismatch"] + bad["store_bytes_not_canonical"], "status": "RAW-RECOMPUTED"},
                {"check": "own keccak version keys == keys read from contract storage (fresh replay)", "scope": len(vkeys), "failures": chain_bad["versionKey_mismatch"] + chain_bad["missing_onchain"], "status": "RAW-RECOMPUTED"},
                {"check": "parent links on chain == previous version key", "scope": len(vkeys), "failures": chain_bad["parentKey_mismatch"], "status": "RAW-RECOMPUTED"},
                {"check": "head pointers == last version", "scope": len(subj), "failures": chain_bad["head_flag_mismatch"], "status": "RAW-RECOMPUTED"},
                {"check": "registrar of every version is the trusted registrar", "scope": len(vkeys), "failures": chain_bad["untrusted_registrar"], "status": "RAW-RECOMPUTED"},
                {"check": "verifier-2.2.0 full mode (history registration run 2026-11-01)", "scope": reg["verifier_full"]["versionsChecked"],
                 "failures": reg["verifier_full"]["findings"], "status": "AGGREGATE-VERIFIED", "detail": f"ok={reg['verifier_full']['ok']} complete={reg['verifier_full']['complete']}"}]
    for name, v in reg["negative_controls"].items():
        for sub, res in (v.items() if "ok" not in v else [("", v)]):
            if isinstance(res, dict) and "ok" in res:
                ver_rows.append({"check": f"negative control {name} {sub}".strip(), "scope": res.get("versionsChecked"), "failures": res.get("findings"),
                                 "status": "AGGREGATE-VERIFIED", "detail": f"ok={res['ok']} complete={res['complete']} findings={json.dumps(res.get('finding_types'))}"})
    for t in trials:
        if t["backend"] == "B4":
            ver_rows.append({"check": f"matched trial {t['trial']}: direct audit mismatches + verifier", "scope": t["versions"], "failures": t["audit_mismatches"],
                             "status": "AGGREGATE-VERIFIED", "detail": f"verification_ok={t['verification_ok']}"})
    write_csv(P / "provenance_verification_results.csv", ver_rows)
    ccl = collections.Counter(r["evidence_class"] for r in cc.values())
    write_csv(P / "provenance_code_commitment_coverage.csv",
              [{"evidence_class": k, "n_subjects": n, "has_v2_correction": k != "not_established",
                "meaning": {"pre_dispatch_check_logged": "the frozen code files were checked and logged before the unit was dispatched",
                            "clean_tracked_tree": "the session ran from a clean tracked git tree whose files match the frozen set",
                            "not_established": "evidence insufficient for the stronger file-state claim; no v2 registered"}[k],
                "caveat": "a file-state commitment, not proof that a particular executable ran (no remote attestation)"} for k, n in sorted(ccl.items())])
    # contract / verifier / tlog test summary from the most recent recorded run
    ev = Path(__import__("os").environ.get("SLIDECHAIN_TEST_LOGS", ROOT / "results" / "test_logs"))  # hardhat_tests.txt, go_tests.txt
    tests = []
    for line in (ev / "hardhat_tests.txt").read_text().splitlines():
        line = line.strip()
        if line.startswith("✔"):
            tests.append({"suite": "Hardhat (chain/test)", "test": line[1:].strip().split(" (")[0], "result": "pass", "run": "2026-11-13 audit run, commit 177a3cf"})
    for line in (ev / "go_tests.txt").read_text().splitlines():
        if line.startswith("--- PASS") or line.startswith("--- FAIL"):
            tests.append({"suite": "Go transparency log (tlog)", "test": line.split()[2], "result": "pass" if "PASS" in line else "fail", "run": "2026-11-13 audit run"})
    write_csv(P / "provenance_contract_test_summary.csv", tests)
    write_csv(OUT / "figure_data" / "fig_provenance_history.csv",
              [{"figure_id": "P-history", "versions_per_subject": k, "n_subjects": hist[k]} for k in sorted(hist)] +
              [{"figure_id": "P-kinds", "kind": k, "n_versions": n} for k, n in sorted(kinds.items())])
    write_json(WORK / "provenance_checks.json", {"bad": dict(bad), "chain": dict(chain_bad)})

    st = "RAW-RECOMPUTED"
    src = "results/provenance_v2/histories/manifest.tsv"
    M.add("PROV-subjects", "Subjects with a version history", len(subj), "subjects", st, source=src, previous=4468)
    M.add("PROV-versions", "Registered versions", len(man), "versions", st, source=src, previous=9102,
          notes="registered on a LOCAL private Hardhat chain; replay here confirms on-chain keys")
    for k, prev in (("Initial", 4468), ("Correction", 4358), ("Revision", 276)):
        M.add(f"PROV-kind-{k}", f"{k} versions", kinds[k], "versions", st, source=src, previous=prev)
    for n, prev in ((1, 104), (2, 4094), (3, 270)):
        M.add(f"PROV-len{n}", f"Subjects with {n} version(s)", hist[n], "subjects", st, source=src, previous=prev)
    M.add("PROV-indep-failures", "Independent record/ledger check failures", sum(bad.values()), "failures", st, n=len(man), source=src)
    M.add("PROV-onchain-key-mismatch", "On-chain keys differing from independently computed keys", chain_bad["versionKey_mismatch"] + chain_bad["parentKey_mismatch"] + chain_bad["missing_onchain"],
          "versions", st, n=len(vkeys), notes="fresh in-process replay; own ABI+keccak")
    M.add("PROV-code-covered", "Subjects with a checked code-file commitment (v2)", n_v2, "subjects", st, n=len(subj),
          source="results/provenance_v2/code_commitments/subject_code_commitments.tsv", previous=4358, notes=f"by class {dict(ccl)}")
    M.add("PROV-code-not-established", "Subjects without sufficient code-file evidence", ccl["not_established"], "subjects", st,
          source="results/provenance_v2/code_commitments/subject_code_commitments.tsv", previous=110)
    M.add("PROV-verifier", "verifier-2.2.0 findings on the honest 9,102-version history", reg["verifier_full"]["findings"], "findings", "AGGREGATE-VERIFIED",
          n=reg["verifier_full"]["versionsChecked"], source="results/provenance_v2/history_registration_report.json")
    M.add("PROV-hardhat-tests", "Contract/verifier/attack-harness tests passing", sum(1 for t in tests if t["suite"].startswith("Hardhat") and t["result"] == "pass"), "tests",
          "PIPELINE-REPRODUCED", n=sum(1 for t in tests if t["suite"].startswith("Hardhat")), notes="run 2026-11-13 (audit); not rerun here because the suite rewrites a committed file")
    M.add("PROV-go-tests", "Transparency-log tests passing", sum(1 for t in tests if t["suite"].startswith("Go") and t["result"] == "pass"), "tests", "PIPELINE-REPRODUCED",
          n=sum(1 for t in tests if t["suite"].startswith("Go")), notes="run 2026-11-13 (audit)")
    M.save()
    print(json.dumps({"bad": dict(bad), "chain": dict(chain_bad), "kinds": dict(kinds), "hist": dict(hist), "v2": n_v2, "v2_expected": n_v2_expected,
                      "classes": dict(ccl), "tests": len(tests), "patterns": dict(pattern)}, indent=1))


if __name__ == "__main__":
    main()
