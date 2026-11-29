# Independent recalculation (evidence package scripts)

These scripts recompute every number reported for SlideChain from the primary records. They were written separately from the analysis package: they do not import `src/slidechain_rev` or `scripts/`, and they implement the metric specification (`docs/04_metrics_spec.md`) directly. Each result is compared with the preserved pipeline output.

Their outputs are in `results/final_evidence/`. That directory holds 197 master results, the 18 validation checks (all pass), the reconciliation report and the discrepancy report.

| Script | Part |
|---|---|
| `common.py` | Shared code: norm-v1, Jaccard distance, two lecture-cluster bootstraps (a protocol replica and an independent NumPy stream), the master-results registry |
| `s01_generation.py` | Independent re-parse of all 8,936 generation records; validity statistics; course-material hash checks |
| `s02_semantic.py` | Pairwise Jaccard distances; complete-case, all-eligible, pair-weighted and lecture-macro aggregates; heatmaps; union-relative omission |
| `s03_matching.py`, `s03b_embedding_probes.py` | Lexical and embedding matchers over 86 settings; guard probes; embedding-cache spot check (CPU) |
| `s04_modality.py` | Modality ablation (3,864 records) |
| `s05_ai_evaluation.py` | Krippendorff's α (values-by-units form), κ, unanimity, majorities, for the four AI-generated outputs |
| `s06a_gas_ledger_trial.mjs`, `s06_provenance.py` | Replay of the 9,102-version history on a fresh in-process chain; keys recomputed with own keccak and compared with contract storage; ledger checks |
| `s07_security.py` | Five-backend × 11-attack matrix, recounted and compared across preserved harness runs |
| `s08_performance_gas.py` | Matched trials from raw JSON; per-transaction gas; fee projections |
| `s09_figure_inventory.py`, `s10_assemble_validate.py`, `s11_package.py` | Figure inventory, master table and validation suite, packaging screens |

**Inputs.**
- Almost every script reads restricted records that are not distributed: the raw generations, the canonical history records, the evaluator files and the course material.
- Set `SLIDECHAIN_ROOT` to a research checkout that contains them, and `SLIDECHAIN_DATA_ROOT` to the course material. See `.env.example`.
- `s07` and `s08` (once its gas ledger exists) can run from the included aggregates and raw trial files.

**Verification of this copy.** On 2026-11-29 the scripts in this directory were rerun on the research server against the original records. They reproduced 91 of the 92 published output tables byte-for-byte. The 92nd differs only in a host-name string that was generalised for the release.
