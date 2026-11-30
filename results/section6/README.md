# Section VI evidence: auditable semantic change

These files support Section VI of "SlideChain: Auditable Semantic Change in Multimodal Lecture Artifacts".

**What is in this directory:** privacy-safe aggregates only, that is counts, distances, digests, identifiers and trace and verifier summaries.

**What is not here:** slide images, transcripts, raw generations, model-output text or evaluator rows. The records and item sets behind these files are restricted course-derived material and are not redistributed (`RELEASE_MANIFEST.md`).

**Terms:**
- **R-base** is the primary production configuration.
- **R-low** is the pre-registered low image budget, recorded in the records and raw files as condition `B2_low`. Its settings: InternVL3 `max_num` 1; Qwen2-VL `max_pixels` 250,880; Qwen3-VL `longest_edge` 262,144; LLaVA-OV base 384² with `anyres_max_1`.
- An R-low **Revision** regenerates one slide × model under R-low. Model, prompt, decoding, seed and parser are unchanged.

## File → claim

| Paper claim | File(s) | Key values |
|---|---|---|
| The R-low set: 276 Revisions = 69 slides × 4 models, 23 lectures. Histories: 270 Initial → Correction → Revision and 6 Initial → Revision | `alternative_generation_inventory.csv`, `alternative_generation_coverage.json` | 276 rows; all re-hash and match the on-chain read-back; every Revision is the head |
| On-chain, only `codeDigest` changes between Initial and Revision. Inputs, model and prompt digests are identical | `alternative_generation_inventory.csv`, `context_change_classification.csv` | 276/276. The only session difference is the code commit. The budget is declared in the record's `derivation` block, which `recordHash` binds |
| Control: an R-base replay reproduces the original answers | `alternative_generation_inventory.csv` (`replay_control_reproduces_initial_answers`) | 276/276 byte-identical |
| Per-model image tokens, R-base vs R-low | `image_tokens_by_model.csv` (per subject: `image_tokens_initial`, `image_tokens_revision` in the inventory) | Mean, R-base → R-low: InternVL3 2,348.5 → 256.0; Qwen2-VL 1,182.4 → 299.0; Qwen3-VL 870.4 → 251.2; LLaVA-OV 5,913.0 → 1,156.3. The non-image tokens are unchanged for every subject |
| R-low changes the semantic output | `alternative_generation_semantic_differences.csv`, `alternative_generation_model_lecture_summary.csv` | 260/276 semantic change (271/276 answer bytes). Concepts: mean exact Jaccard distance 0.363 (median 0.353, n = 227); 585 added, 649 removed, 1,657 unchanged. Triples: 0.632 (median 0.750, n = 264); 959 added, 941 removed, 647 unchanged |
| Triple-level structure of the change | same, `triples_*` columns | Predicate-set changes on a shared (subject, object): 85. Direction reversals: 13. Polarity changes: 0 |
| The changes are mostly not paraphrases | `alternative_generation_guarded_summary.json`; `*_guarded_{mpnet,bge}_*` columns | Guarded matching at τ 0.85: concepts 0.328 (MPNet) / 0.297 (BGE); triples 0.606 / 0.580 |
| The 822-version replay: the version history of these subjects in a fresh registry | `alternative_generation_summary.json` | 276 subjects, 822 versions, checkpoints at blocks 7/13/19. Honest verifier: ok, complete, 0 findings. Withheld record → `content_missing`; substituted record → `record_hash_mismatch` |
| 546 trace checks (T1–T6) | `version_trace_experiment.csv`, `trace_merge_summary.json` | 546/546 succeed. The 270 Initial → Correction pairs show no semantic change; 260 of the 276 Initial → Revision pairs show change. JS and Python agree on all 546 |
| Retrospective modality registrations: 483 subjects × 4 conditions, current and condition-aware commitments | `modality_version_trace_summary.csv`, `modality_version_trace_experiment.csv`, `modality_{current,extended}_summary.json` | 2 × 1,932 versions; 2,898/2,898 traces succeed; JS and Python agree on all |
| What current commitments reveal | `modality_version_trace_summary.csv` (variant `current`) | `inputsDigest` never changes. 966 condition changes are visible through `promptDigest` (image-only and transcript-only). 322 blank-image changes are visible only through `codeDigest`. 161 are not visible on-chain (blank image, all LLaVA-OV) |
| The condition-aware effective-input commitment makes every condition change visible | `modality_version_trace_summary.csv` (variant `extended`) | `inputsDigest` changes in 1,449/1,449 |
| Multi-writer concurrent append | `multiwriter_results.json` | 11/11. Two authorised writers on the same parent in the same block: one succeeds and the other reverts `StaleParent`, so there is no fork. Unauthorised, revoked and non-owner calls are rejected. Batches are atomic. A registrar added by the operator is flagged only by a verifier-held trusted list |
| Figure data (semantic change, example history, modality visibility) | `BRIDGE_FIGURE_DATA.csv` | The example subject (L3 S38 InternVL3) was selected by a fixed rule: the median concept distance among Revisions where both tasks are eligible |
| All of the above are consistent | `validation_results.json` | 29/29 checks (`scripts/section6/s6_validate.py`) |

## Definitions

- **Exact distance.** Jaccard distance between the normalised item sets of version 1 and version k, as in `docs/04_metrics_spec.md`. Concepts are normalised terms. Triples are (normalised subject, normalised predicate, normalised object).
- **Eligibility.** A comparison is "both eligible" when both versions parsed as `ok_nonempty` or `ok_empty`.
- **Guarded distance.** Matching rules of `configs/embedding_matching_sensitivity_v1.json` at τ 0.85:
  - concepts use `E_concept`;
  - triples use `T_pred_strict`: subject and object cosine ≥ τ, the same canonical predicate, and the same polarity.
- **Predicate change on a shared (s, o).** For each (subject, object) present in both versions, the sets of canonical predicates of the triples with that (s, o) differ.
  - This set-based definition makes the count independent of set iteration order.
  - An earlier run of this analysis (not in this repository) compared one arbitrarily chosen triple per (s, o) and gave 74. That value depended on Python's per-process hash seed.
- **Visible on-chain.** At least one of the four committed digests differs between version 1 and version k.
- **Retrospective registration.** The modality outputs were generated on 2026-10-31 and registered in 2026-11 in a fresh, isolated test registry. Their version order is a registration order, not a supersession. The original 9,102-version history was not modified.

## Scope

- **What the traces show.** *That* the committed context changed, and *which* statements changed.
- **What they do not establish.** *Why* the semantics changed: attribution to the image budget rests on the controlled replay comparison. Nor whether either version is correct: no correctness labels are used.
- **The registered history.** It uses the current commitments. The condition-aware effective-input commitment is a proposed record-builder variant (`src/slidechain_rev/effective_input.py`), used here only for the "extended" modality records. The contract is unchanged, and its runtime code hash is still `0x301fa8ef…6669b83`.
- **Chains and accounts.** All chains are local, in-process Hardhat EDR instances. All accounts are controlled by one operator.

## Reproducing

**From this directory alone, without restricted data:**

```bash
python3 scripts/section6/s6_validate.py               # 29 checks over the files here
(cd chain && npx hardhat test nodejs test/multiwriter.test.js)
python3 -m pytest tests/test_effective_input.py
```

**From the restricted research data.**

Set:
- `SLIDECHAIN_ROOT` to the research data root (raw generations and canonical records);
- `SLIDECHAIN_WORK` to a private work directory holding `gas_ledger/onchain_versions.csv` (written by `analysis/independent_recalculation/s06a_gas_ledger_trial.mjs`).

Outputs go to `results/section6/`; private records and item sets go to `$SLIDECHAIN_WORK/section6/`.

```bash
python scripts/section6/s6_alternative_generations.py               # inventory, differences, image tokens
HF_HUB_OFFLINE=1 python scripts/section6/s6_guarded_semantic_differences.py   # embedding environment (requirements/embedding.txt)
python scripts/section6/s6_build_modality_records.py                # current + extended modality records
cd chain
TRACE_MANIFEST=$SLIDECHAIN_ROOT/results/provenance_v2/histories/manifest.tsv TRACE_BASE=$SLIDECHAIN_ROOT \
  TRACE_SUBJECTS=$SLIDECHAIN_WORK/section6/alt_subjects.txt TRACE_OUT=$SLIDECHAIN_WORK/section6/traces \
  TRACE_LABEL=alternative_generation npx hardhat run section6/version_trace.js
for v in current extended; do
  TRACE_MANIFEST=$SLIDECHAIN_WORK/section6/modality_manifest_$v.tsv TRACE_BASE=$SLIDECHAIN_WORK/section6 \
    TRACE_OUT=$SLIDECHAIN_WORK/section6/traces TRACE_LABEL=modality_$v npx hardhat run section6/version_trace.js
done
cd ..
python scripts/section6/s6_merge_traces.py                          # merge, cross-check, summaries, figure data
(cd chain && SLIDECHAIN_MW_OUT=../results/section6 npx hardhat test nodejs test/multiwriter.test.js)
python scripts/section6/s6_validate.py
```

**What a rerun reproduces.** These scripts were run on the research server, and their outputs were compared with an earlier run of the same analysis:
- **Matched byte for byte:** the trace, modality, merge and figure files, the record hashes and digests of all 3,864 modality records, and the guarded summary.
- **Differences:** the corrected predicate-change count and the added image-token columns.
- **Hash seeds:** two runs of `s6_alternative_generations.py` with different hash seeds gave identical files.
- **Between runs:** only `generated_utc` in the JSON summaries changes. The chains, registration order and keys are deterministic, so the checkpoint blocks repeat.
