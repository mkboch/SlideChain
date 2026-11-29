"""Part 3: primary dataset inventory, independent re-parse of every generation record, output-validity statistics.

Inputs (read-only): results/production/freeze_v1/analysis_input_manifest.tsv (the frozen list of 8,936 records)
and every record it lists; the course folders ($SLIDECHAIN_DATA_ROOT/Lecture N/{Images,Texts}) are HASHED only, never read
into any export. Writes generation/*.csv and a private item-set cache in WORK (not packaged: it holds model text).
"""
from __future__ import annotations

import collections
import json
import pickle
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (MODELS, OUT, ROOT, SHORT, TASKS, WORK, Master, norm, norm_pred, read_csv, rel, sha256_file,
                    write_csv, write_json)

COURSE = Path(__import__("os").environ.get("SLIDECHAIN_DATA_ROOT", "data/course"))  # restricted course material (not distributed)
MANIFEST = ROOT / "results/production/freeze_v1/analysis_input_manifest.tsv"
G = OUT / "generation"


# ----------------------------------------------------------------------------- independent parser (spec §2b)
def strip_fence(s: str):
    s = s.strip()
    if len(s) >= 6 and s.startswith("```") and s.endswith("```"):
        inner = s[3:-3]
        i = 0
        while i < len(inner) and inner[i].isalpha():   # optional language tag, e.g. ```json
            i += 1
        return inner[i:].strip(), True
    return s, False


def parse(answer, task, hit_limit):
    if not isinstance(answer, str) or not answer.strip():
        return "empty_answer", [], False
    body, fenced = strip_fence(answer)
    try:
        obj = json.loads(body)
    except ValueError:
        return ("truncated" if hit_limit else "invalid_json"), [], fenced
    if not isinstance(obj, dict) or not isinstance(obj.get(task), list):
        return "schema_invalid", [], fenced
    return ("ok_nonempty" if obj[task] else "ok_empty"), obj[task], fenced


def concept_ok(it):
    return isinstance(it, dict) and isinstance(it.get("term"), str) and bool(norm(it["term"]))


def triple_ok(it):
    return isinstance(it, dict) and all(isinstance(it.get(k), str) and norm(it[k]) for k in ("s", "p", "o"))


def main():
    M = Master("generation", "scripts/s01_generation.py")
    man_all = read_csv(MANIFEST, "\t")
    ledger_entries = [r for r in man_all if "/generations/" not in r["relpath"]]
    ledger_bad = sum(sha256_file(ROOT / r["relpath"]) != r["sha256"] for r in ledger_entries)
    man = [r for r in man_all if "/generations/" in r["relpath"]]
    assert len(man) == 8936, len(man)
    recs, inv, hash_bad = {}, [], 0
    item_cache = {}
    course_hash_cache = {}
    course_checks = collections.Counter()
    for row in man:
        p = ROOT / row["relpath"]
        h = sha256_file(p)
        if h != row["sha256"]:
            hash_bad += 1
        d = json.loads(p.read_text())
        task, model = d["task"], d["model"]
        L, S = int(d["lecture"]), int(d["slide"])
        gen_status = d.get("generation_status")
        hit = (d.get("generated_token_count") or 0) >= (d.get("max_new_tokens") or 10**9) and d.get("stop_reason") != "eos"
        if gen_status == "harness_error" or d.get("answer_text") is None and gen_status not in ("completed_eos", "hit_token_limit"):
            mine, items, fenced = "harness_error", [], False
        else:
            mine, items, fenced = parse(d.get("answer_text"), task, hit)
        stored = (d.get("parse") or {}).get("status")
        ok = concept_ok if task == "concepts" else triple_ok
        valid = [it for it in items if ok(it)]
        if task == "concepts":
            keys = [norm(it["term"]) for it in valid]
            cats = collections.defaultdict(set)
            for it in valid:
                cats[norm(it["term"])].add(norm(it.get("category")))
            cache = {"term": frozenset(keys), "cats": {k: frozenset(v) for k, v in cats.items()},
                     "termcat": frozenset((norm(it["term"]), norm(it.get("category"))) for it in valid)}
        else:
            keys = [(norm(it["s"]), norm_pred(it["p"]), norm(it["o"])) for it in valid]
            cache = {"spo": frozenset(keys), "so": frozenset((k[0], k[2]) for k in keys),
                     "raw": [(it["s"], it["p"], it["o"]) for it in valid]}
        eligible = mine in ("ok_nonempty", "ok_empty")
        # course-material integrity: hash the slide image and transcript the record claims to have used
        for kind, sub, ext in (("image", "Images", "JPG"), ("transcript", "Texts", "txt")):
            f = COURSE / f"Lecture {L}" / sub / f"Slide{S}.{ext}"
            if f not in course_hash_cache:
                course_hash_cache[f] = sha256_file(f) if f.is_file() else None
            want = d.get(f"{kind}_sha256")
            course_checks[(kind, "match" if course_hash_cache[f] == want else ("missing" if course_hash_cache[f] is None else "mismatch"))] += 1
        r = {"lecture": L, "slide": S, "model": model, "task": task, "revision": d.get("revision"),
             "attempt_number": d.get("attempt_number"), "n_prior_attempts": len(d.get("prior_attempt_ids") or []),
             "generation_status": gen_status, "stop_reason": d.get("stop_reason"),
             "generated_token_count": d.get("generated_token_count"), "max_new_tokens": d.get("max_new_tokens"),
             "input_token_count": d.get("input_token_count"), "generate_seconds": d.get("generate_seconds"),
             "hit_token_limit_recomputed": hit, "code_fence_removed": fenced,
             "status_recomputed": mine, "status_stored": stored, "status_agrees": mine == stored,
             "eligible": eligible, "n_items_raw": len(items), "n_items_schema_valid": len(valid),
             "n_unique_keys": len(set(keys)), "n_within_model_duplicates": len(keys) - len(set(keys)),
             "prompt_spec_sha256": d.get("prompt_spec_sha256"), "run": d.get("exp_id"),
             "record_sha256": h}
        recs[(model, L, S, task)] = r
        item_cache[(model, L, S, task)] = cache if eligible else None
        inv.append(r)

    # ------------------------------------------------------------------ private caches for later scripts
    WORK.mkdir(parents=True, exist_ok=True)
    with open(WORK / "item_sets.pkl", "wb") as f:
        pickle.dump({"records": recs, "items": item_cache}, f)

    # ------------------------------------------------------------------ inventory checks
    slides = sorted({(r["lecture"], r["slide"]) for r in inv})
    lectures = sorted({l for l, _ in slides})
    per_combo = collections.Counter((r["model"], r["task"]) for r in inv)
    dupes = len(inv) - len({(r["model"], r["lecture"], r["slide"], r["task"]) for r in inv})
    # files on disk under the runs that are NOT in the frozen manifest (superseded attempts, extra runs)
    listed = {row["relpath"] for row in man}
    on_disk = set()
    for run in json.loads((ROOT / "results/production/freeze_v1/dataset_audit.json").read_text())["runs"]:
        for p in (ROOT / run / "generations").rglob("*.json"):
            on_disk.add(rel(p))
    extra = sorted(on_disk - listed)
    disagree = [r for r in inv if not r["status_agrees"]]
    revisions = collections.defaultdict(set)
    for r in inv:
        revisions[r["model"]].add(r["revision"])

    write_csv(G / "generation_attempt_inventory.csv", inv)

    # ------------------------------------------------------------------ status tables
    STAT = ["ok_nonempty", "ok_empty", "truncated", "invalid_json", "schema_invalid", "empty_answer", "harness_error"]

    def tab(rows):
        c = collections.Counter(r["status_recomputed"] for r in rows)
        n = len(rows)
        elig = c["ok_nonempty"] + c["ok_empty"]
        fail = n - elig
        out = {"n_attempts": n, **{s: c[s] for s in STAT}, "eligible": elig, "failed": fail,
               "eligible_rate": elig / n if n else None, "failure_rate": fail / n if n else None,
               "truncation_rate": c["truncated"] / n if n else None,
               "hit_token_limit_recomputed": sum(r["hit_token_limit_recomputed"] for r in rows),
               "hit_token_limit_but_valid_json": sum(r["hit_token_limit_recomputed"] and r["status_recomputed"] in ("ok_nonempty", "ok_empty", "schema_invalid") for r in rows),
               "status_disagreements_vs_stored": sum(not r["status_agrees"] for r in rows)}
        return out

    summ = tab(inv)
    write_csv(G / "generation_summary.csv", [{"scope": "all 4 models x 2 tasks x 1,117 slides", **summ,
                                              "n_lectures": len(lectures), "n_slides": len(slides),
                                              "n_models": len(per_combo) // 2, "duplicate_records": dupes,
                                              "record_hash_mismatches_vs_frozen_manifest": hash_bad,
                                              "ledger_files_in_manifest": len(ledger_entries), "ledger_hash_mismatches": ledger_bad,
                                              "records_with_attempt_number_gt1": sum((r["attempt_number"] or 1) > 1 for r in inv),
                                              "generation_files_on_disk_not_in_manifest": len(extra)}])
    bymt = []
    for m in MODELS:
        for t in TASKS:
            rows = [r for r in inv if r["model"] == m and r["task"] == t]
            bymt.append({"model": m, "model_short": SHORT[m], "task": t, "revision": ";".join(sorted(revisions[m])), **tab(rows)})
    write_csv(G / "generation_by_model_task.csv", bymt)
    bylec = []
    for l in lectures:
        for m in MODELS:
            for t in TASKS:
                rows = [r for r in inv if r["lecture"] == l and r["model"] == m and r["task"] == t]
                bylec.append({"lecture": l, "model": m, "model_short": SHORT[m], "task": t, **tab(rows)})
        rows = [r for r in inv if r["lecture"] == l]
        bylec.append({"lecture": l, "model": "ALL", "model_short": "ALL", "task": "both", **tab(rows)})
    write_csv(G / "generation_by_lecture.csv", bylec)

    # failure reasons: cross-tab of generation status x recomputed answer status, per model x task
    fr = collections.Counter((r["model"], r["task"], r["generation_status"], r["stop_reason"], r["status_recomputed"], r["status_stored"]) for r in inv)
    write_csv(G / "generation_failure_reasons.csv",
              [{"model": k[0], "model_short": SHORT[k[0]], "task": k[1], "generation_status": k[2], "stop_reason": k[3],
                "answer_status_recomputed": k[4], "answer_status_stored": k[5], "n": v,
                "is_failure": k[4] not in ("ok_nonempty", "ok_empty")} for k, v in sorted(fr.items(), key=lambda x: (MODELS.index(x[0][0]), x[0][1:]))])

    # output density: counts of schema-valid items per record, three denominators
    dens = []
    for m in MODELS:
        for t in TASKS:
            rows = [r for r in inv if r["model"] == m and r["task"] == t]
            for scope, sel in (("eligible (ok_nonempty+ok_empty)", [r for r in rows if r["eligible"]]),
                               ("nonempty valid (ok_nonempty)", [r for r in rows if r["status_recomputed"] == "ok_nonempty"]),
                               ("all attempts (failures counted as 0 items; descriptive only)", rows)):
                v = [r["n_unique_keys"] if r["eligible"] else 0 for r in sel]
                if not v:
                    continue
                q = statistics.quantiles(v, n=4, method="inclusive") if len(v) > 1 else [v[0]] * 3
                dens.append({"model": m, "model_short": SHORT[m], "task": t, "denominator": scope, "n_records": len(v),
                             "unit": "unique normalised item keys per record (schema-valid items, within-model duplicates collapsed)",
                             "mean": statistics.fmean(v), "median": statistics.median(v), "sd": statistics.stdev(v) if len(v) > 1 else 0.0,
                             "q1": q[0], "q3": q[2], "iqr": q[2] - q[0], "min": min(v), "max": max(v),
                             "n_empty_sets": sum(1 for r in sel if r["status_recomputed"] == "ok_empty"),
                             "mean_raw_items": statistics.fmean(r["n_items_raw"] for r in sel),
                             "mean_schema_valid_items_with_dupes": statistics.fmean(r["n_items_schema_valid"] for r in sel)})
    write_csv(G / "generation_output_density.csv", dens)
    # figure-ready histogram bins (exact integer counts)
    hist = []
    for m in MODELS:
        for t in TASKS:
            c = collections.Counter(r["n_unique_keys"] for r in inv if r["model"] == m and r["task"] == t and r["eligible"])
            for k in range(0, max(c) + 1 if c else 0):
                hist.append({"figure_id": "G-density-hist", "model": m, "model_short": SHORT[m], "task": t,
                             "items_per_eligible_record": k, "n_records": c.get(k, 0)})
    write_csv(OUT / "figure_data" / "fig_generation_density_histogram.csv", hist)

    # outcome stacked bars (figure-ready)
    fo = []
    for r in bymt:
        for s in STAT:
            fo.append({"figure_id": "G-outcomes", "model": r["model"], "model_short": r["model_short"], "task": r["task"],
                       "status": s, "n": r[s], "share": r[s] / r["n_attempts"], "denominator": r["n_attempts"]})
    write_csv(OUT / "figure_data" / "fig_generation_outcomes.csv", fo)

    # truncation-rescue pilot (separate experiment; aggregate-verified)
    tr = json.loads((ROOT / "results/truncation_rescue_v1/summary.json").read_text())
    write_json(G / "truncation_rescue_summary_copy.json", tr)

    write_json(WORK / "generation_checks.json", {
        "n_records": len(inv), "n_slides": len(slides), "n_lectures": len(lectures),
        "slides_per_lecture": {l: sum(1 for x in slides if x[0] == l) for l in lectures},
        "per_model_task": {f"{k[0]}|{k[1]}": v for k, v in per_combo.items()}, "duplicates": dupes,
        "hash_mismatch": hash_bad, "status_disagreements": [(r["model"], r["lecture"], r["slide"], r["task"], r["status_recomputed"], r["status_stored"]) for r in disagree],
        "extra_files_not_in_manifest": extra[:50], "n_extra_files": len(extra),
        "course_material_hash_checks": {f"{k[0]}:{k[1]}": v for k, v in course_checks.items()},
        "revisions": {k: sorted(v) for k, v in revisions.items()},
        "max_new_tokens": sorted({r["max_new_tokens"] for r in inv}),
        "prompt_spec_sha256": sorted({r["prompt_spec_sha256"] for r in inv}),
    })

    # ------------------------------------------------------------------ master rows
    src = "results/production/freeze_v1/analysis_input_manifest.tsv"
    st = "RAW-RECOMPUTED"
    M.add("GEN-lectures", "Lectures in the primary corpus", len(lectures), "lectures", st, source=src, previous=23)
    M.add("GEN-slides", "Aligned slides (image + transcript) in the primary corpus", len(slides), "slides", st, source=src, previous=1117,
          notes=f"course-material hashes: {dict((f'{k[0]}:{k[1]}', v) for k, v in course_checks.items())}")
    M.add("GEN-attempts", "Primary task attempts (4 models x 2 tasks x slides)", summ["n_attempts"], "records", st, source=src, previous=8936)
    for key, prev, name in (("eligible", 8466, "Eligible (schema-valid) outputs"), ("ok_nonempty", 8346, "Valid non-empty outputs"),
                            ("ok_empty", 120, "Valid empty outputs"), ("truncated", 418, "Truncated outputs (token limit, JSON incomplete)"),
                            ("invalid_json", 52, "Invalid-JSON outputs (stopped normally, not one JSON value)"),
                            ("schema_invalid", None, "Schema-invalid outputs"), ("empty_answer", None, "Empty answers"),
                            ("harness_error", None, "Harness errors")):
        M.add(f"GEN-{key}", name, summ[key], "records", st, n=summ["n_attempts"], denom="all 8,936 attempts", source=src, previous=prev,
              notes="answer-level statuses are mutually exclusive (spec §2b); recomputed by an independent parser")
    for r in bymt:
        tag = f"{r['model_short']}-{r['task']}"
        M.add(f"GEN-failrate-{tag}", "Failure rate (not ok_nonempty/ok_empty)", r["failure_rate"], "proportion", st,
              n=r["n_attempts"], denom="attempts for this model x task", model=r["model"], task=r["task"], source=src,
              notes=f"truncated {r['truncated']}, invalid_json {r['invalid_json']}, schema_invalid {r['schema_invalid']}, empty {r['empty_answer']}")
        M.add(f"GEN-truncrate-{tag}", "Truncation rate", r["truncation_rate"], "proportion", st, n=r["n_attempts"],
              denom="attempts for this model x task", model=r["model"], task=r["task"], source=src)
    M.add("GEN-status-agreement", "Records whose independently re-parsed status equals the stored parser-v2.1 status",
          len(inv) - len(disagree), "records", st, n=len(inv), source=src)
    cells = tr["cells"].values()
    M.add("GEN-trunc-rescue", "Truncation-rescue pilot: records still capped at max_new_tokens=%s" % tr.get("max_new_tokens"),
          sum(c["still_hit_cap"] for c in cells), "records", "AGGREGATE-VERIFIED",
          n=sum(c["n_run"] for c in cells), denom="truncated primary records selected for the rescue pilot",
          source="results/truncation_rescue_v1/summary.json",
          notes="separate pilot; not part of the primary analysis; summed from the preserved per-cell summary; "
                f"eligible after rescue: {sum(c['eligible_after_rescue'] for c in cells)}")
    rescue_rows = [{"model_task": k, **{kk: vv for kk, vv in v.items()}} for k, v in tr["cells"].items()]
    write_csv(G / "generation_truncation_rescue_pilot.csv", rescue_rows)
    M.save()
    print(json.dumps({"n": len(inv), "summary": summ, "disagree": len(disagree), "hash_bad": hash_bad, "extra": len(extra),
                      "course": {f"{k[0]}:{k[1]}": v for k, v in course_checks.items()}}, indent=1))


if __name__ == "__main__":
    main()
