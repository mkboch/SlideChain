"""Analysis of modality ablation v1, implementing exactly the outcomes pre-registered in configs/modality_ablation_v1.json.
Never mixed into primary results. Reads results/runs/modality_v1/<condition>/annotation161/ and (frame check only) the frozen primary records.

Outputs (results/modality_ablation/v1/, content-free aggregates):
  failures.csv         model x condition x task: records, status counts, eligibility rate (ok_nonempty | ok_empty), completeness
  density.csv          schema-valid items per eligible record (slide mean, cluster CI; Hajek design-weighted mean for 'all'), by content type
  within_model.csv     each condition vs M_combined, same model and slide, both eligible: mean exact-match Jaccard distance (CI), share identical
  cross_model.csv      per condition: slide-macro mean pairwise distance over the 3 model pairs, slides eligible for all 3 models (complete case)
  transcript_overlap.csv  share of schema-valid items whose term (or s and o) occurs verbatim in the normalized transcript (pooled ratio, CI)
  declared_modality.csv   item self-declared modalities: text / image / both / other (descriptive)
  frame_check.csv      M_combined vs the frozen primary record (differs only in the system text)
  run_provenance.json  inputs, completeness, file hashes
Item identity = metric spec v1.0 (concepts: normalized term; triples: normalized s-p-o; empty-empty distance 0). CIs: lecture-cluster bootstrap,
B = 2000, seed 20261028. No correctness claim: density, overlap and declared modality are behavioural descriptions.
Usage: python3 -I scripts/analyze_modality_ablation.py [--out DIR]   (--out only for dry runs on partial data)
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

RUNS = os.path.join(ROOT, "results/runs/modality_v1")
OUT = os.path.join(ROOT, "results/modality_ablation/v1")
PREREG = os.path.join(ROOT, "configs/modality_ablation_v1.json")
SAMPLE = os.path.join(ROOT, "annotations/sampling_manifest_FINAL.csv")
FROZEN = os.path.join(ROOT, "results/production/freeze_v1/analysis_input_manifest.tsv")
CONDS = ["M_combined", "M_image_only", "M_transcript_only", "M_blank_image"]
MODELS = ["Qwen/Qwen2-VL-7B-Instruct", "Qwen/Qwen3-VL-4B-Instruct", "llava-hf/llava-onevision-qwen2-7b-ov-hf"]
TASKS = ("concepts", "triples")
ELIG = {"ok_nonempty", "ok_empty"}
B, SEED = 2000, 20261028
CTYPES = ["all", "image_rich", "mathematical", "text_heavy", "other"]


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def status(r):
    return "harness_error" if r["generation_status"] == "generation_error" else (r.get("parse") or {}).get("status")


def valid(r):
    return [i for i in (r.get("parse") or {}).get("items", []) if i.get("schema_valid")]


def iset(r):
    key = (lambda it: concept_key(it, "term")) if r["task"] == "concepts" else (lambda it: triple_key(it, "spo"))
    return item_set(valid(r), key)[0]


def grounded(r, it):
    return bool(it.get("grounded_in_transcript")) if r["task"] == "concepts" else bool(it.get("s_grounded_in_transcript") and it.get("o_grounded_in_transcript"))


def declared(it):
    m = it.get("modalities")
    if not isinstance(m, list) or not it.get("modalities_valid", True):
        return "other"
    s = set(m)
    return {frozenset({"text"}): "text", frozenset({"image"}): "image", frozenset({"text", "image"}): "both"}.get(frozenset(s), "other")


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def boot_mean(rows, f):
    by = collections.defaultdict(list)
    for r in rows:
        by[r["lecture"]].append(f(r))
    return cluster_bootstrap(by, lambda xs: mean(xs), n_boot=B, seed=SEED) if rows else {}


def boot_ratio(rows):
    """rows: dicts with lecture, num, den -> pooled sum(num)/sum(den) with cluster CI."""
    by = collections.defaultdict(list)
    for r in rows:
        by[r["lecture"]].append(r)
    stat = lambda rs: (sum(x["num"] for x in rs) / sum(x["den"] for x in rs)) if sum(x["den"] for x in rs) else None  # noqa: E731
    return cluster_bootstrap(by, stat, n_boot=B, seed=SEED) if rows else {}


def load_dir(d):
    out = {}
    for f in glob.glob(os.path.join(d, "generations", "*", "L*.json")):
        r = json.load(open(f))
        out[(r["lecture"], r["slide"], r["model"], r["task"])] = r
    return out


def ci(b):
    return {"estimate": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high")}


def write(name, rows):
    if not rows:
        return
    with open(os.path.join(OUT, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()})


def main():
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    OUT = ap.parse_args().out
    man = {(int(r["lecture"]), int(r["slide"])): r for r in csv.DictReader(open(SAMPLE)) if r["role"] == "analysis"}
    ctype = {k: v["content_type"] for k, v in man.items()}
    pi = {k: float(v["inclusion_prob"]) for k, v in man.items()}
    C = {c: load_dir(os.path.join(RUNS, c, "annotation161")) for c in CONDS}
    os.makedirs(OUT, exist_ok=True)
    in_ct = lambda k, ct: ct == "all" or ctype[k] == ct  # noqa: E731

    fail, dens, within, cross, over, decl = [], [], [], [], [], []
    for m in MODELS:
        for c in CONDS:
            for t in TASKS:
                recs = {k[:2]: r for k, r in C[c].items() if k[2] == m and k[3] == t and k[:2] in man}
                st = collections.Counter(status(r) for r in recs.values())
                guard_fail = sum(1 for r in recs.values() if r.get("modality_condition") != c)
                fail.append({"model": m, "condition": c, "task": t, "n_expected": len(man), "n_records": len(recs), "complete": len(recs) == len(man),
                             "eligible": sum(st[s] for s in ELIG), "eligible_rate": (sum(st[s] for s in ELIG) / len(recs)) if recs else None,
                             "ok_nonempty": st["ok_nonempty"], "ok_empty": st["ok_empty"], "harness_error": st["harness_error"],
                             "other_ineligible": sum(v for s, v in st.items() if s not in ELIG | {"harness_error"}),
                             "ineligible_states": "|".join(f"{s}:{v}" for s, v in sorted(st.items(), key=lambda x: str(x[0])) if s not in ELIG),
                             "hit_token_limit": sum(r["generation_status"] == "hit_token_limit" for r in recs.values()),
                             "condition_label_mismatch": guard_fail,
                             "mean_generate_s": mean([r.get("generate_seconds") or 0 for r in recs.values()]),
                             "mean_input_tokens": mean([r.get("input_token_count") for r in recs.values() if r.get("input_token_count")])})
                for ct in CTYPES:
                    el = [{"lecture": k[0], "k": k, "n": len(valid(r))} for k, r in recs.items() if status(r) in ELIG and in_ct(k, ct)]
                    b = boot_mean(el, lambda x: x["n"])
                    w = sum(1 / pi[x["k"]] for x in el)
                    dens.append({"model": m, "condition": c, "task": t, "content_type": ct, "n_eligible": len(el),
                                 "mean_items": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high"),
                                 "hajek_weighted_mean": (sum(x["n"] / pi[x["k"]] for x in el) / w) if (ct == "all" and w) else None,
                                 "share_empty": mean([x["n"] == 0 for x in el])})
                    ov = [{"lecture": k[0], "num": sum(grounded(r, i) for i in valid(r)), "den": len(valid(r))}
                          for k, r in recs.items() if status(r) in ELIG and in_ct(k, ct)]
                    bo = boot_ratio(ov)
                    over.append({"model": m, "condition": c, "task": t, "content_type": ct, "n_items": sum(x["den"] for x in ov),
                                 "transcript_overlap_share": bo.get("point"), "ci_low": bo.get("ci_low"), "ci_high": bo.get("ci_high")})
                    if ct == "all":
                        dc = collections.Counter(declared(i) for k, r in recs.items() if status(r) in ELIG for i in valid(r))
                        n = sum(dc.values())
                        decl.append({"model": m, "condition": c, "task": t, "n_items": n,
                                     **{f"share_{x}": (dc[x] / n if n else None) for x in ("text", "image", "both", "other")}})
                if c != "M_combined":
                    base = {k[:2]: r for k, r in C["M_combined"].items() if k[2] == m and k[3] == t and k[:2] in man}
                    for ct in CTYPES:
                        both = [(k, recs[k], base[k]) for k in sorted(set(recs) & set(base))
                                if status(recs[k]) in ELIG and status(base[k]) in ELIG and in_ct(k, ct)]
                        rows = [{"lecture": k[0], "d": jaccard_distance(iset(a), iset(b)), "same": iset(a) == iset(b),
                                 "dn": len(valid(a)) - len(valid(b))} for k, a, b in both]
                        bd, bn = boot_mean(rows, lambda x: x["d"]), boot_mean(rows, lambda x: x["dn"])
                        within.append({"model": m, "condition": c, "versus": "M_combined", "task": t, "content_type": ct, "n_both_eligible": len(rows),
                                       "mean_jaccard_distance": bd.get("point"), "ci_low": bd.get("ci_low"), "ci_high": bd.get("ci_high"),
                                       "share_identical_sets": mean([x["same"] for x in rows]),
                                       "mean_delta_items": bn.get("point"), "delta_ci_low": bn.get("ci_low"), "delta_ci_high": bn.get("ci_high")})
    for c in CONDS:
        for t in TASKS:
            for ct in CTYPES:
                rows = []
                for k in sorted(man):
                    rs = [C[c].get((k[0], k[1], m, t)) for m in MODELS]
                    if all(r is not None and status(r) in ELIG for r in rs) and in_ct(k, ct):
                        S = [iset(r) for r in rs]
                        rows.append({"lecture": k[0], "d": mean([jaccard_distance(a, b) for a, b in itertools.combinations(S, 2)])})
                b = boot_mean(rows, lambda x: x["d"])
                n_any = sum(1 for k in man if in_ct(k, ct) and all(C[c].get((k[0], k[1], m, t)) is not None for m in MODELS))
                cross.append({"condition": c, "task": t, "content_type": ct, "n_slides_all_records": n_any, "n_slides_complete_case": len(rows),
                              "n_model_pairs": 3, "mean_pairwise_jaccard_distance": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high")})

    # frame check: M_combined vs frozen primary (same slide, model, task)
    frozen = {}
    for r in csv.DictReader(open(FROZEN), delimiter="\t"):
        if "/generations/" in r["relpath"]:
            f = r["relpath"].rsplit("/", 1)[1]
            lec, s = int(f.split("_")[0][1:]), int(f.split("_")[1][1:])
            if (lec, s) in man:
                frozen[r["relpath"]] = r["sha256"]
    prim = {}
    for rel, h in frozen.items():
        p = os.path.join(ROOT, rel)
        if sha(p) != h:
            sys.exit(f"frozen record changed: {rel}")
        g = json.load(open(p))
        prim[(g["lecture"], g["slide"], g["model"], g["task"])] = g
    frame = []
    for m in MODELS:
        for t in TASKS:
            ks = [k for k in C["M_combined"] if k[2] == m and k[3] == t and k[:2] in man and k in prim]
            both = [k for k in ks if status(C["M_combined"][k]) in ELIG and status(prim[k]) in ELIG]
            rows = [{"lecture": k[0], "d": jaccard_distance(iset(C["M_combined"][k]), iset(prim[k]))} for k in both]
            b = boot_mean(rows, lambda x: x["d"])
            frame.append({"model": m, "task": t, "n_pairs": len(ks), "n_both_eligible": len(both),
                          "answer_bytes_equal": sum(C["M_combined"][k].get("answer_sha256") == prim[k].get("answer_sha256") for k in ks),
                          "status_equal": sum(status(C["M_combined"][k]) == status(prim[k]) for k in ks),
                          "eligible_combined": sum(status(C["M_combined"][k]) in ELIG for k in ks), "eligible_primary": sum(status(prim[k]) in ELIG for k in ks),
                          "mean_jaccard_distance": b.get("point"), "ci_low": b.get("ci_low"), "ci_high": b.get("ci_high"),
                          "share_identical_sets": mean([iset(C["M_combined"][k]) == iset(prim[k]) for k in both])})

    for name, rows in (("failures.csv", fail), ("density.csv", dens), ("within_model.csv", within), ("cross_model.csv", cross),
                       ("transcript_overlap.csv", over), ("declared_modality.csv", decl), ("frame_check.csv", frame)):
        write(name, rows)
    cond_files = {os.path.relpath(p, ROOT): sha(p) for p in sorted(glob.glob(os.path.join(RUNS, "*", "annotation161", "modality_condition_*.json")))}
    ledgers = {os.path.relpath(p, ROOT): sha(p) for p in sorted(glob.glob(os.path.join(RUNS, "*", "annotation161", "ledger", "*.jsonl")))}
    prov = {"generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "preregistration": os.path.relpath(PREREG, ROOT),
            "preregistration_sha256": sha(PREREG), "sample_sha256": sha(SAMPLE), "script_sha256": sha(__file__),
            "records": {c: len(C[c]) for c in CONDS}, "records_expected_per_condition": len(man) * len(MODELS) * len(TASKS),
            "complete": all(len(C[c]) == len(man) * len(MODELS) * len(TASKS) for c in CONDS),
            "frozen_primary_records_rehashed": len(frozen), "condition_files_sha256": cond_files, "ledgers_sha256": ledgers,
            "bootstrap": {"B": B, "seed": SEED, "cluster": "lecture"},
            "excluded_model": "OpenGVLab/InternVL3-14B (3-GPU protocol; 2-GPU cap)",
            "outputs_sha256": {n: sha(os.path.join(OUT, n)) for n in sorted(os.listdir(OUT)) if n.endswith(".csv")}}
    json.dump(prov, open(os.path.join(OUT, "run_provenance.json"), "w"), indent=1)
    print(json.dumps({"records": prov["records"], "complete": prov["complete"]}))


if __name__ == "__main__":
    main()
