"""Section VI (a): inventory and semantic differences of the 276 R-low alternative generations (Revision versions).

R-low is the pre-registered low image budget, recorded in the records and raw files as condition "B2_low"; R-base is the
primary production configuration. Each Revision regenerates one slide x model with R-low; model, prompt, decoding, seed and
parser are unchanged.

Read-only inputs, relative to SLIDECHAIN_ROOT (restricted research data, not distributed):
  results/provenance_v2/histories/manifest.tsv           9,102-version history plan (digests, kinds, store paths)
  results/e2e/store/**, results/provenance_v2/store/**     canonical records (v1 Initial, v2 Correction, v3/v2 Revision)
  results/production/freeze_v1/analysis_input_manifest.tsv + results/runs/{prod_v2,qual_L18_v1_1}/**   R-base generations
  results/runs/sens_v1/B2_low/core/**                      R-low generations, sessions, condition files
  results/runs/sens_v1/replay/core/**                      replay control: R-base configuration re-run on the same 69 slides
and $SLIDECHAIN_WORK/gas_ledger/onchain_versions.csv (keys read back from contract storage by
analysis/independent_recalculation/s06a_gas_ledger_trial.mjs).

Writes privacy-safe aggregates (counts, distances, digests) to $SLIDECHAIN_SECTION6_OUT (default results/section6/) and a
private pickle of the item sets (model text) to $SLIDECHAIN_WORK/section6/.
Run: python scripts/section6/s6_alternative_generations.py
"""
from __future__ import annotations

import collections
import csv
import glob
import hashlib
import json
import os
import pickle
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "analysis" / "independent_recalculation"))
from common import ROOT, WORK, jaccard_distance, norm, norm_pred, read_csv, write_csv  # noqa: E402
from s06_provenance import canon, slide_key, version_key, KIND  # noqa: E402
from s03_matching import m1_key  # noqa: E402

OUT = Path(os.environ.get("SLIDECHAIN_SECTION6_OUT", REPO / "results" / "section6"))
W6 = WORK / "section6"   # private: holds model text
ZERO = "0x" + "00" * 32
SHORT = {"OpenGVLab/InternVL3-14B": "InternVL3-14B", "Qwen/Qwen2-VL-7B-Instruct": "Qwen2-VL-7B",
         "Qwen/Qwen3-VL-4B-Instruct": "Qwen3-VL-4B", "llava-hf/llava-onevision-qwen2-7b-ov-hf": "LLaVA-OV-7B"}
NEG = {"not", "no", "never", "cannot", "can't", "don't", "doesn't", "isn't", "aren't", "won't", "without", "none", "neither", "nor", "non"}


def sha(b):
    return "0x" + hashlib.sha256(b).hexdigest()


def canonical_predicate(p):
    import re
    out = []
    for t in [t for t in re.split(r"[_ ]+", p.lower()) if t]:
        t = {"is": "be", "are": "be", "was": "be", "were": "be", "has": "have", "had": "have"}.get(t, t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return " ".join(out)


def polarity(p, o):
    import re
    return "neg" if any(t in NEG for t in re.split(r"[^a-z']+", (p.replace("_", " ") + " " + o).lower()) if t) else "pos"


def item_sets(rec):
    out = {}
    c = rec["tasks"]["concepts"]
    t = rec["tasks"]["triples"]
    out["concept_status"] = c.get("parse_status")
    out["triple_status"] = t.get("parse_status")
    out["concepts"] = frozenset(norm(i["term"]) for i in c.get("items", []) if norm(i.get("term")))
    out["triples"] = frozenset((norm(i["s"]), norm_pred(i["p"]), norm(i["o"])) for i in t.get("items", []))
    return out


def gen_path(base, model, L, S, task):
    return ROOT / base / "generations" / model.replace("/", "__") / f"L{L}_S{S}_{task}.json"


def main():
    man = read_csv(ROOT / "results/provenance_v2/histories/manifest.tsv", "\t")
    frozen = {}
    for r in read_csv(ROOT / "results/production/freeze_v1/analysis_input_manifest.tsv", "\t"):
        if "/generations/" in r["relpath"]:
            f = Path(r["relpath"])
            frozen[(f.parent.name, f.name)] = r["relpath"]
    course = json.loads((ROOT / man[0]["store_path"]).read_text())["course"]
    subj = collections.defaultdict(list)
    for r in man:
        subj[(int(r["lecture"]), int(r["slide"]), r["model"])].append(r)
    # version keys (same derivation as the contract; checked against storage below)
    keys = {}
    for s, vs in subj.items():
        sk = slide_key(course, s[0], s[1], s[2])
        parent = ZERO
        for r in vs:
            k = version_key(sk, r["record_hash"], parent, r["inputsDigest"], r["modelDigest"], r["promptDigest"], r["codeDigest"], KIND[r["kind"]])
            keys[(s, int(r["version"]))] = (sk, k, parent)
            parent = k
    onchain = {(r["slideKey"], int(r["version_index"])): r for r in read_csv(WORK / "gas_ledger" / "onchain_versions.csv")}
    sens_dir = ROOT / "results/runs/sens_v1/B2_low/core"
    cond = {json.loads(p.read_text())["model"]: json.loads(p.read_text()) for p in sens_dir.glob("sens_condition_*.json")}
    b2_sess = {json.loads(p.read_text())["model"]: json.loads(p.read_text()) for p in (sens_dir / "sessions").glob("*.json")}

    inv, diffs, ctx, private = [], [], [], {}
    for s, vs in sorted(subj.items()):
        revs = [r for r in vs if r["kind"] == "Revision"]
        if not revs:
            continue
        r = revs[0]
        L, S, M = s
        v1 = vs[0]
        par = vs[int(r["parent_version"]) - 1]
        recs = {}
        hash_ok = True
        for row in vs:
            raw = (ROOT / row["store_path"]).read_bytes()
            recs[int(row["version"])] = json.loads(raw)
            hash_ok &= sha(canon(json.loads(raw)).encode()) == row["record_hash"] and sha(raw) == row["record_hash"]
        rv, r1 = recs[int(r["version"])], recs[1]
        if par["kind"] == "Correction":
            assert recs[int(par["version"])]["tasks"] == r1["tasks"], s
        sk, k_rev, k_parent = keys[(s, int(r["version"]))]
        oc_rev = onchain.get((sk, int(r["version"])))
        oc_ok = oc_rev is not None and oc_rev["versionKey_onchain"] == k_rev and oc_rev["parentKey_onchain"] == k_parent \
            and oc_rev["recordHash_onchain"] == r["record_hash"] and oc_rev["registrar_is_trusted"] == "true" and oc_rev["is_head"] == "true"
        # raw generations: primary, B2_low, replay control
        gens = {}
        for task in ("concepts", "triples"):
            fp = frozen[(M.replace("/", "__"), f"L{L}_S{S}_{task}.json")]
            g0 = json.loads((ROOT / fp).read_text())
            gb = json.loads(gen_path("results/runs/sens_v1/B2_low/core", M, L, S, task).read_text())
            rp = gen_path("results/runs/sens_v1/replay/core", M, L, S, task)
            gr = json.loads(rp.read_text()) if rp.is_file() else None
            assert g0["answer_sha256"] == r1["tasks"][task]["answer_sha256"], (s, task)
            assert gb["answer_sha256"] == rv["tasks"][task]["answer_sha256"], (s, task)
            gens[task] = (g0, gb, gr)
        a, b = item_sets(r1), item_sets(rv)
        private[s] = {"v1": a, "rev": b}
        dg = {d: r[d] != v1[d] for d in ("inputsDigest", "modelDigest", "promptDigest", "codeDigest")}
        dgp = {d: r[d] != par[d] for d in ("inputsDigest", "modelDigest", "promptDigest", "codeDigest")}
        prim_sess_git = r1["commitments"]["codeDigest"]
        sess_diff = sorted(k for k in set(b2_sess[M]) | set(json.loads(open(glob.glob(str(ROOT / f"results/runs/{'qual_L18_v1_1' if L == 18 else f'prod_v2/L{L}'}/sessions/{M.replace('/', '__')}_*.json"))[0]).read()))
                           if k not in ("session_id", "started_utc", "model_load_seconds", "argv", "env")
                           and b2_sess[M].get(k) != json.loads(open(glob.glob(str(ROOT / f"results/runs/{'qual_L18_v1_1' if L == 18 else f'prod_v2/L{L}'}/sessions/{M.replace('/', '__')}_*.json"))[0]).read()).get(k))
        tok0 = statistics.fmean(gens[t][0]["input_token_count"] for t in ("concepts", "triples"))
        tokb = statistics.fmean(gens[t][1]["input_token_count"] for t in ("concepts", "triples"))
        img = {}
        for j, cfg in ((0, "initial"), (1, "revision")):
            vals = {gens[t][j]["preprocessing"]["image_tokens"] for t in ("concepts", "triples")}
            assert len(vals) == 1, (s, cfg, vals)
            img[cfg] = vals.pop()
        replay_same = all(gens[t][2] is not None and gens[t][2]["answer_sha256"] == gens[t][0]["answer_sha256"] for t in ("concepts", "triples"))
        inv.append({"lecture": L, "slide": S, "model": M, "model_short": SHORT[M], "slideKey": sk,
                    "history": "-".join(x["kind"] for x in vs), "revision_version_index": int(r["version"]), "parent_version_index": int(r["parent_version"]),
                    "parent_kind": par["kind"], "revision_versionKey": k_rev, "parent_versionKey": k_parent, "revision_is_current_head": int(r["version"]) == len(vs),
                    "initial_record_hash": v1["record_hash"], "revision_record_hash": r["record_hash"], "records_rehash_ok": hash_ok,
                    "onchain_readback_ok": oc_ok,
                    "initial_generation_ids": ";".join(gens[t][0]["attempt_id"] for t in ("concepts", "triples")),
                    "revision_generation_ids": ";".join(gens[t][1]["attempt_id"] for t in ("concepts", "triples")),
                    "initial_answer_sha256": ";".join(gens[t][0]["answer_sha256"][:16] for t in ("concepts", "triples")),
                    "revision_answer_sha256": ";".join(gens[t][1]["answer_sha256"][:16] for t in ("concepts", "triples")),
                    "inputsDigest_initial": v1["inputsDigest"], "inputsDigest_revision": r["inputsDigest"],
                    "modelDigest_initial": v1["modelDigest"], "modelDigest_revision": r["modelDigest"],
                    "promptDigest_initial": v1["promptDigest"], "promptDigest_revision": r["promptDigest"],
                    "codeDigest_initial": v1["codeDigest"], "codeDigest_parent": par["codeDigest"], "codeDigest_revision": r["codeDigest"],
                    "derivation_condition": rv["derivation"]["condition"], "derivation_overrides": json.dumps(rv["derivation"]["overrides"], sort_keys=True),
                    "condition_file_sha256": rv["derivation"]["condition_file_sha256"], "wrapper_sha256": rv["derivation"]["wrapper_sha256"],
                    "decoding_same_as_primary": gens["concepts"][0]["max_new_tokens"] == gens["concepts"][1]["max_new_tokens"] and "decoding" not in sess_diff,
                    "prompt_spec_same": gens["concepts"][0]["prompt_spec_sha256"] == gens["concepts"][1]["prompt_spec_sha256"],
                    "mean_input_tokens_initial": tok0, "mean_input_tokens_revision": tokb,
                    "image_tokens_initial": img["initial"], "image_tokens_revision": img["revision"],
                    "replay_control_reproduces_initial_answers": replay_same,
                    "registration": "registered in the 9,102-version history (2026-11-01, local private chain); keys re-verified by fresh replay 2026-11-28"})
        # semantic differences
        row = {"lecture": L, "slide": S, "model_short": SHORT[M]}
        for task, key in (("concepts", "concepts"), ("triples", "triples")):
            A, Bs = a[key], b[key]
            st0, st1 = a["concept_status" if task == "concepts" else "triple_status"], b["concept_status" if task == "concepts" else "triple_status"]
            elig0, elig1 = st0 in ("ok_nonempty", "ok_empty"), st1 in ("ok_nonempty", "ok_empty")
            A1, B1 = frozenset(m1_key(task, x) for x in A), frozenset(m1_key(task, x) for x in Bs)
            row.update({f"{task}_status_initial": st0, f"{task}_status_revision": st1, f"{task}_status_changed": st0 != st1,
                        f"{task}_both_eligible": elig0 and elig1,
                        f"{task}_n_initial": len(A), f"{task}_n_revision": len(Bs), f"{task}_delta_n": len(Bs) - len(A),
                        f"{task}_added": len(Bs - A), f"{task}_removed": len(A - Bs), f"{task}_unchanged": len(A & Bs),
                        f"{task}_jaccard_similarity": (1 - jaccard_distance(A, Bs)), f"{task}_jaccard_distance": jaccard_distance(A, Bs),
                        f"{task}_token_normalized_distance": jaccard_distance(A1, B1),
                        f"{task}_set_changed": A != Bs,
                        f"{task}_emptiness_change": f"{'empty' if not A else 'nonempty'}->{'empty' if not Bs else 'nonempty'}"})
            if task == "triples":
                # per (subject, object) present in both versions, compare the SETS of canonical predicates (and of polarities)
                # of the triples with that (s, o); set-based so that the count does not depend on set iteration order
                so0, so1 = collections.defaultdict(set), collections.defaultdict(set)
                for x in A:
                    so0[(x[0], x[2])].add(x)
                for x in Bs:
                    so1[(x[0], x[2])].add(x)
                common = set(so0) & set(so1)
                row["triples_same_so_pairs"] = len(common)
                row["triples_predicate_changed_on_same_so"] = sum({canonical_predicate(t[1]) for t in so0[k]} != {canonical_predicate(t[1]) for t in so1[k]}
                                                                  for k in common)
                row["triples_polarity_changed_on_same_so"] = sum({polarity(t[1], t[2]) for t in so0[k]} != {polarity(t[1], t[2]) for t in so1[k]}
                                                                 for k in common)
                rev0 = {(x[2], x[0], canonical_predicate(x[1])) for x in A}
                row["triples_direction_reversed"] = sum(1 for x in Bs if (x[0], x[2], canonical_predicate(x[1])) in rev0 and x[0] != x[2])
        row["semantic_output_changed_any_task"] = row["concepts_set_changed"] or row["triples_set_changed"] or row["concepts_status_changed"] or row["triples_status_changed"]
        row["answer_bytes_changed_any_task"] = any(gens[t][0]["answer_sha256"] != gens[t][1]["answer_sha256"] for t in ("concepts", "triples"))
        diffs.append(row)
        ctx.append({"lecture": L, "slide": S, "model_short": SHORT[M],
                    "inputsDigest_changed_vs_initial": dg["inputsDigest"], "modelDigest_changed_vs_initial": dg["modelDigest"],
                    "promptDigest_changed_vs_initial": dg["promptDigest"], "codeDigest_changed_vs_initial": dg["codeDigest"],
                    "codeDigest_changed_vs_parent": dgp["codeDigest"], "session_fields_changed_vs_primary": ";".join(sess_diff),
                    "record_derivation_declares": f"{rv['derivation']['type']}; condition {rv['derivation']['condition']}; overrides {json.dumps(rv['derivation']['overrides'], sort_keys=True)}",
                    "generation_level_preprocessing_changed": tok0 != tokb, "mean_input_tokens_initial": tok0, "mean_input_tokens_revision": tokb,
                    "classification": "deliberate pre-registered configuration change (image budget B2_low)",
                    "where_the_cause_is_recorded": "off-chain record derivation block (bound by recordHash) and raw generation/condition files; NOT in inputs/model/prompt digests",
                    "onchain_signal_of_change": "recordHash + codeDigest (codeDigest differs because the session ran from a different code commit, not because it encodes the image budget)",
                    "semantic_output_changed": row["semantic_output_changed_any_task"],
                    "replay_control_reproduces_initial_answers": replay_same})
    OUT.mkdir(parents=True, exist_ok=True)
    write_csv(OUT / "alternative_generation_inventory.csv", inv)
    # per-model image-token and input-token counts, R-base vs R-low (one row per model and one for all subjects)
    tok_rows = []
    for m in [None] + list(SHORT.values()):
        rs = [d for d in inv if m is None or d["model_short"] == m]
        b0, b1 = [d["image_tokens_initial"] for d in rs], [d["image_tokens_revision"] for d in rs]
        tok_rows.append({"model": m or "ALL", "n_subjects": len(rs),
                         "R_base_image_tokens_mean": statistics.fmean(b0), "R_base_image_tokens_median": statistics.median(b0),
                         "R_base_image_tokens_min": min(b0), "R_base_image_tokens_max": max(b0),
                         "R_low_image_tokens_mean": statistics.fmean(b1), "R_low_image_tokens_median": statistics.median(b1),
                         "R_low_image_tokens_min": min(b1), "R_low_image_tokens_max": max(b1),
                         "image_tokens_ratio_low_to_base_mean": statistics.fmean(y / x for x, y in zip(b0, b1)),
                         "R_base_input_tokens_mean": statistics.fmean(d["mean_input_tokens_initial"] for d in rs),
                         "R_low_input_tokens_mean": statistics.fmean(d["mean_input_tokens_revision"] for d in rs),
                         "input_minus_image_tokens_equal": all(d["mean_input_tokens_initial"] - d["image_tokens_initial"]
                                                               == d["mean_input_tokens_revision"] - d["image_tokens_revision"] for d in rs),
                         "source": "preprocessing.image_tokens and input_token_count of the raw generation records (concepts and triples tasks)"})
    write_csv(OUT / "image_tokens_by_model.csv", tok_rows)
    write_csv(OUT / "alternative_generation_semantic_differences.csv", diffs)
    write_csv(OUT / "context_change_classification.csv", ctx)
    W6.mkdir(parents=True, exist_ok=True)
    pickle.dump(private, open(W6 / "alt_item_sets.pkl", "wb"))
    # subjects that have a Revision: the subset registered by chain/section6/version_trace.js (TRACE_SUBJECTS)
    (W6 / "alt_subjects.txt").write_text("".join(f"{d['lecture']}|{d['slide']}|{d['model']}\n" for d in inv))
    # summaries
    summ = []
    for key, sel in [("ALL", lambda d: True)] + [(f"model={m}", (lambda m: lambda d: d["model_short"] == m)(m)) for m in SHORT.values()] + \
                     [(f"lecture={l}", (lambda l: lambda d: d["lecture"] == l)(l)) for l in sorted({d["lecture"] for d in diffs})]:
        rows = [d for d in diffs if sel(d)]
        if not rows:
            continue
        out = {"group": key, "n_versions": len(rows), "n_slides": len({(d["lecture"], d["slide"]) for d in rows}),
               "n_answer_bytes_changed": sum(d["answer_bytes_changed_any_task"] for d in rows),
               "n_semantic_output_changed": sum(d["semantic_output_changed_any_task"] for d in rows)}
        for t in ("concepts", "triples"):
            be = [d for d in rows if d[f"{t}_both_eligible"]]
            out[f"{t}_n_both_eligible"] = len(be)
            out[f"{t}_n_set_changed"] = sum(d[f"{t}_set_changed"] for d in rows)
            out[f"{t}_n_status_changed"] = sum(d[f"{t}_status_changed"] for d in rows)
            out[f"{t}_mean_jaccard_distance_both_eligible"] = statistics.fmean(d[f"{t}_jaccard_distance"] for d in be) if be else None
            out[f"{t}_median_jaccard_distance_both_eligible"] = statistics.median(d[f"{t}_jaccard_distance"] for d in be) if be else None
            out[f"{t}_mean_token_normalized_distance_both_eligible"] = statistics.fmean(d[f"{t}_token_normalized_distance"] for d in be) if be else None
            out[f"{t}_total_added"] = sum(d[f"{t}_added"] for d in be)
            out[f"{t}_total_removed"] = sum(d[f"{t}_removed"] for d in be)
            out[f"{t}_total_unchanged"] = sum(d[f"{t}_unchanged"] for d in be)
            out[f"{t}_mean_delta_n_both_eligible"] = statistics.fmean(d[f"{t}_delta_n"] for d in be) if be else None
        out["triples_predicate_changed_on_same_so"] = sum(d["triples_predicate_changed_on_same_so"] for d in rows)
        out["triples_polarity_changed_on_same_so"] = sum(d["triples_polarity_changed_on_same_so"] for d in rows)
        out["triples_direction_reversed"] = sum(d["triples_direction_reversed"] for d in rows)
        summ.append(out)
    write_csv(OUT / "alternative_generation_model_lecture_summary.csv", summ)
    cov = {"versions": len(inv), "subjects": len({(d["lecture"], d["slide"], d["model"]) for d in inv}),
           "slides": len({(d["lecture"], d["slide"]) for d in inv}), "lectures": len({d["lecture"] for d in inv}),
           "models": sorted({d["model_short"] for d in inv}), "by_model": dict(collections.Counter(d["model_short"] for d in inv)),
           "history_patterns": dict(collections.Counter(d["history"] for d in inv)),
           "records_rehash_ok": sum(d["records_rehash_ok"] for d in inv), "onchain_readback_ok": sum(d["onchain_readback_ok"] for d in inv),
           "revision_is_head": sum(d["revision_is_current_head"] for d in inv),
           "digest_changes_vs_initial": {k: sum(c[f"{k}_changed_vs_initial"] for c in ctx) for k in ("inputsDigest", "modelDigest", "promptDigest", "codeDigest")},
           "prompt_spec_same": sum(d["prompt_spec_same"] for d in inv), "decoding_same": sum(d["decoding_same_as_primary"] for d in inv),
           "session_fields_changed": dict(collections.Counter(c["session_fields_changed_vs_primary"] for c in ctx)),
           "image_tokens_by_model": {r["model"]: [r["R_base_image_tokens_mean"], r["R_low_image_tokens_mean"]] for r in tok_rows},
           "replay_control_reproduces": sum(d["replay_control_reproduces_initial_answers"] for d in inv),
           "answer_bytes_changed": sum(d["answer_bytes_changed_any_task"] for d in diffs),
           "semantic_changed": sum(d["semantic_output_changed_any_task"] for d in diffs),
           "summary_all": summ[0]}
    (OUT / "alternative_generation_coverage.json").write_text(json.dumps(cov, indent=1, default=str))
    print(json.dumps(cov, indent=1, default=str))


if __name__ == "__main__":
    main()
