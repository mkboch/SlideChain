# Figure selection recommendations

## What could be located

**The original manuscript is not on this server, and neither are its figure files or plotting scripts.**
- A bounded search of the research server's data and home directories was made on 2026-11-28.
- These files exist only on the authors' Windows machine:
  - `SlideChain_TMM.zip` (transfer item T7);
  - `F:\Research Files\SlideChain\SlideChain\figures\` (T6);
  - the legacy analysis CSVs (T3).
- The transfer package (`docs/19_legacy_transfer_package.md`) was prepared but never received.

**Consequence:**
- **0 original figure files located.**
- The original figures are inventoried **by type** (15 types), from two sources: the authors' description (about 8 main and 18 supplementary figures) and the reviewer matrix.
- Their numbers and captions remain unknown.
- Exact reproduction of any original figure is impossible without the T3/T6/T7 transfer. Every replacement below uses recomputed data instead.
- Also located: 5 revision-era figures (2026-10/11) whose inputs were reproduced exactly here.

## Classification of the 15 original figure types

| Decision | Count | Figure types |
|---|---:|---|
| **A. Retain / adapt** | 1 | Architecture diagram: redraw for the versioned registry and the trust boundary |
| **B. Recalculate / replace** | 11 | Concept and triple disagreement histograms; concept and triple heatmaps; model-wise extraction; lecture-level variation; union-relative "coverage" plots; tamper detection → 5 × 11 attack matrix; gas distribution; cumulative gas and cost; registration timing |
| **C. Remove** | 3 | Quartile "stability classes" (definitional, SEM-2); block-timestamp diagnostics (not wall-clock, PERF-1); public-scale extrapolations (unsupported) |

Also:
- **Revision-era figures retained:** 5. These are outcomes, complete-case dispersion, union-relative omission and two embedding-τ curves. Regenerate them in the final style from `figure_data/`.
- **New figures supported by verified data:** 5. These are matcher comparison, modality ablation, AI-output agreement, version-history structure and the verification-time breakdown.

## Recommended placement (10-page main paper)

**Main paper** (at most about 5 figures):
1. Architecture and trust boundary (adapted).
2. Generation outcomes by model × task (`fig_generation_outcomes.csv`). Failures must be visible next to every agreement number.
3. Complete-case dispersion: histogram for concepts and triples, plus the matcher-comparison inset (`fig_semantic_dispersion_histogram.csv`, `fig_matching_comparison.csv`).
4. Attack matrix, B1–B5 × A1–A8 at K0 and K1 (`fig_security_matrix.csv`). A compact table may serve better than a figure.
5. Matched performance B4 vs B5: one compact panel or table (`fig_performance_trials.csv`), with the implementation caveat.

**Supplement:**
- pairwise heatmaps;
- lecture-level distributions;
- union-relative omission;
- per-model output distributions;
- τ curves;
- modality panels;
- AI-output agreement and label distributions;
- version-history structure;
- verification breakdown;
- cumulative gas and fee scenarios (labelled projections).

**Artifact archive only:**
- slide-level observations;
- per-transaction gas;
- per-trial raw values.

**Removed entirely:**
- stability classes;
- block-timestamp throughput;
- public-scale extrapolations;
- union-breadth "disagreement";
- legacy coverage-loss values (62 % / 40 %) presented as estimates.

## Desired figures that cannot be regenerated exactly

The original figures as published cannot be regenerated, because their inputs (the legacy parser outputs and Windows analysis CSVs) are not on the server and were themselves defective.

All replacement figures can be made from `figure_data/`.
