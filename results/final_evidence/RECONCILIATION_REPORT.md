# Reconciliation report: recomputed values vs previous checkpoints

**How each value was checked:**
- Every row below was recomputed in this package from the records named in `00_EVIDENCE_LINEAGE.csv`.
- The recomputation used code written for this package (`scripts/`), which does not import the repository's analysis modules.
- It was then compared with the preserved pipeline output and the checkpoint given in the 2026-11-28 directive.

**Status codes:** see `README.md`. Full precision is in `MASTER_RESULTS.csv`.

**Bootstrap labels:**
- "replica" is the frozen bootstrap protocol re-implemented: `random.Random(20261028)` over sorted lecture keys, B = 10,000 (modality: 2,000).
- "numpy" is an independent stream.

## 1. Generation and parsing

| Quantity | Checkpoint | Recomputed | Status |
|---|---:|---:|---|
| Lectures / slides | 23 / 1,117 | 23 / 1,117. Every image and transcript hash in all 8,936 records matches the course files | RAW-RECOMPUTED |
| Attempts | 8,936 | 8,936 (4 × 2 × 1,117; 0 duplicates; 0 with attempt > 1; 0 files outside the frozen manifest) | RAW-RECOMPUTED |
| Eligible (schema-valid) | 8,466 | 8,466 = 8,346 non-empty + 120 valid empty | RAW-RECOMPUTED |
| Truncated / invalid JSON | 418 / 52 | 418 / 52; schema-invalid 0, empty 0, harness error 0. 8,466 + 418 + 52 = 8,936 | RAW-RECOMPUTED |
| Status agreement with the stored parser-v2.1 | — | 8,936 / 8,936. The independent parser is written from spec §2b | RAW-RECOMPUTED |
| Qwen2-VL concepts: failure vs truncation | 22.9 % vs 22.0 % | 256/1,117 = 22.92 % failure (246 truncated + 10 invalid JSON); truncation 246/1,117 = 22.02 % | RAW-RECOMPUTED |
| Truncation-rescue pilot (4,096 tokens) | — | 23 of 24 selected records still capped; 1 recovered (Qwen3-VL concepts). Separate pilot | AGGREGATE-VERIFIED |

**Definitions:**
- Categories are mutually exclusive.
- `truncated` = the token limit was reached without EOS and the JSON is incomplete.
- No record hit the limit with valid JSON.

## 2. Semantic variability (exact match, metric spec v1.0)

| Quantity | Checkpoint | Recomputed (replica 95 % CI) | Status |
|---|---|---|---|
| Concepts, complete case, slide-macro | 0.701 [0.691, 0.711], n = 784 | 0.70127 [0.69135, 0.71096], n = 784 (numpy [0.6917, 0.7109]) | RAW-RECOMPUTED (all 1,117 slide values identical to the pipeline) |
| Triples, complete case | 0.957 [0.950, 0.964], n = 1,023 | 0.95701 [0.94978, 0.96375], n = 1,023 | RAW-RECOMPUTED |
| Concepts, ≥ 2 eligible models ("all-eligible") | 0.697 | 0.69745 [0.68807, 0.70682], n = 1,114 | RAW-RECOMPUTED |
| Triples, ≥ 2 eligible | 0.957 | 0.95717 [0.94960, 0.96411], n = 1,117 | RAW-RECOMPUTED |
| Pair-weighted (pooled pairs) | — | concepts 0.69947 (5,622 pairs); triples 0.95708 (6,418) | RAW-RECOMPUTED |
| Lecture-macro (23 lecture means) | — | concepts 0.7016 (between-lecture SD 0.025); triples 0.9567 (SD 0.017) | RAW-RECOMPUTED (new) |
| Predicate-agnostic (s, o) | 0.931 | 0.93148 [0.92207, 0.94022] | RAW-RECOMPUTED |
| Category disagreement for term-matched concepts | 0.316 | 0.31622 [0.27876, 0.35703]; 7,956 / 25,160 | RAW-RECOMPUTED |
| Union-relative lexical omission (InternVL3 baseline, macro) | — | concepts 0.4803 [0.4687, 0.4923], n = 1,116; triples 0.7108 [0.7020, 0.7197], n = 1,117 | RAW-RECOMPUTED |
| Six pairwise means (pair-available n = 795–1,116) | — | all 12 (2 tasks × 6) identical to the pipeline; see `semantic_pairwise_model_matrix.csv` | RAW-RECOMPUTED |

## 3. Matching sensitivity (complete case)

| Matcher | Checkpoint concepts / triples | Recomputed concepts / triples | Status |
|---|---|---|---|
| Exact | 0.701 / 0.957 | 0.7013 / 0.9570 | RAW-RECOMPUTED |
| Token normalisation (M1) | 0.692 / 0.953 | 0.6924 / 0.9529 | RAW-RECOMPUTED |
| Char-trigram Dice 0.8 (M2; greedy one-to-one; triples need s, p and o each ≥ 0.8) | 0.673 / 0.949 | 0.6731 / 0.9490 | RAW-RECOMPUTED |
| MPNet τ 0.85 (concepts: E_concept; triples: T_pred_strict, i.e. direction + canonical predicate + polarity guards) | 0.670 / 0.947 | 0.6699 [0.6601, 0.6799] / 0.9466 [0.9391, 0.9539] | RAW-RECOMPUTED |
| BGE τ 0.85 (same guards) | 0.625 / 0.935 | 0.6253 [0.6156, 0.6346] / 0.9348 [0.9270, 0.9424] | RAW-RECOMPUTED |

**Other matching checks:**
- All 86 predeclared settings reproduce the preserved values to within 1e-9: 2 tasks × 3 lexical methods, plus 2 models × 5 methods × 8 τ.
- The embedding cache was spot-checked against fresh CPU encodings of 800 texts: minimum cosine 0.9999998.
- All 60 synthetic probes reproduce.
- T_pred_strict rejects 24/24 negation, antonym and direction-swap probes at τ 0.85. Across the whole τ grid it rejects 23/24: BGE admits one direction swap at τ 0.60.
- The unguarded whole-triple embedding admits all 24 probes at τ ≥ 0.85.

## 4. Modality ablation (pre-registered; 161 selected slides; 3 models)

| Quantity | Checkpoint | Recomputed | Status |
|---|---|---|---|
| Attempts | 3,864 | 3,864 (161 × 3 × 4 × 2); 0 parser disagreements; 0 condition-label mismatches | RAW-RECOMPUTED |
| Validity, density, within-model, cross-model and transcript-vs-blank tables | preserved v1 / v1_posthoc | every row identical (points and B = 2,000 CIs) | RAW-RECOMPUTED |
| Sensitivity grid | 22 of 26 units, 4 InternVL3 deferred | 22 complete. Not complete: InternVL3 at `sample_T07_seed1/2/3` and `prompt_v1_1p/core` | AGGREGATE-VERIFIED |

## 5. Four AI-generated assessment outputs

| Field | Checkpoint α [CI] | Recomputed α [replica CI] | Status |
|---|---|---|---|
| Concept correctness | 0.183 [0.097, 0.250] | 0.1835 [0.0971, 0.2501] | RAW-RECOMPUTED |
| Triple relation support | 0.752 [0.723, 0.782] | 0.7517 [0.7229, 0.7817] | RAW-RECOMPUTED |
| Concept-pair equivalence | 0.761 [0.713, 0.806] | 0.7612 [0.7125, 0.8058] | RAW-RECOMPUTED |
| Triple-pair equivalence | 0.571 [0.499, 0.631] | 0.5707 [0.4989, 0.6315] | RAW-RECOMPUTED |
| All 16 fields (12 recorded + 4 derived) | `agreement.json` | identical α and CIs. The supplied analysis has the same 11 α values but slightly different CIs (§ discrepancies) | RAW-RECOMPUTED |

## 6. Provenance, security, performance, gas

| Quantity | Checkpoint | Recomputed | Status |
|---|---|---|---|
| Versions: Initial / Correction / Revision / total | 4,468 / 4,358 / 276 / 9,102 | same. Subjects with 1 / 2 / 3 versions: 104 / 4,094 / 270 (weighted sum 9,102) | RAW-RECOMPUTED |
| Ledger integrity | — | 0 failures; 9,102 own-keccak keys = keys read back from contract storage | RAW-RECOMPUTED |
| Code-file commitments | 4,358 / 110 | 4,358 covered (4,248 pre-dispatch logged + 110 clean tree); 110 not established | RAW-RECOMPUTED |
| K0 / K1 detected or prevented: B1 · B2 · B3 · B4 · B5 | 1/9 · 4/9 · 4/9 · 7/9 · 6/9 | same, recounted from 55 cells. Identical in all 5 preserved harness runs | PIPELINE-REPRODUCED |
| B4 = B5 | 10 of 11 | 10 of 11. A5 (insider in-place rewrite): B4 prevented at K0 and K1; B5 not detected at K0, detected at K1 | PIPELINE-REPRODUCED |
| B4 throughput | 714.6 ± 4.8 /s | 714.63, SD 4.79 (t95 708.7–720.6) | RAW-RECOMPUTED |
| B5 throughput | 386.1 ± 0.9 /s | 386.08, SD 0.87 | RAW-RECOMPUTED |
| Time to last confirmation, B4 / B5 | 12.74 ± 0.09 / 23.58 ± 0.05 s | 12.737 (SD 0.085) / 23.575 (SD 0.053) | RAW-RECOMPUTED |
| Full verification, B4 / B5 | 54.87 ± 0.72 / 3.38 ± 0.03 s | 54.870 (SD 0.720) / 3.383 (SD 0.026) | RAW-RECOMPUTED |
| B4 verification inside JSON-RPC | 49.42 s | 49.417 s (SD 0.680); 90.1 % of verification; 31,621 calls, of which 31,609 are contract reads | RAW-RECOMPUTED |
| "±" | unclear | sample SD (n − 1) over 5 fresh-process trials | RAW-RECOMPUTED |
| Gas, full history | 2,301,655,416 | 2,301,655,416, summed over 184 per-transaction receipts of a fresh replay. Equals all 5 trials and the history report. Deployment adds 1,048,377 | RAW-RECOMPUTED |
| Gas per version (batches of 50) | — | 252,873.6 mean: v1 239,604.7; v2 265,663.9; v3 265,719.5 | RAW-RECOMPUTED |
| Fee projection at 1 / 30 gwei, $3,000/ETH | ≈ $6,905 / ≈ $207,149 | $6,904.97 / $207,148.99 (projection; no fee paid) | RAW-RECOMPUTED |

**Disagreements requiring an authority decision: none.** No recomputed value contradicts a checkpoint. The methodological differences and superseded legacy values are listed in `DISCREPANCY_REPORT.md`.
