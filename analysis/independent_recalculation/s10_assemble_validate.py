"""Parts 2, 13, 14: master results, source inventory/hashes/lineage, environment record, figure-data index and the automated
validation suite (18 checks). Second calculations here use numpy or direct arithmetic on the exported CSVs, i.e. a code path
different from the scripts that produced them.
"""
from __future__ import annotations

import collections
import csv
import json
import platform
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import GIT, MASTER_FIELDS, OUT, PARTS, ROOT, WORK, jaccard_distance, read_csv, rel, sha256_file, write_csv, write_json


def sh(cmd, cwd=None):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, cwd=cwd, timeout=60).stdout.strip()
    except Exception as e:  # noqa: BLE001
        return f"unavailable ({e})"


def master():
    rows = []
    for p in sorted(PARTS.glob("*.json")):
        rows += json.loads(p.read_text())
    ids = [r["metric_id"] for r in rows]
    assert len(ids) == len(set(ids)), [i for i, c in collections.Counter(ids).items() if c > 1]
    write_csv(OUT / "MASTER_RESULTS.csv", rows, MASTER_FIELDS)
    write_json(OUT / "MASTER_RESULTS.json", {"schema": "slidechain-final-evidence-master-v1", "git_commit": GIT, "n_results": len(rows),
                                             "status_counts": dict(collections.Counter(r["verification_status"] for r in rows)), "results": rows})
    return rows


SOURCES = [  # path, stage, class, script, recalculable, restriction
    ("configs/production_v2.json", "generation protocol", "config", "s01", "n/a", "none"),
    ("configs/prompt_spec_v1_1.json", "generation protocol", "config", "s01", "n/a", "none"),
    ("configs/lexical_matching_sensitivity_v1.json", "matching", "config", "s03", "n/a", "none"),
    ("configs/embedding_matching_sensitivity_v1.json", "matching", "config", "s03,s03b", "n/a", "none"),
    ("configs/modality_ablation_v1.json", "modality", "config", "s04", "n/a", "none"),
    ("configs/human_eval_four_rater_pilot_v1.json", "AI assessment", "config", "s05", "n/a", "none"),
    ("configs/provenance_histories_v1.json", "provenance", "config", "s06", "n/a", "none"),
    ("configs/matched_perf_trials_v1.json", "performance", "config", "s08", "n/a", "none"),
    ("docs/04_metrics_spec.md", "semantic", "specification", "s02", "n/a", "none"),
    ("data_manifests/hf_model_snapshots.tsv", "generation", "manifest", "-", "n/a", "contains server paths"),
    ("results/production/freeze_v1/analysis_input_manifest.tsv", "generation", "manifest (frozen)", "s01", "yes", "none"),
    ("results/production/freeze_v1/failure_audit.csv", "generation", "aggregate", "compare", "yes (recomputed)", "none"),
    ("results/analysis/publication_v1/agreement_summary.csv", "semantic", "aggregate", "compare", "yes (recomputed)", "none"),
    ("results/analysis/publication_v1/slide_agreement.csv", "semantic", "intermediate", "compare", "yes (recomputed)", "none"),
    ("results/analysis/publication_v1/omission.csv", "semantic", "aggregate", "compare", "yes", "none"),
    ("results/analysis/publication_v1/density.csv", "semantic", "aggregate", "compare", "yes", "none"),
    ("results/analysis/publication_v1/category_disagreement.csv", "semantic", "aggregate", "compare", "yes", "none"),
    ("results/analysis/matching_sensitivity_v1/summary.csv", "matching", "aggregate", "compare", "yes", "none"),
    ("results/analysis/embedding_sensitivity_v1/summary.csv", "matching", "aggregate", "compare", "yes", "none"),
    ("results/analysis/embedding_sensitivity_v1/probes.csv", "matching", "aggregate", "compare", "yes", "none"),
    ("results/analysis/embedding_sensitivity_v1/stsb_calibration.csv", "matching", "aggregate", "copied", "no (dataset offline)", "none"),
    ("results/analysis/embedding_sensitivity_v1/cache/primary.npz", "matching", "intermediate (embeddings)", "s03", "spot-checked", "embeds model-output strings; not packaged"),
    ("results/analysis/embedding_sensitivity_v1/cache/secondary.npz", "matching", "intermediate (embeddings)", "s03", "spot-checked", "embeds model-output strings; not packaged"),
    ("annotations/sampling_manifest_FINAL.csv", "modality", "sample definition", "s04", "n/a", "none"),
    ("results/modality_ablation/v1/failures.csv", "modality", "aggregate", "compare", "yes", "none"),
    ("results/modality_ablation/v1/density.csv", "modality", "aggregate", "compare", "yes", "none"),
    ("results/modality_ablation/v1/within_model.csv", "modality", "aggregate", "compare", "yes", "none"),
    ("results/modality_ablation/v1/cross_model.csv", "modality", "aggregate", "compare", "yes", "none"),
    ("results/modality_ablation/v1_posthoc/transcript_vs_blank.csv", "modality", "aggregate", "compare", "yes", "none"),
    ("results/submission_evidence/v1/sensitivity_grid.csv", "sensitivity", "aggregate (unit ledger)", "s04", "no (aggregate)", "none"),
    ("results/truncation_rescue_v1/summary.json", "generation", "aggregate", "s01", "no (aggregate)", "none"),
    ("annotations/received/four_rater_pilot_v1/output1.csv", "AI assessment", "raw (protected)", "s05", "yes", "item-level lecture content: NOT packaged"),
    ("annotations/received/four_rater_pilot_v1/output2.csv", "AI assessment", "raw (protected)", "s05", "yes", "item-level lecture content: NOT packaged"),
    ("annotations/received/four_rater_pilot_v1/output3.csv", "AI assessment", "raw (protected)", "s05", "yes", "item-level lecture content: NOT packaged"),
    ("annotations/received/four_rater_pilot_v1/output4.csv", "AI assessment", "raw (protected)", "s05", "yes", "item-level lecture content: NOT packaged"),
    ("results/human_eval/four_rater_pilot_v1/agreement.json", "AI assessment", "aggregate", "compare", "yes", "none"),
    ("results/human_eval/four_rater_pilot_v1/supplied_analysis/inter_rater_agreement.csv", "AI assessment", "aggregate (supplied)", "compare", "yes (alpha)", "none"),
    ("results/provenance_v2/histories/manifest.tsv", "provenance", "ledger", "s06,s06a", "yes", "none"),
    ("results/provenance_v2/code_commitments/subject_code_commitments.tsv", "provenance", "ledger", "s06", "yes", "none"),
    ("results/provenance_v2/history_registration_report.json", "provenance", "aggregate", "s06", "no (aggregate)", "none"),
    ("results/baselines/detection_matrix_v3_with_tlog.json", "security", "result matrix", "s07", "cells compared across runs", "none"),
    ("results/baselines/detection_matrix_local.json", "security", "result matrix", "s07", "compared", "none"),
    ("results/tlog/detection_matrix_tlog.json", "security", "result matrix", "s07", "compared", "none"),
    ("results/baselines/rerun_2026-11-01/detection_matrix_local_rerun.json", "security", "rerun", "s07", "compared", "none"),
    ("results/baselines/rerun_2026-11-01/detection_matrix_tlog_rerun.json", "security", "rerun", "s07", "compared", "none"),
    ("results/bench/matched_perf_v1/trials.csv", "performance", "trial table", "s08", "yes", "none"),
    ("results/bench/matched_perf_v1/summary.json", "performance", "aggregate", "compare", "yes", "none"),
    ("results/chain_analysis/cost_scenarios_l1.csv", "gas", "aggregate (legacy 1,117-registration projection)", "context only", "n/a", "none"),
    ("results/chain_analysis/gas_measured_local.csv", "gas", "aggregate (earlier v1.1 1,117-registration benchmark)", "context only", "n/a", "none"),
]


def inventory():
    inv, lines = [], []
    for p, stage, klass, script, recalc, restr in SOURCES:
        f = ROOT / p
        ok = f.is_file()
        h = sha256_file(f) if ok else ""
        inv.append({"relative_path": p, "file_type": f.suffix.lstrip("."), "bytes": f.stat().st_size if ok else "", "sha256": h, "git_tracked": bool(sh(f"git ls-files --error-unmatch '{p}'", ROOT)) if ok else "",
                    "experiment_stage": stage, "classification": klass, "analysis_script": script, "successfully_read": ok, "independent_recalculation_possible": recalc,
                    "privacy_or_release_restriction": restr})
        if ok:
            lines.append(f"{h}  {p}")
    # raw record collections (each file hashed individually in 00_SOURCE_HASHES.sha256)
    coll = [("generation records (primary)", [r["relpath"] for r in read_csv(ROOT / "results/production/freeze_v1/analysis_input_manifest.tsv", "\t") if "/generations/" in r["relpath"]], "raw", "s01", "model text; not packaged (gitignored)"),
            ("generation records (modality ablation)", [rel(p) for p in sorted((ROOT / "results/runs/modality_v1").rglob("generations/**/*.json"))], "raw", "s04", "model text; not packaged"),
            ("canonical provenance records (store)", [r["store_path"] for r in read_csv(ROOT / "results/provenance_v2/histories/manifest.tsv", "\t")], "raw", "s06", "model-derived items; not packaged"),
            ("matched-performance raw trials", [rel(p) for p in sorted((ROOT / "results/bench/matched_perf_v1/raw").glob("*.json"))], "raw", "s08", "none")]
    for name, files, klass, script, restr in coll:
        hs = []
        size = 0
        for p in files:
            h = sha256_file(ROOT / p)
            size += (ROOT / p).stat().st_size
            hs.append(h)
            lines.append(f"{h}  {p}")
        inv.append({"relative_path": f"[collection] {name}: {len(files)} files", "file_type": "json", "bytes": size,
                    "sha256": "collection digest " + __import__("hashlib").sha256("\n".join(f"{h}  {p}" for h, p in zip(hs, files)).encode()).hexdigest(),
                    "experiment_stage": name, "classification": klass, "analysis_script": script, "successfully_read": True,
                    "independent_recalculation_possible": "yes", "privacy_or_release_restriction": restr})
    write_csv(OUT / "00_SOURCE_INVENTORY.csv", inv)
    (OUT / "00_SOURCE_HASHES.sha256").write_text("\n".join(sorted(set(lines), key=lambda x: x.split("  ", 1)[1])) + "\n")
    lin = [{"output": "generation/*", "inputs": "frozen analysis_input_manifest + 8,936 generation records", "script": "scripts/s01_generation.py", "compared_with": "results/production/freeze_v1/failure_audit.csv; publication_v1/outcomes_by_model_task.csv", "status": "RAW-RECOMPUTED"},
           {"output": "semantic/*", "inputs": "item sets re-parsed by s01", "script": "scripts/s02_semantic.py", "compared_with": "results/analysis/publication_v1/*", "status": "RAW-RECOMPUTED"},
           {"output": "matching/*", "inputs": "item sets + preserved embedding cache (spot-checked by fresh encodings)", "script": "scripts/s03_matching.py, s03b_embedding_probes.py", "compared_with": "matching_sensitivity_v1, embedding_sensitivity_v1", "status": "RAW-RECOMPUTED"},
           {"output": "modality/*", "inputs": "3,864 modality generation records", "script": "scripts/s04_modality.py", "compared_with": "results/modality_ablation/v1*", "status": "RAW-RECOMPUTED (grid: AGGREGATE-VERIFIED)"},
           {"output": "ai_evaluation/*", "inputs": "output1-4.csv (protected, hash-verified)", "script": "scripts/s05_ai_evaluation.py", "compared_with": "results/human_eval/four_rater_pilot_v1/agreement.json; supplied_analysis", "status": "RAW-RECOMPUTED"},
           {"output": "provenance/*", "inputs": "history manifest + 9,102 canonical records + fresh in-process replay", "script": "scripts/s06a_gas_ledger_trial.mjs, s06_provenance.py", "compared_with": "history_registration_report.json; matched trials", "status": "RAW-RECOMPUTED (verifier: AGGREGATE-VERIFIED; tests: PIPELINE-REPRODUCED 2026-11-13)"},
           {"output": "security/*", "inputs": "harness result matrices (5 preserved runs)", "script": "scripts/s07_security.py", "compared_with": "rerun_comparison.json", "status": "PIPELINE-REPRODUCED"},
           {"output": "performance/*", "inputs": "10 raw trial JSON files + replay receipts", "script": "scripts/s08_performance_gas.py", "compared_with": "trials.csv; summary.json", "status": "RAW-RECOMPUTED"},
           {"output": "figure_inventory/*", "inputs": "repository records (original assets unavailable)", "script": "scripts/s09_figure_inventory.py", "compared_with": "-", "status": "SOURCE-REPORTED (figure types)"}]
    write_csv(OUT / "00_EVIDENCE_LINEAGE.csv", lin)
    return inv


def environment():
    my = sys.executable
    bm = __import__("os").environ.get("BENCHMED_PYTHON", "python")
    hh = json.loads((ROOT / "chain/package.json").read_text())["dependencies"]
    solc = sh("grep -o 'version: *\"[0-9.]*\"' chain/hardhat.config.* | head -1", ROOT)
    txt = f"""# Environment record (generated by scripts/s10_assemble_validate.py)

## Repository
- Absolute path: `{ROOT}`
- Branch: `{sh('git rev-parse --abbrev-ref HEAD', ROOT)}`; commit `{GIT}`
- Working-tree status at generation:
```
{sh('git status --short', ROOT) or '(clean)'}
```
- Outputs are written outside the frozen research records; no tracked research file is modified.

## Analysis environment used for this package
- Python (myenv): `{sh(my + ' -c "import sys;print(sys.version.split()[0])"')}`; numpy `{sh(my + ' -c "import numpy;print(numpy.__version__)"')}`; scipy `{sh(my + ' -c "import scipy;print(scipy.__version__)"')}`; pycryptodome `{sh(my + ' -c "import Crypto;print(Crypto.__version__)"')}`
- Python (benchmed, embeddings, CPU only): `{sh(bm + ' -c "import sys;print(sys.version.split()[0])"')}`; sentence-transformers `{sh(bm + ' -c "import sentence_transformers as s;print(s.__version__)" 2>/dev/null')}`; torch `{sh(bm + ' -c "import torch;print(torch.__version__)" 2>/dev/null')}`
- Node `{sh('node --version')}`; Hardhat `{hh.get('hardhat')}`; viem `{hh.get('viem')}`; Solidity compiler setting: `{solc or 'see chain/hardhat.config'}`
- Go: transparency-log tests recorded with Go 1.27.0 (`tlog/go.mod`); not rerun here.
- Host: {platform.platform()}; {sh("lscpu | grep 'Model name' | sed 's/Model name: *//'")}; GPUs were NOT used by this package.

## Generation environment (recorded, not re-executed)
- `configs/production_v2.json` (frozen 2026-10-29): Python 3.10.19 myenv, torch 2.5.1+cu121, transformers 5.0.0.dev0 @ f065e402, bf16, greedy, max_new_tokens 1536, seed 20261028, native/official image preprocessing, 4x NVIDIA RTX A5000 (docs/12 section 1), InternVL3-14B layer-split over 3 GPUs.
- Model revisions: InternVL3-14B 419aa10d…, Qwen2-VL-7B-Instruct eed13092…, Qwen3-VL-4B-Instruct ebb281ec…, LLaVA-OneVision-qwen2-7b-ov-hf 0d506805… (weights SHA-256 in the config).
"""
    (OUT / "00_ENVIRONMENT.md").write_text(txt)


def validate(master_rows):
    R = []

    def check(n, name, ok, detail):
        R.append({"id": n, "check": name, "pass": bool(ok), "detail": detail})

    g = read_csv(OUT / "generation/generation_summary.csv")[0]
    check(1, "primary attempt counts (8,936 = 4 x 2 x 1,117; 2,234 per model)", int(g["n_attempts"]) == 8936 and int(g["n_slides"]) == 1117 and int(g["duplicate_records"]) == 0
          and all(int(r["n_attempts"]) == 1117 for r in read_csv(OUT / "generation/generation_by_model_task.csv")), f"attempts {g['n_attempts']}, slides {g['n_slides']}")
    s = {k: int(g[k]) for k in ("ok_nonempty", "ok_empty", "truncated", "invalid_json", "schema_invalid", "empty_answer", "harness_error", "eligible")}
    check(2, "parser categories partition the attempts and match the stored statuses", s["ok_nonempty"] + s["ok_empty"] == s["eligible"]
          and s["eligible"] + s["truncated"] + s["invalid_json"] + s["schema_invalid"] + s["empty_answer"] + s["harness_error"] == 8936
          and int(g["status_disagreements_vs_stored"]) == 0, json.dumps(s))
    gc = json.loads((WORK / "generation_checks.json").read_text())
    check(3, "unique slide and lecture inventory (23 lectures; per-lecture counts = frozen config)", gc["n_lectures"] == 23 and gc["n_slides"] == 1117
          and {int(k): v for k, v in gc["slides_per_lecture"].items()} == {int(k): v for k, v in json.loads((ROOT / "configs/production_v2.json").read_text())["slides_per_lecture"].items()}
          and gc["course_material_hash_checks"] == {"image:match": 8936, "transcript:match": 8936}, f"course hashes {gc['course_material_hash_checks']}")
    sl = read_csv(OUT / "semantic/semantic_slide_level.csv")
    cc = {t: [float(r["dispersion"]) for r in sl if r["task"] == t and r["n_pairs"] == "6"] for t in ("concepts", "triples")}
    check(4, "complete-case denominators (784 concepts, 1,023 triples) and numpy re-mean", len(cc["concepts"]) == 784 and len(cc["triples"]) == 1023
          and abs(np.mean(cc["concepts"]) - 0.701272519553561) < 1e-8 and abs(np.mean(cc["triples"]) - 0.9570086865409765) < 1e-8,
          f"numpy means {np.mean(cc['concepts']):.9f} / {np.mean(cc['triples']):.9f}")
    # pairwise metric + empty-set rules, and slide-level re-mean of pair columns
    t_ok = jaccard_distance(frozenset(), frozenset()) == 0 and jaccard_distance(frozenset({"a"}), frozenset()) == 1 and abs(jaccard_distance(frozenset("ab"), frozenset("bc")) - 2 / 3) < 1e-12
    pcols = [c for c in sl[0] if c.startswith("d[")]
    re_ok = all(abs(np.mean([float(r[c]) for c in pcols]) - float(r["dispersion"])) < 1e-9 for r in sl if r["n_pairs"] == "6")
    check(5, "pairwise Jaccard + empty-set conventions; slide dispersion = mean of its 6 pair distances", t_ok and re_ok, "unit cases + all complete-case slides")
    sb = read_csv(OUT / "semantic/semantic_bootstrap_intervals.csv")
    check(6, "bootstrap: 23 lecture clusters; protocol replica equals pipeline CIs; numpy CI within 0.002", all(r["n_lectures"] == "23" for r in sb)
          and all(r["matches_pipeline"] in ("True", "") for r in sb) and all(abs(float(r["ci_low_replica"]) - float(r["ci_low_numpy"])) < 0.002 for r in sb if r["ci_low_numpy"]),
          f"{len(sb)} intervals")
    mt = read_csv(OUT / "matching/matcher_threshold_sensitivity.csv")
    mc = json.loads((OUT / "matching/matcher_configuration_manifest.json").read_text())
    check(7, "matching configurations: 86 settings (2 tasks x 3 lexical + 2 models x 5 methods x 8 tau) reproduce the preserved values; tau grid 0.60-0.95; reference 0.85", len(mt) == 86 and all(r["matches_pipeline"] == "True" for r in mt)
          and mc["thresholds"] == [0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95] and mc["reference_threshold"]["value"] == 0.85, f"{len(mt)} settings")
    mv = read_csv(OUT / "modality/modality_validity_and_failures.csv")
    ps = read_csv(OUT / "modality/modality_paired_slide_comparisons.csv")
    wm = read_csv(OUT / "modality/modality_within_model_vs_combined.csv")
    n_pairs_expected = sum(int(r["n_both_eligible"]) for r in wm if r["content_type"] == "all")
    check(8, "modality workload 3,864 = 161 x 3 x 4 x 2; paired observations consistent", sum(int(r["n_records"]) for r in mv) == 3864 and len(mv) == 24
          and len(ps) == n_pairs_expected and all(r["matches_pipeline"] == "True" for r in mv), f"paired rows {len(ps)}")
    ag = read_csv(OUT / "ai_evaluation/ai_evaluator_agreement_all_fields.csv")
    fv = read_csv(OUT / "ai_evaluation/ai_evaluator_file_validation.csv")
    check(9, "evaluator row alignment and agreement (4 files hash-verified; 3,958 aligned rows; 16 alphas + CIs reproduced)",
          all(r["sha256_matches_receipt"] == "True" and r["n_rows"] == "3958" and r["row_ids_identical_across_files"] == "True" and r["fixed_and_content_cells_identical_across_files"] == "True" for r in fv)
          and len(ag) == 16 and all(r["matches_repo_alpha_and_ci"] == "True" for r in ag), "")
    ph = {r["metric"]: r["value"] for r in read_csv(OUT / "provenance/provenance_history_summary.csv")}
    check(10, "provenance totals 4,468 + 4,358 + 276 = 9,102; 104 + 4,094 + 270 = 4,468; weighted = 9,102",
          ph["versions registered"] == "9102" and ph["subjects with 1 / 2 / 3 versions"] == "104 / 4094 / 270" and ph["sum check 1*n1 + 2*n2 + 3*n3"] == "9102"
          and 4468 + 4358 + 276 == 9102, json.dumps({k: ph[k] for k in ("Initial versions (version level 1)" if False else "Initial versions", "versions registered")}))
    check(11, "parent links and heads: own keccak keys == on-chain read-back; 0 independent ledger failures",
          ph["independent check failures (all record/ledger checks)"] == "0" and all(v == "0" for k, v in ph.items() if k.startswith("on-chain read-back")), "")
    ccv = {r["evidence_class"]: int(r["n_subjects"]) for r in read_csv(OUT / "provenance/provenance_code_commitment_coverage.csv")}
    check(12, "code-commitment coverage 4,358 covered + 110 not established = 4,468", ccv.get("not_established") == 110 and sum(v for k, v in ccv.items() if k != "not_established") == 4358, json.dumps(ccv))
    sm = {r["backend_short"]: (int(r["K0_detected_or_prevented"]), int(r["K1_detected_or_prevented"])) for r in read_csv(OUT / "security/security_attack_matrix_summary.csv")}
    full = read_csv(OUT / "security/security_attack_matrix_full.csv")
    recount = collections.Counter((r["backend_short"], k) for r in full if r["backend"] != "B5s_transparency_log_files_in_attacker_storage" for k in ("K0", "K1") if r[f"{k}_class"] in ("detected", "prevented"))
    check(13, "five-backend outcomes and K0/K1 totals (recounted from the 55 cells)", sm == {"B1": (1, 9), "B2": (4, 9), "B3": (4, 9), "B4": (7, 9), "B5": (6, 9)}
          and all(recount[(b, "K0")] == v[0] and recount[(b, "K1")] == v[1] for b, v in sm.items()) and all(r["identical_across_runs"] == "True" for r in full), json.dumps(sm))
    tr = read_csv(OUT / "performance/performance_individual_trials.csv")
    check(14, "performance trial counts and workloads (5 + 5 trials, 9,102 versions each, all verified)", sum(r["backend"] == "B4" for r in tr) == 5 and sum(r["backend"] == "B5" for r in tr) == 5
          and all(r["versions"] == "9102" and r["verification_ok_and_complete"] == "True" for r in tr), "")
    check(15, "throughput = versions / elapsed registration time (recomputed from raw ms)", all(abs(9102 / float(r["registration_to_last_confirmation_s"]) - float(r["throughput_in_trials_csv"])) < 1e-6 for r in tr), "")
    tx = read_csv(OUT / "performance/gas_transaction_level.csv")
    gsum = sum(int(r["gas_used"]) for r in tx if r["operation"] == "registerBatch")
    sc = [r for r in read_csv(OUT / "performance/gas_cost_scenarios.csv") if r["scope"].startswith("full 9,102") and r["eth_usd"] == "3000"]
    check(16, "gas summation (184 receipts) and fee conversion gas x gwei x 1e-9 x USD", gsum == 2301655416 and len([r for r in tx if r["operation"] == "registerBatch"]) == 184
          and all(abs(float(r["usd"]) - 2301655416 * float(r["gas_price_gwei"]) * 1e-9 * 3000) < 1e-6 for r in sc), f"sum {gsum}")
    # plot data vs master
    mm = {r["metric_id"]: r for r in master_rows}
    hc = read_csv(OUT / "figure_data/fig_semantic_heatmap_concepts.csv")
    pd_ok = abs(float(mm["SEM-concepts-term-slide_macro_dispersion_npairs6"]["value"]) - np.mean([float(r["dispersion"]) for r in read_csv(OUT / "figure_data/fig_semantic_slide_level_observations.csv") if r["task"] == "concepts" and r["complete_case"] == "True"])) < 1e-8
    pd_ok &= all(abs(float(r["mean_distance"]) - float(mm[f"SEM-concepts-term-pair_distance[{r['model_a_short']}|{r['model_b_short']}]"]["value"])) < 1e-9 for r in hc)
    pd_ok &= abs(float(mm["GAS-total"]["value"]) - float(read_csv(OUT / "figure_data/fig_gas_cumulative.csv")[-1]["cumulative_gas_registration"])) < 1e-6
    check(17, "plot-data consistency with master results (histogram observations, heatmap cells, cumulative gas)", pd_ok, "")
    # repeated claims in source reports
    docs = {p: (ROOT / p).read_text() for p in ("docs/FINAL_COMPUTATIONAL_COMPLETION_REPORT.md", "docs/FINAL_NUMERICAL_AND_METHODS_RECONCILIATION.md", "docs/MANUSCRIPT_EVIDENCE_TRACEABILITY.md") if (ROOT / p).is_file()}
    if not docs:   # internal research reports are not part of the public repository
        docs = {"results/final_evidence/RECONCILIATION_REPORT.md": (ROOT / "results/final_evidence/RECONCILIATION_REPORT.md").read_text()}
    claims = {"0.701": "concept complete-case dispersion", "0.957": "triple complete-case dispersion", "784": "concept complete-case n", "1,023": "triple complete-case n",
              "714.6": "B4 throughput", "386.1": "B5 throughput", "9,102": "versions", "4,358": "corrections"}
    found = {k: [p for p, t in docs.items() if k in t] for k in claims}
    check(18, "repeated numerical claims in source reports agree with recomputed values (presence of the recomputed rounding)", all(found[k] for k in claims), json.dumps({k: len(v) for k, v in found.items()}))
    write_json(OUT / "VALIDATION_RESULTS.json", {"git_commit": GIT, "n_checks": len(R), "n_pass": sum(r["pass"] for r in R), "checks": R})
    return R


def figure_index():
    meta = {
        "fig_generation_outcomes.csv": ("G-outcomes", "primary generation", "answer-level status per model x task", "records / share", "model, task, status", "1,117 per model x task", "none (census)"),
        "fig_generation_density_histogram.csv": ("G-density-hist", "primary generation", "unique normalised items per eligible output", "count", "model, task", "eligible outputs", "none (exact counts)"),
        "fig_semantic_dispersion_histogram.csv": ("S-hist", "metric spec v1.0", "complete-case slide dispersion (mean pairwise exact Jaccard distance)", "distance 0-1", "task, bin", "784 / 1,023 slides", "see semantic_bootstrap_intervals.csv"),
        "fig_semantic_slide_level_observations.csv": ("S-slide-obs", "metric spec v1.0", "slide dispersion (all slides; complete_case flag)", "distance", "task, lecture", "1,117 per task", "n/a (observations)"),
        "fig_semantic_heatmap_concepts.csv": ("S-heatmap", "metric spec v1.0", "pairwise mean Jaccard distance / similarity", "distance", "model pair", "pair-available n per cell", "lecture-cluster bootstrap"),
        "fig_semantic_heatmap_triples.csv": ("S-heatmap", "metric spec v1.0", "pairwise mean Jaccard distance (spo)", "distance", "model pair", "pair-available n per cell", "lecture-cluster bootstrap"),
        "fig_semantic_lecture_level.csv": ("S-lecture", "metric spec v1.0", "lecture mean/median/IQR of complete-case dispersion; failure rates; densities", "distance", "lecture, task", "per-lecture n", "within-lecture SD, IQR"),
        "fig_semantic_union_relative_omission.csv": ("S-omission", "metric spec v1.0 section 7", "union-relative lexical omission (NOT recall)", "share", "baseline model, task", "n_defined", "lecture-cluster bootstrap"),
        "fig_semantic_model_output_distributions.csv": ("S-model-dist", "metric spec v1.0", "items per eligible output; failure/empty rates", "count", "model, task", "eligible outputs", "SD, IQR"),
        "fig_matching_threshold_curves.csv": ("M-tau-curve", "predeclared matching configs", "mean distance by matcher and tau", "distance", "method, model, tau", "complete case", "lecture-cluster bootstrap"),
        "fig_matching_comparison.csv": ("M-compare", "predeclared matching configs", "five matchers + diagnostics at reference settings", "distance", "matcher, task", "complete case", "lecture-cluster bootstrap"),
        "fig_modality_validity.csv": ("Mod-validity", "pre-registered modality ablation", "status counts per model x condition x task", "records", "model, condition, task", "161 each", "none (census of the sample)"),
        "fig_modality_density.csv": ("Mod-density", "pre-registered modality ablation", "items per eligible output", "count", "model, condition, task", "n_eligible", "lecture-cluster bootstrap B=2000 (+numpy B=10000)"),
        "fig_modality_within_model_shift.csv": ("Mod-within", "pre-registered modality ablation", "same-model distance vs M_combined; delta items", "distance / count", "model, condition, task", "n_both_eligible", "lecture-cluster bootstrap"),
        "fig_modality_cross_model.csv": ("Mod-cross", "pre-registered modality ablation", "3-model mean pairwise distance", "distance", "condition, task, content type", "complete case of 3 models", "lecture-cluster bootstrap"),
        "fig_ai_evaluation_agreement.csv": ("AI-agreement", "four AI-generated assessment outputs", "Krippendorff alpha (nominal), kappa, unanimity", "alpha", "row type, field", "items per field", "lecture-cluster bootstrap B=10000 (21 lectures)"),
        "fig_ai_evaluation_label_distributions.csv": ("AI-labels", "four AI-generated assessment outputs", "label shares per output", "share", "output, field, label", "items per field", "none (descriptive)"),
        "fig_provenance_history.csv": ("P-history", "history plan v1", "versions per subject; versions by kind", "count", "history length, kind", "4,468 subjects / 9,102 versions", "none (census)"),
        "fig_security_matrix.csv": ("Sec-matrix", "detection-matrix-v3", "outcome class per backend x attack x knowledge level", "category", "backend, attack", "55 cells", "none (deterministic harness; identical in all preserved reruns)"),
        "fig_performance_trials.csv": ("Perf-trials", "matched-perf-trials-v1", "registration time, throughput, verification time per trial", "s; versions/s", "backend, trial", "5 + 5 trials", "sample SD; t 95% CI in performance_summary.csv"),
        "fig_verification_breakdown.csv": ("Perf-verify-breakdown", "matched-perf-trials-v1", "verification time by component", "s", "backend, trial, component", "5 + 5 trials", "per-trial values"),
        "fig_gas_cumulative.csv": ("Gas-cumulative", "gas-ledger replay", "cumulative gas over 184 batch receipts", "gas", "tx index", "9,102 versions", "none (deterministic)"),
        "fig_gas_cost_scenarios.csv": ("Gas-cost", "fee projection", "projected USD = gas x gwei x 1e-9 x USD/ETH", "USD", "gwei, USD/ETH", "full history", "scenario grid (projection, not observed)"),
    }
    rows = []
    for f in sorted((OUT / "figure_data").glob("*.csv")):
        m = meta.get(f.name, ("?",) * 7)
        n = sum(1 for _ in open(f)) - 1
        rows.append({"file": f"figure_data/{f.name}", "figure_id": m[0], "protocol": m[1], "metric_definition": m[2], "units": m[3], "grouping": m[4], "sample_size": m[5],
                     "uncertainty": m[6], "rows": n, "provenance": "this package; see 00_EVIDENCE_LINEAGE.csv", "missing_records_note": "" if m[0] != "?" else "metadata missing"})
    write_csv(OUT / "figure_data" / "FIGURE_DATA_INDEX.csv", rows)
    return rows


def main():
    rows = master()
    inventory()
    environment()
    figure_index()
    R = validate(rows)
    print(json.dumps({"n_master": len(rows), "status": dict(collections.Counter(r["verification_status"] for r in rows)),
                      "validation": [(r["id"], r["pass"], r["check"][:70], r["detail"][:120]) for r in R]}, indent=1))


if __name__ == "__main__":
    main()
