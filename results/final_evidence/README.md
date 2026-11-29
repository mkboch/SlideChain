# Final evidence (verified numbers)

This directory is the single numerical source of truth for the SlideChain manuscript. It was produced by `analysis/independent_recalculation/` on 2026-11-28 from research commit `c64b203`.

## Start here

| File | Content |
|---|---|
| `EXECUTIVE_RESULTS_SUMMARY.md` | The headline numbers, by area |
| `MASTER_RESULTS.csv` / `.json` | 197 results, each with its definition, denominator, CI method, source file with SHA-256, script and verification status |
| `RECONCILIATION_REPORT.md` | Recomputed values compared with earlier checkpoints |
| `DISCREPANCY_REPORT.md` | Methodological differences and superseded legacy values |
| `VALIDATION_RESULTS.json` | The 18 automated cross-checks (all pass) |
| `00_EVIDENCE_LINEAGE.csv`, `00_SOURCE_INVENTORY.csv` | The inputs behind each output group |
| `figure_data/` | 23 plotting-ready datasets, indexed with metadata in `FIGURE_DATA_INDEX.csv` |
| `figure_inventory/` | The original-figure inventory and the retain / recalculate / remove decisions |

**Subdirectories:** `generation/`, `semantic/`, `matching/`, `modality/`, `ai_evaluation/`, `provenance/`, `security/` and `performance/`.

## Status codes

| Code | Meaning |
|---|---|
| RAW-RECOMPUTED | Recalculated from the primary records by independent code |
| PIPELINE-REPRODUCED | Identical output from the original harnesses across the preserved runs |
| AGGREGATE-VERIFIED | Reconciled against preserved aggregates only |

No result is UNVERIFIED or CONTRADICTED.

## Interpretation boundaries

These apply to every number in this directory:
- Model disagreement is a lexical statistic, not incorrectness. The four-model union is not ground truth.
- Embedding matches are proximity candidates.
- P01–P04 are AI-generated outputs reviewed by two researchers.
- Chain results are local and single-operator.
- Fees are projections.
- The evidence comes from one course.
