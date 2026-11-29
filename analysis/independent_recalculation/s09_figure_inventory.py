"""Part 11: original-figure inventory and retain / recalculate / remove classification.

The original manuscript, its figure files and its plotting scripts are NOT on this server (bounded search 2026-11-28;
docs/08_missing_resources.md items T6/T7; docs/01_server_inventory.md section 5). Original figures are therefore inventoried
by TYPE, from the authors' description (8 main + ~18 supplementary) and the reviewer matrix (docs/03_review_matrix.csv).
Individual figure numbers and captions are UNKNOWN until SlideChain_TMM.zip / figures_legacy are supplied.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import OUT, ROOT, write_csv

FI = OUT / "figure_inventory"
NA = "NOT_AVAILABLE on server (Windows-only; transfer items T6/T7 never received)"

ORIG = [
    # id, type, question, legacy metric/data, validity, decision, reason, replacement data, placement
    ("O-ARCH", "Architecture diagram", "How does SlideChain connect VLM extraction to on-chain registration?", "design (single-registration contract)",
     "outdated: shows a single-registration contract without versions, parents, registrar control or verifier", "A. RETAIN / ADAPT",
     "concept still valid; redraw for the versioned registry (versions, parent links, stale-head rule, commitments, verifier, trust boundary)",
     "provenance/provenance_protocol_and_trust_assumptions.md; provenance/provenance_version_types.csv", "main"),
    ("O-HIST-C", "Concept disagreement histogram", "How much do models disagree per slide (concepts)?", "union cardinality of 4 sets (legacy parser outputs)",
     "invalid metric (union breadth is not disagreement, SEM-1) and defective legacy parsing", "B. RECALCULATE / REPLACE",
     "same question answered with complete-case mean pairwise Jaccard distance", "figure_data/fig_semantic_dispersion_histogram.csv; figure_data/fig_semantic_slide_level_observations.csv", "main"),
    ("O-HIST-T", "Triple disagreement histogram", "Same, triples", "union cardinality (legacy)", "invalid metric (SEM-1)", "B. RECALCULATE / REPLACE",
     "as above for triples (complete case n=1,023)", "figure_data/fig_semantic_dispersion_histogram.csv", "main (panel with concepts)"),
    ("O-HEAT-C", "Concept Jaccard heatmap (model x model)", "Which model pairs agree?", "legacy exact Jaccard on legacy outputs",
     "inputs defective (legacy parser, 7 models incl. degenerate ones)", "B. RECALCULATE / REPLACE", "recompute on 4 models, pair-available denominators",
     "figure_data/fig_semantic_heatmap_concepts.csv", "supplement"),
    ("O-HEAT-T", "Triple Jaccard heatmap", "Same, triples", "legacy", "inputs defective", "B. RECALCULATE / REPLACE", "recompute",
     "figure_data/fig_semantic_heatmap_triples.csv", "supplement"),
    ("O-STAB", "Quartile-based stability classes (stable / moderate / unstable)", "Which slides/lectures are 'stable'?", "empirical quartiles of union breadth",
     "definitional labels without validation (SEM-2); invalid base metric", "C. REMOVE",
     "replace with the continuous distribution (histogram / lecture-level box data); no stability labels", "figure_data/fig_semantic_lecture_level.csv", "removed"),
    ("O-MODEL", "Model-wise extraction statistics", "How many items does each model extract?", "legacy counts incl. parser artefacts and filter-induced empties",
     "inputs defective (truncation returned single items; template echo)", "B. RECALCULATE / REPLACE", "recompute per model on eligible outputs, with failure rates",
     "figure_data/fig_semantic_model_output_distributions.csv; figure_data/fig_generation_density_histogram.csv; figure_data/fig_generation_outcomes.csv", "main (outcomes) + supplement (density)"),
    ("O-LECT", "Lecture-level semantic comparison", "How does disagreement vary by lecture?", "legacy union breadth per lecture", "invalid metric", "B. RECALCULATE / REPLACE",
     "lecture means, medians, IQR, n per lecture", "figure_data/fig_semantic_lecture_level.csv", "supplement"),
    ("O-COV", "Union-relative coverage plots ('coverage loss' 62 % / 40 %)", "How much of the 4-model union does InternVL3 miss?",
     "legacy coverage loss (concepts 62 %, triples 40 %)", "terminology wrong (not recall/coverage, SEM-4) and inputs defective", "B. RECALCULATE / REPLACE",
     "union-relative lexical omission (macro/micro, defined denominators), explicitly not recall", "figure_data/fig_semantic_union_relative_omission.csv", "supplement"),
    ("O-TAMPER", "Simple tamper-detection plot", "Does the chain detect tampering?", "legacy single-contract tamper test", "superseded: no baselines, no threat model",
     "B. RECALCULATE / REPLACE", "replace with the 5-backend x 11-attack matrix at K0/K1", "figure_data/fig_security_matrix.csv", "main (matrix as table or heat grid)"),
    ("O-GASDIST", "Gas distribution (single-registration contract)", "What does a registration cost?", "legacy 231,430 gas/registration (unverified)",
     "different (superseded) contract; legacy figures unverifiable", "B. RECALCULATE / REPLACE", "per-transaction gas of the 9,102-version history",
     "performance/gas_transaction_level.csv; performance/gas_distribution.csv", "supplement"),
    ("O-GASCUM", "Cumulative gas and cost", "How does cost grow with registrations?", "legacy gas x 30 gwei x $ (inconsistent $780)",
     "superseded contract; inconsistent units (PERF-2)", "B. RECALCULATE / REPLACE", "cumulative gas over the 184 batch receipts; fees as labelled projections",
     "figure_data/fig_gas_cumulative.csv; figure_data/fig_gas_cost_scenarios.csv", "supplement"),
    ("O-BLOCK", "Transaction / block diagnostics (block timestamps)", "How fast are registrations?", "throughput inferred from block timestamps",
     "invalid timing method (PERF-1: simulated block timestamps are not wall-clock)", "C. REMOVE",
     "replace with wall-clock matched trials", "figure_data/fig_performance_trials.csv", "removed"),
    ("O-TIME", "Registration timing", "Registration latency/throughput", "legacy block-timestamp timing", "invalid method", "B. RECALCULATE / REPLACE",
     "matched 5+5 fresh-process trials (B4 vs B5), verification breakdown", "figure_data/fig_performance_trials.csv; figure_data/fig_verification_breakdown.csv", "main (one compact panel or table)"),
    ("O-SCALE", "Public-scale extrapolations", "What would it cost / how fast at scale on a public chain?", "linear extrapolation from local chain",
     "unsupported: local single-node chain, no public-chain measurement", "C. REMOVE", "keep only explicitly conditional fee projections (table), no performance extrapolation",
     "performance/gas_cost_scenarios.csv", "removed (fees as a supplement table only)"),
]

REV = [("results/analysis/publication_v1/figures/fig_outcomes.svg", "generation outcomes by model x task (revision figure, 2026-10-30)"),
       ("results/analysis/publication_v1/figures/fig_dispersion.svg", "complete-case dispersion (revision figure)"),
       ("results/analysis/publication_v1/figures/fig_union_relative_omission.svg", "union-relative lexical omission (revision figure)"),
       ("results/analysis/embedding_sensitivity_v1/figures/distance_vs_tau_primary.svg", "embedding threshold curve, MPNet (revision figure)"),
       ("results/analysis/embedding_sensitivity_v1/figures/distance_vs_tau_secondary.svg", "embedding threshold curve, BGE (revision figure)")]

NEW = [("N-MATCH", "Matcher comparison / threshold curves", "figure_data/fig_matching_comparison.csv; figure_data/fig_matching_threshold_curves.csv", "main (one panel) or supplement"),
       ("N-MOD", "Modality ablation: validity, density, within-model shift, cross-model dispersion", "figure_data/fig_modality_*.csv", "main (one panel) + supplement"),
       ("N-AI", "Agreement among four AI-generated assessment outputs (alpha with CIs) and label distributions", "figure_data/fig_ai_evaluation_agreement.csv; figure_data/fig_ai_evaluation_label_distributions.csv", "supplement (table in main)"),
       ("N-HIST", "Version-history structure (versions per subject, kinds)", "figure_data/fig_provenance_history.csv", "supplement"),
       ("N-VERIFY", "Verification-time breakdown (RPC vs computation; tlog phases)", "figure_data/fig_verification_breakdown.csv", "supplement")]


def main():
    inv, cls, avail = [], [], []
    for (fid, typ, q, metric, validity, dec, reason, repl, place) in ORIG:
        inv.append({"figure_id": fid, "figure_type": typ, "original_number_and_caption": "UNKNOWN (manuscript not on server)", "original_asset": NA,
                    "original_plotting_script": NA, "scientific_question": q, "original_metric_or_data": metric, "current_validity": validity,
                    "source_of_this_description": "authors' figure-type list (2026-11-28 directive); docs/03_review_matrix.csv; docs/01 section 6; docs/23 section 5"})
        cls.append({"figure_id": fid, "figure_type": typ, "decision": dec, "reason": reason, "recommended_placement": place})
        avail.append({"figure_id": fid, "replacement_data": repl, "replacement_data_status": "AVAILABLE (recomputed here)" if dec != "C. REMOVE" else "AVAILABLE (as replacement, not as the removed figure)",
                      "original_inputs": "NOT_AVAILABLE (legacy Windows CSVs, transfer item T3)", "missing_raw_records_for_exact_original_reproduction": "legacy outputs, analysis scripts and chain logs on the Windows machine (LEG-1)"})
    for p, d in REV:
        f = ROOT / p
        inv.append({"figure_id": "R-" + Path(p).stem, "figure_type": d, "original_number_and_caption": "revision-era figure (not in the original manuscript)",
                    "original_asset": p if f.is_file() else "missing", "original_plotting_script": "scripts/make_figures.py" if "publication_v1" in p else "scripts/embedding_matching_sensitivity.py --figures-only",
                    "scientific_question": d, "original_metric_or_data": "current corrected metrics", "current_validity": "valid (inputs reproduced exactly in this package)", "source_of_this_description": p})
        cls.append({"figure_id": "R-" + Path(p).stem, "figure_type": d, "decision": "A. RETAIN / ADAPT", "reason": "inputs reproduced; regenerate in the final style from figure_data", "recommended_placement": "main" if "dispersion" in p or "outcomes" in p else "supplement"})
    for fid, typ, data, place in NEW:
        avail.append({"figure_id": fid, "replacement_data": data, "replacement_data_status": "AVAILABLE (new figure supported by verified data)", "original_inputs": "n/a (new)",
                      "missing_raw_records_for_exact_original_reproduction": ""})
        cls.append({"figure_id": fid, "figure_type": typ, "decision": "NEW (supported by verified data)", "reason": "", "recommended_placement": place})
    write_csv(FI / "ORIGINAL_FIGURE_INVENTORY.csv", inv)
    write_csv(FI / "FIGURE_RETAIN_RECALCULATE_REMOVE.csv", cls)
    write_csv(FI / "FIGURE_DATA_AVAILABILITY.csv", avail)
    import collections
    print(collections.Counter(c["decision"] for c in cls))


if __name__ == "__main__":
    main()
