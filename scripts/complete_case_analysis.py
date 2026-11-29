"""Complete-case selection analysis for the four-model dispersion (n_pairs = 6). DESCRIPTIVE ONLY: reads the frozen publication analysis,
changes no metric and no frozen output. Primary identity (concepts: term, triples: spo), primary item set.

included = slide with all four models eligible (n_pairs = 6); excluded = at least one model ineligible (truncated / invalid JSON / ...).
Writes to <out>/:
  exclusion_pattern.csv      task x ineligible-model pattern x reason, n slides
  exclusion_by_lecture.csv   task x lecture: slides, excluded, rate
  features.csv               slide features (transcript, on-slide text, pictures, math, aspect) included vs excluded: n, mean, median,
                             standardized mean difference (pooled SD)
  model_output.csv           per eligible model: schema-valid items and generated tokens on included vs excluded slides
  pair_distances.csv         each model pair, both eligible: mean exact Jaccard distance on included vs excluded slides, difference with
                             lecture-cluster bootstrap CI (B = 10,000, seed 20261028)
  dispersion_views.csv       dispersion by eligibility rule: n_pairs = 6 (frozen headline), n_pairs >= 1, excluded slides only (available pairs),
                             pair-weighted over all available pairs; lecture-cluster bootstrap CI for each 'estimate'
Usage: python3 -I scripts/complete_case_analysis.py results/analysis/publication_v1 results/analysis/complete_case_v1
"""
import collections
import csv
import hashlib
import json
import os
import statistics
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
from slidechain_rev.metrics import cluster_bootstrap  # noqa: E402

SHORT = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B", "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B",
         "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}
PRIM = {"concepts": "term", "triples": "spo"}
FEATURES = ["transcript_words", "transcript_chars", "transcript_math_chars", "onslide_text_chars", "n_pictures", "picture_area_frac",
            "n_graphic_frames", "onslide_math_chars", "aspect_4_3"]
B, SEED = 10000, 20261028


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def smd(a, b):
    if len(a) < 2 or len(b) < 2:
        return None
    sd = ((statistics.variance(a) + statistics.variance(b)) / 2) ** 0.5
    return (mean(a) - mean(b)) / sd if sd else None


def write(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def r6(x):
    return None if x is None else round(x, 6)


def main(adir, out):
    os.makedirs(out, exist_ok=True)
    sa = [r for r in csv.DictReader(open(os.path.join(adir, "slide_agreement.csv")))
          if r["itemset"] == "primary" and r["identity"] == PRIM[r["task"]]]
    inv = {(r["model"], int(r["lecture"]), int(r["slide"]), r["task"]): r for r in csv.DictReader(open(os.path.join(adir, "inventory.csv")))}
    feats = {(int(r["lecture"]), int(r["slide"])): r for r in csv.DictReader(open(os.path.join(ROOT, "results/pilot/slide_features.csv")))}
    size = {}  # image size: read from the source image header (not stored in the analysis outputs)
    from PIL import Image
    for (lec, s) in feats:
        with Image.open(os.path.join("/scratch/manikm", f"Lecture {lec}", "Images", f"Slide{s}.JPG")) as im:
            size[(lec, s)] = im.size
    pairs = [c for c in sa[0] if c.startswith("d[")]
    pat, bylec, frows, mrows, prows, drows = collections.Counter(), [], [], [], [], []
    for task in ("concepts", "triples"):
        rows = [r for r in sa if r["task"] == task]
        inc = [r for r in rows if r["n_pairs"] == "6"]
        exc = [r for r in rows if r["n_pairs"] != "6"]
        for r in exc:
            pat[(task, r["ineligible"])] += 1
        lec_n = collections.Counter(int(r["lecture"]) for r in rows)
        lec_x = collections.Counter(int(r["lecture"]) for r in exc)
        bylec += [{"task": task, "lecture": l, "slides": lec_n[l], "excluded": lec_x[l], "excluded_rate": round(lec_x[l] / lec_n[l], 4)}
                  for l in sorted(lec_n)]
        key = lambda r: (int(r["lecture"]), int(r["slide"]))  # noqa: E731

        def fval(r, f):
            if f == "aspect_4_3":
                w, h = size[key(r)]
                return float(abs(w / h - 4 / 3) < 0.01)
            v = feats[key(r)][f]
            return float(v == "True") if v in ("True", "False") else float(v)
        for f in FEATURES:
            a, b = [fval(r, f) for r in inc], [fval(r, f) for r in exc]
            frows.append({"task": task, "feature": f, "n_included": len(a), "mean_included": r6(mean(a)), "median_included": statistics.median(a),
                          "n_excluded": len(b), "mean_excluded": r6(mean(b)), "median_excluded": statistics.median(b) if b else None,
                          "smd_excluded_minus_included": r6(smd(b, a))})
        for m in SHORT:
            for label, grp in (("included", inc), ("excluded", exc)):
                rr = [inv[(m, *key(r), task)] for r in grp]
                el = [x for x in rr if x["eligible"] == "True"]
                mrows.append({"task": task, "model": SHORT[m], "slides": label, "n_slides": len(grp), "n_eligible": len(el),
                              "mean_schema_valid_items": r6(mean([int(x["n_items_schema_valid"]) for x in el])),
                              "mean_generated_tokens_all": r6(mean([int(x["generated_token_count"] or 0) for x in rr]))})
        for p in pairs:
            data = [{"lecture": int(r["lecture"]), "d": float(r[p]), "inc": r["n_pairs"] == "6"} for r in rows if r[p] != ""]
            di, de = [x["d"] for x in data if x["inc"]], [x["d"] for x in data if not x["inc"]]
            by = collections.defaultdict(list)
            for x in data:
                by[x["lecture"]].append(x)

            def diff(xs):
                a, b = [x["d"] for x in xs if not x["inc"]], [x["d"] for x in xs if x["inc"]]
                return mean(a) - mean(b) if a and b else None
            bt = cluster_bootstrap(by, diff, n_boot=B, seed=SEED) if de else {}
            prows.append({"task": task, "pair": p[2:-1], "n_included": len(di), "mean_d_included": r6(mean(di)), "n_excluded": len(de),
                          "mean_d_excluded": r6(mean(de)), "diff_excluded_minus_included": r6(bt.get("point")),
                          "diff_ci_low": r6(bt.get("ci_low")), "diff_ci_high": r6(bt.get("ci_high")),
                          "n_undefined_replicates": bt.get("n_undefined_replicates")})
        def view(name, rule, sel, pair_weighted=False):
            # slide-macro: mean of per-slide dispersion; pair-weighted: mean over all available model-pair distances (pooled)
            by = collections.defaultdict(list)
            for r in rows:
                if sel(r):
                    by[int(r["lecture"])].append(r)
            if pair_weighted:
                f = lambda rs: mean([float(r[p]) for r in rs for p in pairs if r[p] != ""])  # noqa: E731
            else:
                f = lambda rs: mean([float(r["dispersion"]) for r in rs])  # noqa: E731
            bt = cluster_bootstrap(by, f, n_boot=B, seed=SEED)
            sl = [r for v in by.values() for r in v]
            return {"task": task, "view": name, "n_slides": len(sl), "slide_macro_dispersion": r6(mean([float(r["dispersion"]) for r in sl])),
                    "eligibility_rule": rule, "n_model_pairs": sum(r[p] != "" for r in sl for p in pairs),
                    "estimate": r6(bt["point"]), "ci_low": r6(bt["ci_low"]), "ci_high": r6(bt["ci_high"])}
        drows += [view("n_pairs=6 (frozen headline)", "complete case: all 4 models eligible (6 pairs)", lambda r: r["n_pairs"] == "6"),
                  view("n_pairs>=1 (all slides with any pair)", "pairwise-available: >= 2 models eligible; slide mean over its available pairs",
                       lambda r: r["dispersion"] != "" and int(r["n_pairs"]) >= 1),
                  view("excluded slides only, available pairs", "slides with 1-5 available pairs (not in the headline)",
                       lambda r: r["dispersion"] != "" and 1 <= int(r["n_pairs"]) < 6),
                  view("pair-weighted, all available pairs", "pairwise-available: every eligible model pair on every slide, pooled",
                       lambda r: r["dispersion"] != "" and int(r["n_pairs"]) >= 1, pair_weighted=True),
                  {"task": task, "view": "slides with no pair (n_pairs=0)", "n_slides": sum(r["n_pairs"] == "0" for r in rows), "slide_macro_dispersion": None,
                   "eligibility_rule": "fewer than 2 models eligible", "n_model_pairs": 0, "estimate": None, "ci_low": None, "ci_high": None}]
    write(os.path.join(out, "exclusion_pattern.csv"),
          [{"task": t, "ineligible": i, "n_slides": n} for (t, i), n in sorted(pat.items(), key=lambda kv: (kv[0][0], -kv[1]))])
    write(os.path.join(out, "exclusion_by_lecture.csv"), bylec)
    write(os.path.join(out, "features.csv"), frows)
    write(os.path.join(out, "model_output.csv"), mrows)
    write(os.path.join(out, "pair_distances.csv"), prows)
    write(os.path.join(out, "dispersion_views.csv"), drows)
    json.dump({"script_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(), "analysis_dir": adir,
               "inputs_sha256": {n: hashlib.sha256(open(os.path.join(adir, n), "rb").read()).hexdigest() for n in ("slide_agreement.csv", "inventory.csv")},
               "bootstrap": {"B": B, "seed": SEED, "unit": "lecture"}, "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "note": "descriptive selection analysis; frozen metrics unchanged"}, open(os.path.join(out, "run_provenance.json"), "w"), indent=1)
    print(f"-> {out}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
