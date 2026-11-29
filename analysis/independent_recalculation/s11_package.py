"""Part 14.4: required-output check, privacy/secret screens, SHA256SUMS, deterministic ZIP and integrity test."""
from __future__ import annotations

import csv
import hashlib
import json
import pickle
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, WORK, norm, sha256_file, write_json

REQUIRED = """README.md EXECUTIVE_RESULTS_SUMMARY.md MASTER_RESULTS.json MASTER_RESULTS.csv RECONCILIATION_REPORT.md DISCREPANCY_REPORT.md
REPRODUCIBILITY_METHODS_INVENTORY.md DATA_PRIVACY_AND_RELEASE_NOTES.md 00_SOURCE_INVENTORY.csv 00_ENVIRONMENT.md 00_SOURCE_HASHES.sha256 00_EVIDENCE_LINEAGE.csv
VALIDATION_RESULTS.json TRANSFER_SUMMARY_FOR_CHATGPT.md
generation/generation_summary.csv generation/generation_by_model_task.csv generation/generation_by_lecture.csv generation/generation_failure_reasons.csv
generation/generation_output_density.csv generation/generation_attempt_inventory.csv
semantic/semantic_primary_summary.csv semantic/semantic_slide_level.csv semantic/semantic_lecture_level.csv semantic/semantic_pairwise_model_matrix.csv
semantic/semantic_concept_heatmap_data.csv semantic/semantic_triple_heatmap_data.csv semantic/semantic_model_output_distributions.csv
semantic/semantic_union_relative_omission.csv semantic/semantic_bootstrap_intervals.csv
matching/matcher_comparison.csv matching/matcher_threshold_sensitivity.csv matching/matcher_model_pair_breakdown.csv matching/matcher_guard_probe_results.csv
matching/matcher_bootstrap_intervals.csv matching/matcher_configuration_manifest.json
modality/modality_condition_summary.csv modality/modality_by_model_task.csv modality/modality_paired_slide_comparisons.csv modality/modality_validity_and_failures.csv
modality/modality_prompt_confounders.csv modality/modality_bootstrap_intervals.csv modality/additional_ablation_inventory.csv
ai_evaluation/ai_evaluator_file_validation.csv ai_evaluation/ai_evaluator_agreement_all_fields.csv ai_evaluation/ai_evaluator_pairwise_kappa.csv
ai_evaluation/ai_evaluator_label_distributions.csv ai_evaluation/ai_evaluator_majority_vote_counts.csv ai_evaluation/ai_evaluator_bootstrap_intervals.csv
ai_evaluation/ai_evaluator_reference_overlap.csv ai_evaluation/ai_evaluator_methodology_and_provenance.md
provenance/provenance_history_summary.csv provenance/provenance_versions_per_subject.csv provenance/provenance_version_types.csv provenance/provenance_registration_events.csv
provenance/provenance_verification_results.csv provenance/provenance_code_commitment_coverage.csv provenance/provenance_contract_test_summary.csv
provenance/provenance_protocol_and_trust_assumptions.md
security/security_attack_matrix_full.csv security/security_attack_matrix_summary.csv security/security_attack_definitions.csv security/security_backend_assumptions.csv
security/security_detection_prevention_breakdown.csv security/security_test_evidence.csv
performance/performance_individual_trials.csv performance/performance_summary.csv performance/performance_variability.csv performance/performance_verification_breakdown.csv
performance/performance_workload_configuration.json performance/gas_transaction_level.csv performance/gas_by_version_type.csv performance/gas_distribution.csv
performance/gas_cumulative.csv performance/gas_cost_scenarios.csv
figure_inventory/ORIGINAL_FIGURE_INVENTORY.csv figure_inventory/FIGURE_RETAIN_RECALCULATE_REMOVE.csv figure_inventory/FIGURE_DATA_AVAILABILITY.csv
figure_inventory/FIGURE_SELECTION_RECOMMENDATIONS.md figure_data/FIGURE_DATA_INDEX.csv""".split()

SECRET = [re.compile(p) for p in (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bhf_[A-Za-z0-9]{30,}", r"\bsk-[A-Za-z0-9]{32,}", r"\bgh[pousr]_[A-Za-z0-9]{30,}",
                                  r"\bAKIA[0-9A-Z]{16}\b", r"\bxox[baprs]-[A-Za-z0-9-]{10,}", r"(?i)(private[_ ]?key|secret|mnemonic|password)\s*[:=]\s*\S{8,}",
                                  r"(?i)(private[_ ]?key|secret)[^\n]{0,40}0x[0-9a-f]{64}")]
WORD = re.compile(r"[a-z0-9]+")


def words(t):
    return WORD.findall(t.lower())


def main():
    files = sorted(p for p in OUT.rglob("*") if p.is_file() and "_master_parts" not in p.parts and p.suffix != ".zip")
    rel = [str(p.relative_to(OUT)) for p in files]
    missing = [r for r in REQUIRED if r not in rel]
    empty, parse_err = [], []
    for p in files:
        if p.stat().st_size == 0:
            empty.append(str(p.relative_to(OUT)))
        try:
            if p.suffix == ".csv":
                rows = list(csv.DictReader(open(p, newline="")))
                if not rows:
                    empty.append(str(p.relative_to(OUT)) + " (no data rows)")
            elif p.suffix == ".json":
                json.loads(p.read_text())
        except Exception as e:  # noqa: BLE001
            parse_err.append(f"{p.relative_to(OUT)}: {e}")
    # ---------------- transcript screen (12-word windows)
    shingles = set()
    for f in Path(__import__("os").environ.get("SLIDECHAIN_DATA_ROOT", "data/course")).glob("Lecture */Texts/Slide*.txt"):
        w = words(f.read_text(errors="ignore"))
        for i in range(len(w) - 11):
            shingles.add(hashlib.blake2b(" ".join(w[i:i + 12]).encode(), digest_size=12).digest())
    tr_hits, sec_hits, item_hits = [], [], []
    data = pickle.load(open(WORK / "item_sets.pkl", "rb"))
    long_items = set()
    for k, c in data["items"].items():
        if c is not None and k[3] == "concepts":
            long_items |= {t for t in c["term"] if len(t.split()) >= 4}
    texts = {}
    for p in files:
        if p.suffix in (".csv", ".json", ".md", ".py", ".mjs", ".log", ".txt", ".sha256"):
            t = p.read_text(errors="ignore")
            texts[p] = t
            w = words(t)
            n = sum(1 for i in range(len(w) - 11) if hashlib.blake2b(" ".join(w[i:i + 12]).encode(), digest_size=12).digest() in shingles)
            if n:
                tr_hits.append({"file": str(p.relative_to(OUT)), "windows": n})
            for rx in SECRET if p.name != "s11_package.py" else []:   # this file contains the patterns themselves (self-match)
                for m in rx.finditer(t):
                    sec_hits.append({"file": str(p.relative_to(OUT)), "pattern": rx.pattern[:40]})
    blob = "\n".join(norm(t) for t in texts.values())
    for it in sorted(long_items):
        if it in blob:
            item_hits.append(it)
    item_hit_files = []
    for it in item_hits[:200]:
        item_hit_files.append({"item_sha256_prefix": hashlib.sha256(it.encode()).hexdigest()[:12],
                               "files": [str(p.relative_to(OUT)) for p, t in texts.items() if it in norm(t)]})
    screen = {"files_screened": len(texts), "secret_screen_excluded": ["scripts/s11_package.py (contains the regex definitions; manually reviewed: no secret)"], "transcript_shingles": len(shingles), "transcript_window_hits": tr_hits, "secret_hits": sec_hits,
              "model_item_strings_ge4_words": len(long_items), "model_item_string_hits": len(item_hits), "model_item_hit_files": item_hit_files,
              "missing_required": missing, "empty_outputs": empty, "parse_errors": parse_err}
    write_json(OUT / "logs" / "package_screen.json", screen)
    ok = not (missing or empty or parse_err or tr_hits or sec_hits or item_hits)
    print(json.dumps({k: (v if not isinstance(v, list) else v[:10]) for k, v in screen.items()}, indent=1))
    if not ok:
        sys.exit("PACKAGE BLOCKED: see logs/package_screen.json")
    # ---------------- checksums + zip
    files = sorted(p for p in OUT.rglob("*") if p.is_file() and "_master_parts" not in p.parts and p.name != "SHA256SUMS.txt" and p.suffix != ".zip")
    (OUT / "SHA256SUMS.txt").write_text("".join(f"{sha256_file(p)}  {p.relative_to(OUT)}\n" for p in files))
    zpath = OUT.parent / "SlideChain_Final_Evidence_Recalculation.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files + [OUT / "SHA256SUMS.txt"]:
            zi = zipfile.ZipInfo(f"SlideChain_Final_Evidence_Recalculation/{p.relative_to(OUT)}", date_time=(2026, 11, 28, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, p.read_bytes())
    with zipfile.ZipFile(zpath) as z:
        bad = z.testzip()
        sums = dict(line.split("  ", 1)[::-1] for line in z.read("SlideChain_Final_Evidence_Recalculation/SHA256SUMS.txt").decode().splitlines())
        mism = [n for n, h in sums.items() if hashlib.sha256(z.read("SlideChain_Final_Evidence_Recalculation/" + n)).hexdigest() != h]
        n_entries = len(z.namelist())
    zh = sha256_file(zpath)
    (OUT.parent / "SlideChain_Final_Evidence_Recalculation.zip.sha256").write_text(f"{zh}  SlideChain_Final_Evidence_Recalculation.zip\n")
    print(json.dumps({"zip": str(zpath), "sha256": zh, "bytes": zpath.stat().st_size, "entries": n_entries, "testzip": bad, "checksum_mismatches": mism}, indent=1))


if __name__ == "__main__":
    main()
