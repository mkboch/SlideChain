"""Section VI: re-read the aggregate outputs in results/section6/ and check the invariants the paper relies on.

Needs only the files in results/section6/ (no restricted data). Writes results/section6/validation_results.json.
Run: python scripts/section6/s6_validate.py
"""
from __future__ import annotations

import collections
import csv
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
P = Path(os.environ.get("SLIDECHAIN_SECTION6_OUT", REPO / "results" / "section6"))
R = lambda f: list(csv.DictReader(open(P / f, newline="")))  # noqa: E731
B = lambda x: str(x).strip().lower() == "true"  # noqa: E731
J = lambda f: json.loads((P / f).read_text())  # noqa: E731
checks = []


def check(name, ok, detail=""):
    checks.append({"check": name, "pass": bool(ok), "detail": str(detail)})


# ---------------------------------------------------------------- R-low alternative generations (276 Revisions)
inv = R("alternative_generation_inventory.csv")
check("276 R-low Revisions = 69 slides x 4 models, 23 lectures",
      len(inv) == 276 and len({(r["lecture"], r["slide"]) for r in inv}) == 69 and len({r["lecture"] for r in inv}) == 23
      and set(collections.Counter(r["model_short"] for r in inv).values()) == {69})
check("history patterns: 270 Initial-Correction-Revision, 6 Initial-Revision",
      collections.Counter(r["history"] for r in inv) == {"Initial-Correction-Revision": 270, "Initial-Revision": 6})
check("all 276 records re-hash, match the on-chain read-back, and the Revision is the head",
      all(B(r["records_rehash_ok"]) and B(r["onchain_readback_ok"]) and B(r["revision_is_current_head"]) for r in inv))
check("inputs/model/prompt digests identical to Initial in all 276; codeDigest differs in all 276",
      all(r["inputsDigest_initial"] == r["inputsDigest_revision"] and r["modelDigest_initial"] == r["modelDigest_revision"]
          and r["promptDigest_initial"] == r["promptDigest_revision"] and r["codeDigest_initial"] != r["codeDigest_revision"] for r in inv))
ctx = R("context_change_classification.csv")
check("the only session difference vs R-base is the code commit (git)", {c["session_fields_changed_vs_primary"] for c in ctx} == {"git"})
check("replay control (R-base re-run) reproduces the Initial answers byte-identically for all 276",
      all(B(r["replay_control_reproduces_initial_answers"]) for r in inv))
check("image tokens: R-low < R-base for every subject; the non-image part of the input is unchanged",
      all(int(r["image_tokens_revision"]) < int(r["image_tokens_initial"]) for r in inv)
      and all(abs((float(r["mean_input_tokens_initial"]) - int(r["image_tokens_initial"]))
                  - (float(r["mean_input_tokens_revision"]) - int(r["image_tokens_revision"]))) < 1e-9 for r in inv))
tok = {r["model"]: r for r in R("image_tokens_by_model.csv")}
check("image_tokens_by_model.csv recomputes from the inventory",
      all(abs(float(tok[m]["R_base_image_tokens_mean"]) - sum(int(r["image_tokens_initial"]) for r in rs) / len(rs)) < 1e-6
          and abs(float(tok[m]["R_low_image_tokens_mean"]) - sum(int(r["image_tokens_revision"]) for r in rs) / len(rs)) < 1e-6
          for m, rs in [("ALL", inv)] + [(m, [r for r in inv if r["model_short"] == m]) for m in {r["model_short"] for r in inv}]))
sd = R("alternative_generation_semantic_differences.csv")
for t in ("concepts", "triples"):
    check(f"{t}: added+unchanged = n_revision and removed+unchanged = n_initial (276 rows)",
          len(sd) == 276 and all(int(r[f"{t}_added"]) + int(r[f"{t}_unchanged"]) == int(r[f"{t}_n_revision"])
                                 and int(r[f"{t}_removed"]) + int(r[f"{t}_unchanged"]) == int(r[f"{t}_n_initial"]) for r in sd))

    def jd(r):
        u = int(r[f"{t}_added"]) + int(r[f"{t}_removed"]) + int(r[f"{t}_unchanged"])
        return 1 - int(r[f"{t}_unchanged"]) / u if u else 0.0
    check(f"{t}: exact Jaccard distance recomputes from added/removed/unchanged", all(abs(float(r[f"{t}_jaccard_distance"]) - jd(r)) < 1e-9 for r in sd))
    check(f"{t}: guarded distance <= exact distance (MPNet and BGE)",
          all(float(r[f"{t}_guarded_{m}_distance"]) <= float(r[f"{t}_jaccard_distance"]) + 1e-9 for r in sd for m in ("mpnet", "bge")))
summ = {r["group"]: r for r in R("alternative_generation_model_lecture_summary.csv")}["ALL"]
check("260/276 change semantic output; 271/276 change answer bytes",
      sum(B(r["semantic_output_changed_any_task"]) for r in sd) == 260 == int(summ["n_semantic_output_changed"])
      and sum(B(r["answer_bytes_changed_any_task"]) for r in sd) == 271)
check("summary totals equal the per-subject sums",
      all(int(summ[f"{t}_total_{k}"]) == sum(int(r[f"{t}_{k}"]) for r in sd if B(r[f"{t}_both_eligible"]))
          for t in ("concepts", "triples") for k in ("added", "removed", "unchanged"))
      and int(summ["triples_predicate_changed_on_same_so"]) == sum(int(r["triples_predicate_changed_on_same_so"]) for r in sd)
      and int(summ["triples_direction_reversed"]) == sum(int(r["triples_direction_reversed"]) for r in sd))

# ---------------------------------------------------------------- version traces (822-version replay, 546 traces)
alt = J("alternative_generation_summary.json")
check("R-low history replay: 276 subjects, 822 versions; honest verifier ok+complete with 0 findings",
      alt["subjects"] == 276 and alt["versions"] == 822 == alt["totalVersions"] and alt["verifier_honest"]["ok"]
      and alt["verifier_honest"]["complete"] and alt["verifier_honest"]["findings"] == 0)
tr = R("version_trace_experiment.csv")
check("546 history traces, all successful, JS and Python agree on semantic change",
      len(tr) == 546 and all(B(r["trace_success"]) for r in tr) and all(B(r["js_python_semantic_change_agree"]) for r in tr))
check("270 Initial->Correction traces show no semantic change; 260 of 276 Initial->Revision traces show change",
      sum(r["pair_type"] == "Initial->Correction" and not B(r["T1_semantic_change_recovered"]) for r in tr) == 270
      and sum(r["pair_type"] == "Initial->Revision" for r in tr) == 276
      and sum(r["pair_type"] == "Initial->Revision" and B(r["T1_semantic_change_recovered"]) for r in tr) == 260)
check("R-low Revisions: the only changed on-chain commitment field is codeDigest",
      {r["T2_onchain_fields_changed"] for r in tr} == {"codeDigest"})

# ---------------------------------------------------------------- modality registrations (2 variants x 1,449 traces)
mt = R("modality_version_trace_experiment.csv")
check("2,898 modality traces (2 variants x 483 subjects x 3 later conditions), all successful, JS and Python agree",
      len(mt) == 2898 and all(B(r["trace_success"]) for r in mt) and all(B(r["js_python_semantic_change_agree"]) for r in mt))
cur = [r for r in mt if r["variant"] == "current"]
vis = collections.Counter((r["later_condition"], B(r["condition_change_visible_onchain"])) for r in cur)
check("current commitments: inputsDigest never changes; visible 966 (image-only + transcript-only, via promptDigest) + 322 (blank image, "
      "via codeDigest only) ; invisible 161 (blank image, all LLaVA)",
      not any(B(r["inputsDigest_changed"]) for r in cur)
      and vis[("M_image_only", True)] + vis[("M_transcript_only", True)] == 966
      and all(B(r["promptDigest_changed"]) for r in cur if r["later_condition"] != "M_blank_image")
      and vis[("M_blank_image", True)] == 322 and vis[("M_blank_image", False)] == 161
      and all(r["onchain_fields_changed"] == "codeDigest" for r in cur if r["later_condition"] == "M_blank_image" and B(r["condition_change_visible_onchain"]))
      and {r["model_short"] for r in cur if not B(r["condition_change_visible_onchain"])} == {"LLaVA-OV-7B"})
check("condition-aware effective-input commitment (extended): inputsDigest changes in all 1,449",
      sum(r["variant"] == "extended" for r in mt) == 1449 and all(B(r["inputsDigest_changed"]) for r in mt if r["variant"] == "extended"))
ms = R("modality_version_trace_summary.csv")
check("modality_version_trace_summary.csv recomputes from the per-trace file",
      all(int(s["condition_change_visible_onchain"]) == sum(B(r["condition_change_visible_onchain"]) for r in mt if r["variant"] == s["variant"]
                                                            and f"M_combined -> {r['later_condition']}" == s["comparison"]
                                                            and (s["model"] == "ALL" or r["model_short"] == s["model"])) for s in ms))
for f in ("alternative_generation_summary.json", "modality_current_summary.json", "modality_extended_summary.json"):
    s = J(f)
    check(f"{f}: honest verifier ok+complete; withheld record -> content_missing; substituted record -> record_hash_mismatch",
          s["verifier_honest"]["ok"] and s["verifier_honest"]["complete"] and s["verifier_honest"]["findings"] == 0
          and "content_missing" in s["verifier_record_withheld"]["finding_types"]
          and "record_hash_mismatch" in s["verifier_record_substituted"]["finding_types"] and s["traces"] == s["trace_success"])
m = J("trace_merge_summary.json")
check("trace_merge_summary.json: 546/546 and 2,898 traces, JS/Python agreement on all",
      m["alt_traces"] == m["alt_trace_success"] == m["alt_js_python_agree"] == 546 and m["modality_traces"] == m["modality_js_python_agree"] == 2898)

# ---------------------------------------------------------------- multi-writer
mw = J("multiwriter_results.json")
check("multi-writer concurrent append: 11/11 checks", mw["passed"] == mw["total"] == 11)

(P / "validation_results.json").write_text(json.dumps({"n": len(checks), "passed": sum(c["pass"] for c in checks), "checks": checks}, indent=1) + "\n")
print(f"{sum(c['pass'] for c in checks)}/{len(checks)} passed")
for c in checks:
    if not c["pass"]:
        print("FAIL", c["check"], c["detail"])
sys.exit(0 if all(c["pass"] for c in checks) else 1)
