# Discrepancy report

No contradictory values were averaged. Where two values exist, both are given, with their cause, and the authoritative one is named.

## A. Current evidence: no numerical contradiction

Every value recomputed here equals the preserved pipeline output (`RECONCILIATION_REPORT.md`). The items below are **methodological or terminological differences** that the manuscript must handle correctly.

| # | Topic | Values or sources | Cause | Authoritative |
|---|---|---|---|---|
| D1 | Interval for the AI-output α (e.g. concept correctness) | repository/protocol [0.097, 0.250]; supplied external analysis [0.096, 0.257]. Same point estimate 0.183 | different bootstrap design. The supplied analysis's seed and resampling are not recorded | the protocol interval: lecture-cluster bootstrap, B = 10,000, seed 20261028, reproduced bit-for-bit |
| D2 | What P01–P04 are | earlier repository documents say "four participants / human evaluation" (`docs/FOUR_RATER_PILOT_RESULTS.md`, traceability §3, TMM checklist S2–S4) | written before the AI origin was confirmed (2026-11-28) | **four AI-generated semantic-assessment outputs reviewed by two researchers**. Those documents are superseded on this point (not edited in this task) |
| D3 | B4 vs B5 verification time | B4: one verifier run per trial. B5: median of 3 verifier repeats per trial | design of `check_matched_perf.py` / `run_matched_perf_trials.py` | report as is, and state the definition. The mean of all 15 B5 repeats is 3.385 s, so the asymmetry does not change any conclusion |
| D4 | "Last-confirmed time" | 12.74 s / 23.58 s | the same quantity as registration wall time to the last confirmation. Confirmation is defined differently by backend: a B4 receipt (automine) vs a B5 witness-cosigned published checkpoint | as recomputed, with definitions |
| D5 | "Guarded MPNet" | concepts use E_concept (no guard applies to a single term); triples use T_pred_strict | naming | describe as "embedding match at τ 0.85; for triples with direction, canonical-predicate and polarity guards" |
| D6 | "Union-relative omission" depends on the baseline | InternVL3 baseline (spec §7) concepts 0.480 / triples 0.711; other baselines 0.419–0.654 / 0.684–0.773 | definition: a different baseline means a different estimand | InternVL3 is the primary baseline. Never call it recall or coverage |
| D7 | Modality "blank image" vs "transcript only" | transcript-only and image-only change the preamble text as well as the input; blank-image keeps the M_combined text byte-identical | design | input-modality effects are confounded with prompt framing except in blank vs combined. M_combined differs from the primary prompt (a framing effect, `modality_prompt_confounders.csv`) |
| D8 | Fee projections in older tables | `results/chain_analysis/cost_scenarios_l1.csv` uses an earlier v1.1 benchmark (266,314.7 gas per single registration, 1,117 synthetic first versions) | a different contract version and workload | for the 9,102-version history use `performance/gas_cost_scenarios.csv`. Do not reuse the 1,117-registration distribution |
| D9 | Revision versions at version index 2 | 276 Revisions = 270 at v3 + 6 at v2 | subjects without a v2 correction (code evidence not established) receive the Revision as v2 | as recorded |

## B. Legacy (original-manuscript) values: superseded

The original manuscript and its analysis files are not on the server (`figure_inventory/FIGURE_SELECTION_RECOMMENDATIONS.md`). The values below are known from repository records (docs/01, docs/03, docs/23) and are **legacy_invalid as estimates**.

| Legacy value | Replacement | Cause |
|---|---|---|
| "Disagreement" = \|union of 4 sets\| (union breadth) | mean pairwise Jaccard distance: 0.701 (concepts) / 0.957 (triples), complete case | changed metric: union breadth is descriptive breadth, not disagreement (SEM-1) |
| Coverage loss 62 % (concepts) / 40 % (triples) | union-relative lexical omission 0.480 / 0.711 (InternVL3 baseline, macro) | changed metric name and denominator. The legacy inputs had parser defects: 256-token cap, single-item truncation parses, template echo, filter-induced empties. New outputs, 4 models, parser-v2. Not comparable; the direction of the change carries no meaning |
| Stable / moderate / unstable quartile classes | none (continuous distributions only) | definitional labels without validation (SEM-2) |
| 231,430 gas per registration; $780 at "30 gwei" | 252,873.6 gas per version (batches of 50) on the versioned contract; projections in `gas_cost_scenarios.csv` | different (single-registration) contract. The legacy figure is unverifiable (Windows chain logs never received), and $780 corresponds to about 1 gwei, not 30 (PERF-2) |
| Throughput from block timestamps | wall-clock matched trials | invalid timing method: simulated block timestamps are not elapsed time (PERF-1) |
| "Two identical runs" (repeatability) | seed / budget / prompt sensitivity grid (22 of 26 units) | different experiment (REP-3) |

## C. Missing raw evidence

- Legacy outputs, analysis CSVs, chain logs, figures and the LaTeX source (Windows transfer items T1–T9) are needed to reproduce legacy numbers. They are not needed for any current result.
- The identities and configurations of the evaluator models (P01–P04) are unknown.
- The verbatim previous reviews are not on the server. They are needed for the confidential resubmission document, not for the numbers.
