"""Receipt, pre-adjudication agreement, adjudication sheets and merge for the four-participant pilot
(annotations/four_rater_pilot_addendum_v1.md; configs/human_eval_four_rater_pilot_v1.json). Standard library only. Never edits a raw file
and never creates a label: every label it writes is copied from a participant file or from the adjudicator's sheet.

Steps, in order (each refuses to run out of order):
  receive DIR      validate output1..4.csv (complete, all four), copy them unchanged to annotations/received/four_rater_pilot_v1/,
                   append their SHA-256 to annotations/received/MANIFEST.tsv, write results/.../receipt.json
  agreement        BEFORE adjudication: Krippendorff's alpha (nominal) across the four participants per field with a lecture-cluster
                   bootstrap CI, Cohen's kappa for the 6 pairs, unsure and blank counts, derived positives, Task C equivalent vs not,
                   Task A inventory sizes and exact-string overlap -> results/.../agreement.json (content-free)
  adjudication-sheet   unanimous fields become final automatically; every other field goes to the adjudicator with the four labels under
                   per-row shuffled letters R1..R4 (no participant or model identity); plus the reference-inventory union sheet
  merge            check the completed sheets and write the final labels and the adjudicated reference inventory
Usage:
  python3 -I scripts/human_eval_four_rater.py receive DIR
  python3 -I scripts/human_eval_four_rater.py agreement [--n-boot 10000]
  python3 -I scripts/human_eval_four_rater.py adjudication-sheet
  python3 -I scripts/human_eval_four_rater.py merge
"""
import argparse
import collections
import csv
import hashlib
import itertools
import json
import os
import random
import shutil
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev import human_eval as H  # noqa: E402
from slidechain_rev.annotation_analysis import cohen_kappa, concept_positive, krippendorff_alpha_nominal, triple_positive  # noqa: E402
from slidechain_rev.metrics import norm  # noqa: E402

CFG = json.load(open(os.path.join(ROOT, "configs/human_eval_four_rater_pilot_v1.json")))
TEMPLATE = os.path.join(ROOT, "annotations/four_rater_pilot_v1/row_manifest.csv")
RECEIVED = os.path.join(ROOT, "annotations/received/four_rater_pilot_v1")
MANIFEST = os.path.join(ROOT, "annotations/received/MANIFEST.tsv")
WORK = os.path.join(ROOT, "annotations/four_rater_pilot_v1/work")            # gitignored: labels with item IDs and reference text
RESULTS = os.path.join(ROOT, "results/human_eval/four_rater_pilot_v1")
EXCLUDE = ("unsure", "", None)
RATIONALE = ["majority_upheld", "minority_upheld", "none_correct", "ambiguous_guideline", "unresolved"]
SEED = 20261103


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def lecture(slide_key):
    return int(slide_key.split("_")[0][1:])


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def write_csv(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

# ---------------------------------------------------------------- receive


def receive(src):
    if os.path.isdir(RECEIVED) and os.listdir(RECEIVED):
        sys.exit(f"{os.path.relpath(RECEIVED, ROOT)} is not empty: raw files are received once and never replaced")
    r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts/validate_human_eval_returns.py"), src, "--require-complete",
                        "--require-all-four", "--template", TEMPLATE, "--report", os.path.join(RESULTS, "receipt_validation.json")], capture_output=True, text=True)
    print(r.stdout[-3000:])
    if r.returncode:
        sys.exit("validation failed: ask the participant to correct FORMAT errors only (never a judgement), then receive again")
    os.makedirs(RECEIVED, exist_ok=True)
    rec, t = [], now()
    for pid, name in H.OUTPUT_NAME.items():
        dst = os.path.join(RECEIVED, name)
        shutil.copyfile(os.path.join(src, name), dst)
        os.chmod(dst, 0o444)
        rec.append({"sha256": sha(dst), "file": os.path.relpath(dst, ROOT), "annotator_id": pid, "received_utc": t})
    with open(MANIFEST, "a", newline="") as f:
        for x in rec:
            f.write(f"{x['sha256']}\t{x['file']}\t{x['annotator_id']}\t{x['received_utc']}\n")
    json.dump({"received_utc": t, "files": rec, "template_sha256": sha(TEMPLATE)}, open(os.path.join(RESULTS, "receipt.json"), "w"), indent=1)
    print(json.dumps(rec, indent=1))


def load_received():
    """participant -> row_id -> row, after checking every file against the receipt manifest."""
    listed = {}
    for line in open(MANIFEST):
        p = line.rstrip("\n").split("\t")
        if len(p) == 4 and not line.startswith(("#", "sha256\t")):
            listed[p[1]] = p[0]
    out = {}
    for pid, name in H.OUTPUT_NAME.items():
        path = os.path.join(RECEIVED, name)
        rel = os.path.relpath(path, ROOT)
        if rel not in listed or sha(path) != listed[rel]:
            sys.exit(f"{rel}: missing from the receipt manifest or changed since receipt")
        out[pid] = {r["row_id"]: r for r in H.read_csv(path)[1]}
    return out

# ---------------------------------------------------------------- agreement


def coincidence(labels):
    """Krippendorff coincidence contributions of one unit (nominal); excluded values dropped."""
    vals = [v for v in labels if v not in EXCLUDE]
    m, c = len(vals), collections.Counter()
    if m >= 2:
        for i, j in itertools.permutations(range(m), 2):
            c[(vals[i], vals[j])] += 1 / (m - 1)
    return c


def alpha_from(coinc):
    nc = collections.Counter()
    for (c, _), w in coinc.items():
        nc[c] += w
    n = sum(nc.values())
    if n <= 1:
        return None
    do = sum(w for (c, k), w in coinc.items() if c != k)
    de = sum(nc[c] * nc[k] for c in nc for k in nc if c != k) / (n - 1)
    return None if de == 0 else 1 - do / de


def alpha_with_ci(units, n_boot, seed=20261028):
    """units: list of (lecture, [labels of the 4 participants]). Point alpha plus a lecture-cluster percentile bootstrap."""
    by = collections.defaultdict(collections.Counter)
    for lec, labels in units:
        by[lec].update(coincidence(labels))
    keys = sorted(by)
    total = collections.Counter()
    for k in keys:
        total.update(by[k])
    point = alpha_from(total)
    rng, reps, undefined = random.Random(seed), [], 0
    for _ in range(n_boot):
        agg = collections.Counter()
        for k in (rng.choice(keys) for _ in keys):
            agg.update(by[k])
        a = alpha_from(agg)
        if a is None:
            undefined += 1
        else:
            reps.append(a)
    reps.sort()
    ci = (reps[int(0.025 * (len(reps) - 1))], reps[int(0.975 * (len(reps) - 1))]) if reps else (None, None)
    return {"alpha": point, "ci_low": ci[0], "ci_high": ci[1], "n_boot": n_boot, "n_undefined_replicates": undefined, "n_clusters": len(keys)}


def field_units(data, template, row_type, field, derive=None):
    rows = [t for t in template if t["row_type"] == row_type]
    units = []
    for t in rows:
        labs = []
        for pid in H.PARTICIPANTS:
            r = data[pid][t["row_id"]]
            if derive:
                v = derive(r)
                labs.append(None if v is None else str(v))
            else:
                v = r.get(field, "").strip()
                labs.append("|".join(sorted(v.split("|"))) if field == "categories_correct" and v not in ("none", "unsure", "") else v)
        units.append((lecture(t["slide_key"]), labs))
    return units


def summarize(units, n_boot):
    a = alpha_with_ci(units, n_boot)
    point_check = krippendorff_alpha_nominal({i: l for i, (_, l) in enumerate(units)}, exclude=EXCLUDE)["alpha"]
    assert a["alpha"] is None and point_check is None or abs(a["alpha"] - point_check) < 1e-9, "alpha implementations disagree"
    kappas = {}
    for x, y in itertools.combinations(range(4), 2):
        k = cohen_kappa(["" if l[x] is None else l[x] for _, l in units], ["" if l[y] is None else l[y] for _, l in units], exclude=EXCLUDE)
        kappas[f"{H.PARTICIPANTS[x]}-{H.PARTICIPANTS[y]}"] = {"kappa": k["kappa"], "n_used": k["n_used"], "percent_agreement": k["percent_agreement"]}
    ks = [v["kappa"] for v in kappas.values() if v["kappa"] is not None]
    full = [l for _, l in units if all(v not in EXCLUDE for v in l)]
    return {**a, "n_units": len(units), "n_units_all_four_usable": len(full),
            "all_four_identical_share": (sum(len(set(l)) == 1 for l in full) / len(full)) if full else None,
            "excluded_by_participant": {p: sum(l[i] in EXCLUDE for _, l in units) for i, p in enumerate(H.PARTICIPANTS)},
            "pairwise_kappa": kappas, "mean_pairwise_kappa": (sum(ks) / len(ks)) if ks else None}


def agreement(n_boot):
    if os.path.exists(os.path.join(WORK, "final_labels.csv")):
        sys.exit("final labels already exist: agreement must be computed before adjudication")
    data, template = load_received(), H.read_csv(TEMPLATE)[1]
    out = {"computed_utc": now(), "computed_before_adjudication": True, "label": CFG["labelling_rule"],
           "inputs_sha256": {n: sha(os.path.join(RECEIVED, n)) for n in H.OUTPUT_NAME.values()}, "exclusions": "unsure and blank excluded and counted",
           "fields": {}, "derived": {}}
    for rt, fields in H.AGREEMENT_FIELDS.items():
        for f in fields:
            out["fields"][f"{rt}.{f}"] = summarize(field_units(data, template, rt, f), n_boot)
    out["derived"]["B_concept.concept_positive"] = summarize(field_units(data, template, "B_concept", None, concept_positive), n_boot)
    out["derived"]["B_triple.triple_positive"] = summarize(field_units(data, template, "B_triple", None, triple_positive), n_boot)
    eq = lambda r: None if r.get("verdict", "").strip() in EXCLUDE else r["verdict"].strip() == "equivalent"  # noqa: E731
    for rt in ("C_concept_pair", "C_triple_pair"):
        out["derived"][f"{rt}.equivalent_vs_not"] = summarize(field_units(data, template, rt, None, eq), n_boot)
    inv = {}
    for pid in H.PARTICIPANTS:
        per = collections.defaultdict(set)
        for t in template:
            r = data[pid][t["row_id"]]
            if t["row_type"] == "A_concept" and r.get("ref_item", "").strip():
                per[t["slide_key"]].add(norm(r["ref_item"]))
        inv[pid] = per
    slides = sorted({t["slide_key"] for t in template if t["slide_key"]})
    pair_f1 = {}
    for x, y in itertools.combinations(H.PARTICIPANTS, 2):
        m = sum(len(inv[x][s] & inv[y][s]) for s in slides)
        nx, ny = sum(len(inv[x][s]) for s in slides), sum(len(inv[y][s]) for s in slides)
        pair_f1[f"{x}-{y}"] = (2 * m / (nx + ny)) if nx + ny else None
    out["task_a"] = {
        "reference_concepts_per_participant": {p: sum(len(v) for v in inv[p].values()) for p in H.PARTICIPANTS},
        "reference_relations_per_participant": {p: sum(1 for t in template if t["row_type"] == "A_relation" and data[p][t["row_id"]].get("ref_s", "").strip())
                                                for p in H.PARTICIPANTS},
        "pairwise_exact_concept_overlap_f1": pair_f1,
        "note": "exact norm-v1 string overlap only, a lower bound; validated inventory agreement needs adjudicated equivalence (addendum §6)"}
    os.makedirs(RESULTS, exist_ok=True)
    json.dump(out, open(os.path.join(RESULTS, "agreement.json"), "w"), indent=1)
    for k, v in {**out["fields"], **out["derived"]}.items():
        print(f"{k:42s} alpha={v['alpha']} [{v['ci_low']}, {v['ci_high']}] mean kappa={v['mean_pairwise_kappa']} n={v['n_units']}")

# ---------------------------------------------------------------- adjudication


def adjudication_sheet():
    ag = os.path.join(RESULTS, "agreement.json")
    if not os.path.isfile(ag):
        sys.exit("run 'agreement' first: agreement is computed before adjudication")
    data, template = load_received(), H.read_csv(TEMPLATE)[1]
    if json.load(open(ag))["inputs_sha256"] != {n: sha(os.path.join(RECEIVED, n)) for n in H.OUTPUT_NAME.values()}:
        sys.exit("agreement.json was computed on different files")
    os.makedirs(WORK, exist_ok=True)
    rng = random.Random(SEED)
    auto, adj, letters = [], [], {}
    for t in template:
        for f in H.AGREEMENT_FIELDS.get(t["row_type"], []):
            labs = [data[p][t["row_id"]].get(f, "").strip() for p in H.PARTICIPANTS]
            if all(v not in EXCLUDE for v in labs) and len(set(labs)) == 1:
                auto.append({"row_id": t["row_id"], "row_type": t["row_type"], "slide_key": t["slide_key"], "field": f, "final_label": labs[0],
                             "source": "unanimous", "rationale_code": "unanimous"})
                continue
            order = H.PARTICIPANTS[:]
            rng.shuffle(order)
            aid = f"ADJ{len(adj) + 1:05d}"
            letters[aid] = order
            adj.append({"adj_id": aid, "row_id": t["row_id"], "row_type": t["row_type"], "slide_key": t["slide_key"], "field": f,
                        **{f"label_R{i + 1}": data[p][t["row_id"]].get(f, "").strip() for i, p in enumerate(order)},
                        "final_label": "", "rationale_code": "", "adjudicator_notes": ""})
    ref = []
    for sk in sorted({t["slide_key"] for t in template if t["slide_key"]}, key=lambda s: (lecture(s), int(s.split("_S")[1]))):
        order = H.PARTICIPANTS[:]
        rng.shuffle(order)
        for i, p in enumerate(order):
            for t in template:
                if t["slide_key"] != sk or t["row_type"] not in ("A_concept", "A_relation"):
                    continue
                r = data[p][t["row_id"]]
                if not (r.get("ref_item", "").strip() or r.get("ref_s", "").strip()):
                    continue
                uid = f"{sk}_R{i + 1}_{t['row_id'].rsplit('_', 1)[1]}"
                letters[uid] = p
                ref.append({"ref_uid": uid, "slide_key": sk, "kind": "concept" if t["row_type"] == "A_concept" else "triple", "rater": f"R{i + 1}",
                            "item": r.get("ref_item", "").strip(), "s": r.get("ref_s", "").strip(), "p": r.get("ref_p", "").strip(),
                            "o": r.get("ref_o", "").strip(), "support": r.get("support", "").strip(), "participant_notes": r.get("notes", "").strip(),
                            "ref_group": "", "keep": "", "adjudicator_notes": ""})
    write_csv(os.path.join(WORK, "auto_final_unanimous.csv"), auto, ["row_id", "row_type", "slide_key", "field", "final_label", "source", "rationale_code"])
    write_csv(os.path.join(WORK, "adjudication_sheet.csv"), adj, list(adj[0]) if adj else ["adj_id"])
    write_csv(os.path.join(WORK, "reference_union_sheet.csv"), ref, list(ref[0]) if ref else ["ref_uid"])
    json.dump({"note": "rater letter -> participant; for the coordinator only, never for the adjudicator", "key": letters},
              open(os.path.join(WORK, "rater_letter_key.json"), "w"), indent=0)
    summ = {"generated_utc": now(), "fields_unanimous": len(auto), "fields_to_adjudicate": len(adj), "reference_items_union": len(ref),
            "sheets_sha256": {n: sha(os.path.join(WORK, n)) for n in ("auto_final_unanimous.csv", "adjudication_sheet.csv", "reference_union_sheet.csv")}}
    json.dump(summ, open(os.path.join(RESULTS, "adjudication_sheets.json"), "w"), indent=1)
    print(json.dumps(summ, indent=1))


def plurality(labels):
    c = collections.Counter(v for v in labels if v not in EXCLUDE)
    if not c:
        return None
    top = c.most_common()
    return top[0][0] if len(top) == 1 or top[0][1] > top[1][1] else None


def merge():
    sheet = os.path.join(WORK, "adjudication_sheet.csv")
    if not os.path.isfile(sheet):
        sys.exit("run 'adjudication-sheet' first")
    errors, final = [], list(csv.DictReader(open(os.path.join(WORK, "auto_final_unanimous.csv"), encoding="utf-8")))
    for r in H.read_csv(sheet)[1]:
        labels = [r[f"label_R{i}"] for i in range(1, 5)]
        dom = H.DOMAINS.get(r["row_type"], {}).get(r["field"])
        code, fl = r["rationale_code"].strip(), r["final_label"].strip()
        if code not in RATIONALE:
            errors.append((r["adj_id"], f"rationale_code must be one of {RATIONALE}"))
            continue
        if code == "unresolved":
            if fl:
                errors.append((r["adj_id"], "unresolved items carry no final_label"))
        elif not fl or fl == "unsure" or (dom and fl not in dom):
            errors.append((r["adj_id"], "final_label missing or outside the field's values (unsure is not a final label)"))
        elif code == "majority_upheld" and fl != plurality(labels):
            errors.append((r["adj_id"], "majority_upheld requires the strict plurality label"))
        elif code == "minority_upheld" and (fl not in labels or fl == plurality(labels)):
            errors.append((r["adj_id"], "minority_upheld requires a participant label that is not the plurality"))
        elif code == "none_correct" and fl in labels:
            errors.append((r["adj_id"], "none_correct requires a label no participant gave"))
        final.append({"row_id": r["row_id"], "row_type": r["row_type"], "slide_key": r["slide_key"], "field": r["field"], "final_label": fl,
                      "source": "adjudicated", "rationale_code": code})
    ref_out = []
    for r in H.read_csv(os.path.join(WORK, "reference_union_sheet.csv"))[1]:
        if r["keep"].strip() not in ("yes", "no"):
            errors.append((r["ref_uid"], "keep must be yes or no"))
        elif r["keep"].strip() == "yes" and not r["ref_group"].strip():
            errors.append((r["ref_uid"], "kept reference items need a ref_group (items judged equivalent share one group)"))
        elif r["keep"].strip() == "yes":
            ref_out.append(r)
    if errors:
        for e in errors[:50]:
            print("ERROR", *e)
        sys.exit(f"{len(errors)} problems in the adjudication sheets; nothing written")
    write_csv(os.path.join(WORK, "final_labels.csv"), final, ["row_id", "row_type", "slide_key", "field", "final_label", "source", "rationale_code"])
    groups = collections.OrderedDict()
    for r in ref_out:
        groups.setdefault((r["slide_key"], r["ref_group"].strip()), r)          # first kept member represents the group
    inv = [{"slide_key": sk, "task": "concepts" if r["kind"] == "concept" else "triples", "ref_id": f"{sk}_{g}",
            "item": r["item"] if r["kind"] == "concept" else f"{r['s']}|{r['p']}|{r['o']}", "support": r["support"]}
           for (sk, g), r in groups.items()]
    write_csv(os.path.join(WORK, "reference_inventory_adjudicated.csv"), inv, ["slide_key", "task", "ref_id", "item", "support"])
    summ = {"merged_utc": now(), "final_fields": len(final), "by_source": dict(collections.Counter(f["source"] for f in final)),
            "by_rationale": dict(collections.Counter(f["rationale_code"] for f in final)), "reference_items": len(inv),
            "files_sha256": {n: sha(os.path.join(WORK, n)) for n in ("final_labels.csv", "reference_inventory_adjudicated.csv", "adjudication_sheet.csv",
                                                                     "reference_union_sheet.csv")},
            "next": "Stage 2 (addendum §6): model item <-> adjudicated reference equivalence; then unseal annotations/sealed/item_model_key.json "
                    "and compute per-model metrics with annotation_analysis (adjudication_protocol.md §6)"}
    json.dump(summ, open(os.path.join(RESULTS, "merge.json"), "w"), indent=1)
    print(json.dumps(summ, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("receive").add_argument("dir")
    sub.add_parser("agreement").add_argument("--n-boot", type=int, default=10000)
    sub.add_parser("adjudication-sheet")
    sub.add_parser("merge")
    a = ap.parse_args()
    os.makedirs(RESULTS, exist_ok=True)
    {"receive": lambda: receive(a.dir), "agreement": lambda: agreement(a.n_boot), "adjudication-sheet": adjudication_sheet, "merge": merge}[a.cmd]()


if __name__ == "__main__":
    main()
