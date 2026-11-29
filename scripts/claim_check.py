"""Claim-to-data check (Phase L): every headline number cited in the final reports is listed in configs/claims_v1.json with its source
file, row selector and expected value, and is re-read from the source here. CSV: {"file", "where": {col: val}, "col", "value", "tol"};
JSON: {"file", "path": [key, ...], "value", "tol"}; mean over a JSON list: {"file", "list": [key, ...], "where": {...}, "field": [key, ...]}. "prefix": true compares a string prefix. A claim fails if the row is missing, ambiguous or differs by more than tol.
Usage: python3 -I scripts/claim_check.py configs/claims_v1.json results/final_audit/claim_check.json
"""
import csv
import hashlib
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def get(c):
    p = os.path.join(ROOT, c["file"])
    if p.endswith(".csv"):
        rows = [r for r in csv.DictReader(open(p)) if all(r.get(k) == str(v) for k, v in c["where"].items())]
        if len(rows) != 1:
            raise ValueError(f"{len(rows)} rows match {c['where']}")
        return rows[0][c["col"]]
    v = json.load(open(p))
    if "list" in c:
        for k in c["list"]:
            v = v[k]
        xs = []
        for r in v:
            if all(r.get(k) == w for k, w in c["where"].items()):
                for k in c["field"]:
                    r = r[k]
                xs.append(r)
        if not xs:
            raise ValueError(f"no list items match {c['where']}")
        return sum(xs) / len(xs)
    for k in c["path"]:
        v = v[k]
    return v


def main(spec, out):
    claims = json.load(open(spec))["claims"]
    res = []
    for c in claims:
        try:
            got = get(c)
            if isinstance(c["value"], (int, float)) and not isinstance(c["value"], bool):
                ok = abs(float(got) - c["value"]) <= c.get("tol", 0)
            elif c.get("prefix"):
                ok = isinstance(got, str) and got.startswith(c["value"])
            else:
                ok = got == c["value"]
        except Exception as e:  # noqa: BLE001
            got, ok = f"error: {e}", False
        res.append({"id": c["id"], "claim": c["claim"], "file": c["file"], "expected": c["value"], "found": got, "ok": ok})
    rep = {"spec": spec, "spec_sha256": hashlib.sha256(open(spec, "rb").read()).hexdigest(), "n_claims": len(res),
           "n_ok": sum(r["ok"] for r in res), "ok": all(r["ok"] for r in res), "checked_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "results": res}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(rep, open(out, "w"), indent=1)
    for r in res:
        if not r["ok"]:
            print("FAIL", r["id"], r["claim"], "expected", r["expected"], "found", r["found"])
    print(f"{rep['n_ok']}/{rep['n_claims']} claims match")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
