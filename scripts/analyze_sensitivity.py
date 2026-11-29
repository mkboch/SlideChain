"""Analysis of the sensitivity / reproducibility runs (docs/21) against the frozen primary records. Never mixed into primary results.

For every condition dir results/runs/sens_v1/<condition>/<subset>/ and every (model, task), paired with the primary record of the same
(lecture, slide, model, task) from the primary runs:
  bytes:     input_ids equal, generated ids equal, answer bytes equal, generation/parse status equal
  completeness: n_expected = slides in the pre-registered subset; complete = False marks a partial (deferred) run, docs/25
  semantics: among pairs eligible in both (ok_nonempty/ok_empty), mean exact-match Jaccard distance of primary item sets (spec §6,
             empty-empty = 0) and share of identical normalized sets; lecture-cluster bootstrap CI for the mean distance
  effects:   delta eligibility rate, delta schema-valid items per eligible generation (with cluster CI), delta transcript-grounded share,
             delta generate seconds, image tokens (condition vs primary)
Sampling conditions additionally: cross-seed exact Jaccard distance (seed pairs, same model, eligible in both).
Budget conditions additionally: slide-macro cross-model dispersion (n_pairs = 6) on the sample under the condition (models not re-run in
B1 use their primary record, as pre-registered) vs primary on the same slides.
Usage: python3 -I scripts/analyze_sensitivity.py --primary <run> [<run> ...] --sens results/runs/sens_v1 --out results/sensitivity/v1
"""
import argparse
import collections
import csv
import glob
import hashlib
import itertools
import json
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.metrics import cluster_bootstrap, concept_key, item_set, jaccard_distance, triple_key  # noqa: E402

MODELS = ["OpenGVLab/InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
ELIG = {"ok_nonempty", "ok_empty"}
B, SEED = 2000, 20261028


def load(dirs):
    out = {}
    for d in dirs:
        for f in glob.glob(os.path.join(d, "generations", "*", "L*.json")):
            r = json.load(open(f))
            out[(r["lecture"], r["slide"], r["model"], r["task"])] = r
    return out


def status(r):
    return "harness_error" if r["generation_status"] == "generation_error" else (r.get("parse") or {}).get("status")


def iset(r):
    key = (lambda it: concept_key(it, "term")) if r["task"] == "concepts" else (lambda it: triple_key(it, "spo"))
    return item_set([i for i in r["parse"]["items"] if i.get("schema_valid")], key)[0]


def n_valid(r):
    return sum(1 for i in r["parse"]["items"] if i.get("schema_valid"))


def grounded_share(rs):
    num = den = 0
    for r in rs:
        for i in r["parse"]["items"]:
            if i.get("schema_valid"):
                den += 1
                g = i.get("grounded_in_transcript") if r["task"] == "concepts" else (i.get("s_grounded_in_transcript") and i.get("o_grounded_in_transcript"))
                num += bool(g)
    return num / den if den else None


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def boot(rows, f):
    by = collections.defaultdict(list)
    for r in rows:
        by[r["lecture"]].append(r)
    return cluster_bootstrap(by, lambda rs: mean([f(x) for x in rs]) if rs else None, n_boot=B, seed=SEED) if rows else {}


def dispersion(sets_by_slide):
    D = []
    for sl, sets in sets_by_slide.items():
        if len(sets) == 4:
            D.append(mean([jaccard_distance(a, b) for a, b in itertools.combinations(sets, 2)]))
    return len(D), mean(D)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--primary", nargs="+", required=True)
    ap.add_argument("--sens", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sample", default=os.path.join(ROOT, "configs/sensitivity_sample_v1.json"))
    a = ap.parse_args()
    sample = json.load(open(a.sample))
    prim = load(a.primary)
    os.makedirs(a.out, exist_ok=True)
    rows, seedrows, disprows = [], [], []
    cond_recs = {}
    for cdir in sorted(glob.glob(os.path.join(a.sens, "*", "*"))):
        if not os.path.isdir(os.path.join(cdir, "generations")):
            continue
        cond, subset = cdir.split(os.sep)[-2:]
        recs = load([cdir])
        cond_recs[(cond, subset)] = recs
        for m in MODELS:
            for t in ("concepts", "triples"):
                pairs = [(k, r, prim.get(k)) for k, r in recs.items() if k[2] == m and k[3] == t]
                if not pairs:
                    continue
                missing = sum(1 for _, _, p in pairs if p is None)
                pairs = [(k, r, p) for k, r, p in pairs if p is not None]
                both = [(k, r, p) for k, r, p in pairs if status(r) in ELIG and status(p) in ELIG]
                drows = [{"lecture": k[0], "d": jaccard_distance(iset(r), iset(p)), "dn": n_valid(r) - n_valid(p)} for k, r, p in both]
                bd, bn = boot(drows, lambda x: x["d"]), boot(drows, lambda x: x["dn"])
                img = lambda r: (r.get("preprocessing") or {}).get("image_tokens")  # noqa: E731
                rows.append({
                    "condition": cond, "subset": subset, "model": m, "task": t, "n_pairs": len(pairs), "n_expected": len(sample[subset]),
                    "complete": len(pairs) + missing == len(sample[subset]), "n_primary_missing": missing,
                    "input_ids_equal": sum(r.get("input_ids_sha256") == p.get("input_ids_sha256") for _, r, p in pairs),
                    "generated_ids_equal": sum(r.get("generated_ids_sha256") == p.get("generated_ids_sha256") for _, r, p in pairs),
                    "answer_bytes_equal": sum(r.get("answer_sha256") == p.get("answer_sha256") for _, r, p in pairs),
                    "status_equal": sum(status(r) == status(p) for _, r, p in pairs),
                    "eligible_condition": sum(status(r) in ELIG for _, r, _ in pairs), "eligible_primary": sum(status(p) in ELIG for _, _, p in pairs),
                    "n_both_eligible": len(both),
                    "normalized_set_identical": sum(iset(r) == iset(p) for _, r, p in both),
                    "mean_jaccard_distance": bd.get("point"), "jd_ci_low": bd.get("ci_low"), "jd_ci_high": bd.get("ci_high"),
                    "mean_delta_valid_items": bn.get("point"), "dn_ci_low": bn.get("ci_low"), "dn_ci_high": bn.get("ci_high"),
                    "grounded_share_condition": grounded_share([r for _, r, _ in both]), "grounded_share_primary": grounded_share([p for _, _, p in both]),
                    "mean_generate_s_condition": mean([r.get("generate_seconds") or 0 for _, r, _ in pairs]),
                    "mean_generate_s_primary": mean([p.get("generate_seconds") or 0 for _, _, p in pairs]),
                    "mean_image_tokens_condition": mean([img(r) for _, r, _ in pairs if img(r) is not None]),
                    "mean_image_tokens_primary": mean([img(p) for _, _, p in pairs if img(p) is not None]),
                })
    # cross-seed variability (sampling)
    seeds = sorted(c for c in cond_recs if c[0].startswith("sample_T07_seed"))
    for (c1, s1), (c2, s2) in itertools.combinations(seeds, 2):
        A, Bm = cond_recs[(c1, s1)], cond_recs[(c2, s2)]
        for m in MODELS:
            for t in ("concepts", "triples"):
                ks = [k for k in A if k in Bm and k[2] == m and k[3] == t]
                both = [k for k in ks if status(A[k]) in ELIG and status(Bm[k]) in ELIG]
                ds = [jaccard_distance(iset(A[k]), iset(Bm[k])) for k in both]
                seedrows.append({"seed_pair": f"{c1}|{c2}", "model": m, "task": t, "n_pairs": len(ks), "n_both_eligible": len(both),
                                 "answer_bytes_equal": sum(A[k].get("answer_sha256") == Bm[k].get("answer_sha256") for k in ks),
                                 "mean_jaccard_distance": mean(ds)})
    # cross-model dispersion under budget conditions vs primary on the same slides
    for cond in ("B1_matched_medium", "B2_low", "replay"):
        recs = cond_recs.get((cond, "core"))
        if not recs:
            continue
        slides = sorted({(k[0], k[1]) for k in recs})
        for t in ("concepts", "triples"):
            for label, src in (("condition", lambda k: recs.get(k) or (prim.get(k) if cond == "B1_matched_medium" else None)), ("primary", prim.get)):
                sets = {}
                for sl in slides:
                    ss = []
                    for m in MODELS:
                        r = src((*sl, m, t))
                        if r is not None and status(r) in ELIG:
                            ss.append(iset(r))
                    sets[sl] = ss
                n, d = dispersion(sets)
                disprows.append({"condition": cond, "task": t, "records": label, "n_slides_all4_eligible": n, "slide_macro_dispersion": d})

    def w(name, rs):
        if rs:
            with open(os.path.join(a.out, name), "w", newline="") as f:
                wr = csv.DictWriter(f, fieldnames=list(rs[0]))
                wr.writeheader()
                wr.writerows(rs)
    w("paired_vs_primary.csv", rows)
    w("cross_seed.csv", seedrows)
    w("dispersion_by_condition.csv", disprows)
    json.dump({"script_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(), "primary": a.primary, "sens": a.sens,
               "bootstrap": {"B": B, "seed": SEED, "unit": "lecture"}, "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "note": "sensitivity results; never pooled with the frozen primary analysis"}, open(os.path.join(a.out, "run_provenance.json"), "w"), indent=1)
    print(f"{len(rows)} paired rows, {len(seedrows)} seed rows, {len(disprows)} dispersion rows -> {a.out}")


if __name__ == "__main__":
    main()
