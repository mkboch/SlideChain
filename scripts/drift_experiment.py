"""Drift-detection experiment I3 (CPU + local chain). Real L18 qualification records, controlled transformations.

build:   results/drift/records/versions.json (gitignored: contains extracted lecture terms). One subject per (slide, model) stream of
         results/runs/qual_L18_v1_1 (v1 = Initial record built by provenance_record.build_record). For seeded subsets of subjects with
         >= 2 schema-valid concepts, a v2 Revision is made by ONE controlled transformation:
           T_reorder   concept items reordered (no item changed)
           T_case      one concept term upper-cased (string changed, normalized identity unchanged)
           T_drop      one concept item removed (set change)
           T_prompt    promptDigest commitment changed (simulated new prompt configuration; items unchanged)
         T_drop subjects also get a v3 that restores the v1 content (revert). T_reserialize (indent + reversed key order, no new
         version) is applied to every v1 to separate raw-byte from canonical-hash change.
analyze: joins results/drift/chain_report.json (chain/bench/drift_registration.js) with the per-version diffs and writes
         results/drift/drift_summary.{json,csv} (content-free).
These are controlled transformations, not model drift: they test what the provenance system detects and reports, not why outputs change.
Usage: python3 -I scripts/drift_experiment.py build | analyze
"""
import collections
import csv
import glob
import json
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import provenance_record as PR  # noqa: E402
from slidechain_rev.metrics import concept_key  # noqa: E402

RUN = os.path.join(ROOT, "results/runs/qual_L18_v1_1")
OUT = os.path.join(ROOT, "results/drift")
SEED, PER_T = 20261028, 10
TRANSFORMS = ("T_reorder", "T_case", "T_drop", "T_prompt")


def sessions():
    s = {}
    for f in glob.glob(os.path.join(RUN, "sessions", "*.json")):
        x = json.load(open(f))
        s[x["model"]] = x
    return s


def concepts(rec):
    return rec["tasks"]["concepts"].get("items") or []


def diff(a, b):
    """Byte/canonical/exact-set/normalized-set comparison of two records' concept items + commitments."""
    ea = collections.Counter(i["term"] for i in concepts(a))
    eb = collections.Counter(i["term"] for i in concepts(b))
    na = {concept_key(i) for i in concepts(a)}
    nb = {concept_key(i) for i in concepts(b)}
    return {"record_hash_changed": PR.record_hash(a) != PR.record_hash(b),
            "commitments_changed": sorted(k for k in a["commitments"] if a["commitments"][k] != b["commitments"][k]),
            "item_order_changed": [i["term"] for i in concepts(a)] != [i["term"] for i in concepts(b)] and ea == eb,
            "exact_set_added": sum((eb - ea).values()), "exact_set_removed": sum((ea - eb).values()),
            "normalized_set_added": len(nb - na), "normalized_set_removed": len(na - nb)}


def build():
    S = sessions()
    gens = collections.defaultdict(dict)
    for f in glob.glob(os.path.join(RUN, "generations", "*", "L*.json")):
        r = json.load(open(f))
        gens[(r["lecture"], r["slide"], r["model"])][r["task"]] = r
    subjects = []
    for (lec, s, m), g in sorted(gens.items()):
        v1 = json.loads(PR.canonicalize(PR.build_record(lec, s, g.get("concepts"), g.get("triples"), S[m])))  # stored form: canonical JSON
        subjects.append({"lecture": lec, "slide": s, "stream": m, "transform": None, "versions": [{"kind": "Initial", "record": v1}]})
    rng = random.Random(SEED)
    eligible = [x for x in subjects if len(concepts(x["versions"][0]["record"])) >= 2]
    picked = rng.sample(eligible, PER_T * len(TRANSFORMS))
    for t, subj in zip([t for t in TRANSFORMS for _ in range(PER_T)], picked):
        v1 = subj["versions"][0]["record"]
        v2 = json.loads(json.dumps(v1))
        v2["kind"] = "Revision"
        items = v2["tasks"]["concepts"]["items"]
        if t == "T_reorder":
            items.reverse()
        elif t == "T_case":
            items[0]["term"] = items[0]["term"].upper() if items[0]["term"] != items[0]["term"].upper() else items[0]["term"].lower()
        elif t == "T_drop":
            items.pop(rng.randrange(len(items)))
        elif t == "T_prompt":
            v2["commitments"]["promptDigest"] = PR.sha256_hex("drift-experiment: hypothetical prompt-spec v1.2 (not used for inference)")
        subj["transform"] = t
        subj["versions"].append({"kind": "Revision", "record": v2})
        if t == "T_drop":  # revert: same content as v1, new version (kind Revision, parent v2)
            v3 = json.loads(json.dumps(v1))
            v3["kind"] = "Revision"
            subj["versions"].append({"kind": "Revision", "record": v3, "note": "revert to v1 content"})
    for subj in subjects:
        for v in subj["versions"]:
            v["record_hash_py"] = PR.record_hash(v["record"])
    os.makedirs(os.path.join(OUT, "records"), exist_ok=True)
    json.dump({"course": PR.COURSE_ID, "subjects": subjects}, open(os.path.join(OUT, "records", "versions.json"), "w"), ensure_ascii=False)
    # serialization-only check on every v1
    ser = collections.Counter()
    for subj in subjects:
        r = subj["versions"][0]["record"]
        raw_a = json.dumps(r, ensure_ascii=False).encode()
        raw_b = json.dumps(dict(reversed(list(r.items()))), indent=2, ensure_ascii=False).encode()
        ser["raw_bytes_differ"] += raw_a != raw_b
        ser["canonical_hash_equal"] += PR.record_hash(json.loads(raw_a)) == PR.record_hash(json.loads(raw_b))
    json.dump({"n_subjects": len(subjects), "T_reserialize": dict(ser), "per_transform": PER_T, "seed": SEED},
              open(os.path.join(OUT, "build_summary.json"), "w"), indent=1)
    print(len(subjects), "subjects;", dict(ser), "; v2 transforms", collections.Counter(s["transform"] for s in subjects if s["transform"]))


def analyze():
    V = json.load(open(os.path.join(OUT, "records", "versions.json")))["subjects"]
    C = json.load(open(os.path.join(OUT, "chain_report.json")))
    rows = []
    for subj in V:
        if not subj["transform"]:
            continue
        vs = [v["record"] for v in subj["versions"]]
        for i in range(1, len(vs)):
            d = diff(vs[i - 1], vs[i])
            d.update(transform=subj["transform"] if i == 1 else "T_revert", step=f"v{i}->v{i + 1}",
                     same_record_hash_as_v1=PR.record_hash(vs[i]) == PR.record_hash(vs[0]),
                     same_items_as_v1=vs[i]["tasks"] == vs[0]["tasks"] and vs[i]["commitments"] == vs[0]["commitments"])
            rows.append(d)
    by = collections.defaultdict(list)
    for r in rows:
        by[r["transform"]].append(r)
    summ = {}
    for t, rs in by.items():
        summ[t] = {"n": len(rs), "record_hash_changed": sum(r["record_hash_changed"] for r in rs),
                   "commitment_changed": sum(bool(r["commitments_changed"]) for r in rs),
                   "exact_set_changed": sum(bool(r["exact_set_added"] or r["exact_set_removed"]) for r in rs),
                   "normalized_set_changed": sum(bool(r["normalized_set_added"] or r["normalized_set_removed"]) for r in rs),
                   "order_only": sum(r["item_order_changed"] for r in rs),
                   "same_record_hash_as_v1": sum(r["same_record_hash_as_v1"] for r in rs),
                   "same_items_and_commitments_as_v1": sum(r["same_items_as_v1"] for r in rs)}
    out = {"evidence_class": "LOCAL-MEASURED (private Hardhat EDR); controlled transformations of real L18 records",
           "build": json.load(open(os.path.join(OUT, "build_summary.json"))), "chain": {k: v for k, v in C.items() if k != "subjects"},
           "by_transform": summ}
    json.dump(out, open(os.path.join(OUT, "drift_summary.json"), "w"), indent=1)
    with open(os.path.join(OUT, "drift_summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["transform", "n_version_steps", "record_hash_changed", "commitment_changed", "exact_set_changed", "normalized_set_changed",
                    "order_only", "same_record_hash_as_v1", "same_items_and_commitments_as_v1"])
        for t, s in summ.items():
            w.writerow([t, s["n"], s["record_hash_changed"], s["commitment_changed"], s["exact_set_changed"], s["normalized_set_changed"],
                        s["order_only"], s["same_record_hash_as_v1"], s["same_items_and_commitments_as_v1"]])
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    {"build": build, "analyze": analyze}[sys.argv[1]]()
