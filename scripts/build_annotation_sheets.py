"""Model-blind item sheets for expert annotation Task B (annotations/handbook.md v0.2), from the FROZEN primary records only.

For each slide of annotations/sampling_manifest_FINAL.csv (161 analysis + 10 calibration), the schema-valid items of all 4 models are
pooled and deduplicated by the frozen metric identity (metrics.concept_key 'term' / triple_key 'spo', norm-v1). One row per unique
normalized item; the displayed text is the most frequent surface form (ties: lexicographic). Concept rows list every category proposed for
the term (categories_proposed). Rows are shuffled per slide with a seeded RNG (seed 20261031 + slide key). Model names, model evidence
quotes and per-model counts are NOT in the sheets.
Writes (gitignored, lecture-derived text; server-side only until permissions D2/D3 are confirmed):
  annotations/sheets/concept_items.csv, triple_items.csv, reference_inventory_blank.csv
  annotations/sealed/item_model_key.json   item_id -> models that produced it (SEALED: for analysis after adjudication only)
Writes (content-free, committed): results/annotation/sheet_workload.json (counts per slide, totals, sheet and key SHA-256).
Usage: python3 -I scripts/build_annotation_sheets.py
"""
import collections
import csv
import hashlib
import json
import os
import random
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.metrics import concept_key, triple_key  # noqa: E402

FROZEN = os.path.join(ROOT, "results/production/freeze_v1/analysis_input_manifest.tsv")
SAMPLE = os.path.join(ROOT, "annotations/sampling_manifest_FINAL.csv")
SHEETS, SEALED = os.path.join(ROOT, "annotations/sheets"), os.path.join(ROOT, "annotations/sealed")
SEED = 20261031
HANDBOOK = "handbook-v0.2"


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def surface(forms):
    c = collections.Counter(forms)
    return sorted(c.items(), key=lambda x: (-x[1], x[0]))[0][0]


def main():
    sample = {(int(r["lecture"]), int(r["slide"])): r["role"] for r in csv.DictReader(open(SAMPLE))}
    frozen = {r["relpath"]: r["sha256"] for r in csv.DictReader(open(FROZEN), delimiter="\t") if "/generations/" in r["relpath"]}
    pooled = collections.defaultdict(lambda: {"concepts": collections.defaultdict(lambda: {"forms": [], "cats": collections.Counter(), "models": set()}),
                                              "triples": collections.defaultdict(lambda: {"forms": [], "models": set()}),
                                              "records": 0, "ineligible": collections.Counter()})
    for rel, h in frozen.items():
        f = rel.rsplit("/", 1)[1]
        lec, s = int(f.split("_")[0][1:]), int(f.split("_")[1][1:])
        if (lec, s) not in sample:
            continue
        p = os.path.join(ROOT, rel)
        if sha(p) != h:
            sys.exit(f"frozen record changed: {rel}")
        g = json.load(open(p))
        P = pooled[(lec, s)]
        P["records"] += 1
        st = "harness_error" if g["generation_status"] == "generation_error" else (g.get("parse") or {}).get("status")
        if st not in ("ok_nonempty", "ok_empty"):
            P["ineligible"][st] += 1
        for it in [i for i in (g.get("parse") or {}).get("items", []) if i.get("schema_valid")]:
            if g["task"] == "concepts":
                e = P["concepts"][concept_key(it, "term")]
                e["forms"].append(it["term"]); e["cats"][it.get("category")] += 1; e["models"].add(g["model"])
            else:
                e = P["triples"][triple_key(it, "spo")]
                e["forms"].append((it["s"], it["p"], it["o"])); e["models"].add(g["model"])
    os.makedirs(SHEETS, exist_ok=True)
    os.makedirs(SEALED, exist_ok=True)
    crow, trow, refrow, key, per = [], [], [], {}, []
    for (lec, s) in sorted(pooled):
        P, sk = pooled[(lec, s)], f"L{lec}_S{s}"
        rng = random.Random(f"{SEED}:{sk}")
        cs = sorted(P["concepts"].items(), key=lambda x: str(x[0]))
        ts = sorted(P["triples"].items(), key=lambda x: str(x[0]))
        rng.shuffle(cs)
        rng.shuffle(ts)
        for n, (_, e) in enumerate(cs, 1):
            iid = f"{sk}_C{n:03d}"
            crow.append({"slide_key": sk, "role": sample[(lec, s)], "item_id": iid, "item": surface(e["forms"]),
                         "categories_proposed": "|".join(sorted(c for c in e["cats"] if c)), "categories_correct": "", "relevance": "",
                         "correct": "", "support": "", "notes": ""})
            key[iid] = sorted(e["models"])
        for n, (_, e) in enumerate(ts, 1):
            iid = f"{sk}_T{n:03d}"
            s_, p_, o_ = surface(e["forms"])
            trow.append({"slide_key": sk, "role": sample[(lec, s)], "item_id": iid, "s": s_, "p": p_, "o": o_, "subject_ok": "",
                         "object_ok": "", "predicate_ok": "", "direction_ok": "", "relation": "", "support": "", "notes": ""})
            key[iid] = sorted(e["models"])
        refrow.append({"slide_key": sk, "role": sample[(lec, s)], "ref_id": "", "kind": "", "item": "", "s": "", "p": "", "o": "", "support": "", "notes": ""})
        per.append({"slide_key": sk, "role": sample[(lec, s)], "records": P["records"], "ineligible_records": sum(P["ineligible"].values()),
                    "concept_rows": len(cs), "triple_rows": len(ts)})
    for name, rows in (("concept_items.csv", crow), ("triple_items.csv", trow), ("reference_inventory_blank.csv", refrow)):
        with open(os.path.join(SHEETS, name), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    kp = os.path.join(SEALED, "item_model_key.json")
    json.dump({"note": "SEALED: do not show to annotators or the adjudicator; open only for analysis after adjudication",
               "seed": SEED, "key": key}, open(kp, "w"), indent=0)
    ana = [x for x in per if x["role"] == "analysis"]
    tot = lambda xs, k: sum(x[k] for x in xs)  # noqa: E731
    out = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "handbook": HANDBOOK, "seed": SEED,
           "slides": len(per), "analysis_slides": len(ana), "calibration_slides": len(per) - len(ana),
           "records_read": tot(per, "records"), "records_expected": 8 * len(per),
           "rows": {"concept": len(crow), "triple": len(trow), "analysis_concept": tot(ana, "concept_rows"), "analysis_triple": tot(ana, "triple_rows")},
           "rows_per_slide": {"mean": round((len(crow) + len(trow)) / len(per), 1), "max": max(x["concept_rows"] + x["triple_rows"] for x in per),
                              "min": min(x["concept_rows"] + x["triple_rows"] for x in per)},
           "files_sha256": {n: sha(os.path.join(SHEETS, n)) for n in ("concept_items.csv", "triple_items.csv", "reference_inventory_blank.csv")},
           "sealed_key_sha256": sha(kp), "per_slide": per}
    os.makedirs(os.path.join(ROOT, "results/annotation"), exist_ok=True)
    json.dump(out, open(os.path.join(ROOT, "results/annotation/sheet_workload.json"), "w"), indent=1)
    print(json.dumps({k: out[k] for k in ("slides", "records_read", "records_expected", "rows", "rows_per_slide")}, indent=1))


if __name__ == "__main__":
    main()
