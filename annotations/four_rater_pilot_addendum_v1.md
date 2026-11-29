# Four-participant independent pilot: protocol addendum v1 (2026-11-01; PROPOSED, needs PI approval, H6)

This addendum extends `handbook.md` v0.2, `adjudication_protocol.md` v0.2 and `expert_protocol_v0.3_addendum.md`. It does not replace them.
- **Design:** `configs/human_eval_four_rater_pilot_v1.json`.
- **Status:** no participant has been recruited and **no label exists**.
- **Prerequisites:** the HANDOFF §5 prerequisites (H1–H7, D2/D3/D7) are unchanged and all **open**.

## 1. What changes relative to the two-annotator protocol

| Topic | v0.2 / v0.3 | This addendum |
|---|---|---|
| Raters | A1, A2 (≥ 2) | four participants, P01–P04, each on every pilot slide |
| Sample | 161 analysis slides, or the 48-slide pilot (v0.3 §3) | the 48-slide pilot only (`expert_pilot_manifest_v1.csv`), labelled "preliminary pilot (48 slides)" |
| Files | one file per task and annotator | one long-format file per participant (`outputN.csv`), with fixed row IDs shared by all four |
| Task A order | per slide: A, then B, then C | Phase A for **all** slides before any Task B/C row is read (a stricter blind) |
| Task C pairs | `candidate_alignment` after Task A, plus reference items | Stage 1 (in the package): fixed model-item ↔ model-item pairs, identical for all four (§3). Stage 2: model item ↔ adjudicated reference (§6) |
| Task C values | 5 verdicts | the same 5, plus `unsure` (excluded and counted, as for every other field) |
| Agreement | Cohen's κ per field; α where > 2 raters | **primary:** Krippendorff's α (nominal) over the four; **secondary:** κ for the 6 pairs and their mean |
| Adjudication codes | `A1_correct`, `A2_correct`, `both_wrong`, `ambiguous_guideline`, `unresolved` | automatic `unanimous`; otherwise `majority_upheld`, `minority_upheld`, `none_correct`, `ambiguous_guideline`, `unresolved` |
| Time logging, declarations | `seconds_spent` per row | none (removed 2026-11-12: the instructions describe only how to evaluate) |

Everything else is unchanged: the definitions, evidence rules, unsure handling, the sealed model key, metrics and reporting rules.

## 2. Packages and the content gate

Each participant receives `SlideChain_Evaluation_P0N.zip`, which contains `instruction.md` and `outputN.csv`.
- **Template-only packages** (built now): every content column is blank and `content_status = withheld_pending_permission`. No slide image, transcript, item text, category or pair text is included. The build screens each package (`results/human_eval/four_rater_pilot_v1/packages.json`):
  - transcript 12-word windows over all 1,117 transcripts;
  - every pooled item string of ≥ 3 words;
  - secret patterns;
  - content cells.
- **Released copies:** `scripts/build_human_eval_packages.py --fill-content` fills the content into the **same row IDs**. It writes them to `annotations/four_rater_pilot_v1/released/` (gitignored). It refuses to run unless `annotations/oversight/content_release_authorization.json` names evidence files for D2, D3, D7 and H3, with who confirmed each and when, and records the PI's approval. A blank template is provided in `annotations/oversight/content_release_authorization.TEMPLATE.json`.
- **Released packets** (`--release-zip-dir`): `instruction.md`, the filled `outputN.csv`, and `materials/` with the 48 slide images and transcripts (hash-checked against the frozen primary records) and an offline viewer. The build needs the complete authorization file, or a recorded instruction of the study author that states the evidence is not on file.
- **2026-11-12:** the released packets were built on the author's instruction (`annotations/oversight/author_release_instruction_2026-11-12.json`). D2, D3, D7 and H3 remain without evidence on file; reports must not describe the materials as cleared.

## 3. Rows (identical for all four participants)

| Row type | Count | Source |
|---|---|---|
| `A_concept` / `A_relation` | 720 / 480 | 15 + 10 empty slots per slide |
| `B_concept` / `B_triple` | 1,055 / 1,056 | `annotations/sheets/*` rows for the pilot slides (model-blind, seeded order, unchanged item IDs) |
| `C_concept_pair` / `C_triple_pair` | 216 / 431 | `scripts/build_human_eval_pairs.py` (below) |

**Stage-1 Task C pairs.** Within each slide and task, every pair of distinct pooled items is scored by the predeclared proposers:
- **Lexical:** M1 and M2 (`configs/lexical_matching_sensitivity_v1.json`).
- **Embedding:** the pinned all-mpnet-base-v2 rules at the reference τ 0.85 (`configs/embedding_matching_sensitivity_v1.json`). For concepts this is the concept rule. For triples it is `T_pred_strict`, `T_emb_so` and `T_emb_full`.

Pair selection:
- **Proposed stratum** (any proposer admits the pair): all pairs, or a simple random sample (SRSWOR) of 10 per slide and task.
- **Control stratum** (no proposer admits the pair): an SRSWOR of 2 per slide and task.
- **Recorded:** inclusion probabilities, proposers and similarities go to `annotations/sealed/pair_source_key_v1.json` (gitignored; sealed until adjudication).

Proposed pairs: concepts 120 of 133, triples 335 of 498. Control pairs: 96 + 96.

**Uses of the controls:**
- they estimate how many equivalent pairs the matchers miss (matcher recall, with 1/π weights);
- they keep "a pair was shown" from implying "the pair is similar".

## 4. Validation of returned files

`scripts/validate_human_eval_returns.py` checks:
- the exact file name and the participant ID;
- the header;
- the row-ID set against `row_manifest.csv` (reordering is tolerated, because rows are matched by ID);
- value domains and the editable columns of each row type;
- the Task A all-or-nothing rule and `other` notes;
- slide-log formats;
- categories within the proposed set (released copies);
- completeness;
- identical row-ID sets across all files.

Changed fixed or content cells are ignored, because the template is authoritative. Identical Task B/C judgements in two files are flagged for coordinator review.

**Correction rule:** the coordinator may ask a participant to fix **format** errors only, never a judgement.

## 5. Agreement and adjudication workflow (`scripts/human_eval_four_rater.py`)

1. **`receive`:** requires four complete, valid files. Copies them read-only to `annotations/received/four_rater_pilot_v1/` (gitignored) and appends their SHA-256 to `annotations/received/MANIFEST.tsv`. Runs once.
2. **`agreement`:** runs **before** adjudication, and refuses to run once final labels exist. Writes `results/human_eval/four_rater_pilot_v1/agreement.json` (content-free):
   - per-field α with a lecture-cluster bootstrap 95 % CI (B = 10,000);
   - the six pairwise κ and their mean;
   - unsure and blank counts per participant;
   - α on `concept_positive`, `triple_positive` and Task C "equivalent vs not";
   - Task A inventory sizes and exact-string inventory overlap (a lower bound).

   The α implementation is cross-checked against `annotation_analysis.krippendorff_alpha_nominal` on every call.
3. **`adjudication-sheet`:** fields where all four gave the same non-unsure label are final (`unanimous`). Every other field goes to the adjudicator:
   - the four labels appear under rater letters R1–R4, shuffled per row;
   - no participant or model identity is shown;
   - the letter key stays with the coordinator.

   A reference-union sheet lists every Task A item with per-slide shuffled letters. The adjudicator assigns `ref_group` (equivalent items share a group) and `keep`.
4. **`merge`:** checks the codes:
   - `majority_upheld` needs the strict plurality label;
   - `minority_upheld` needs a participant's non-plurality label;
   - `none_correct` needs a label no participant gave;
   - `unresolved` has no final label.

   It then writes `final_labels.csv` and `reference_inventory_adjudicated.csv`, the input format of `annotation_analysis`, to `annotations/four_rater_pilot_v1/work/` (gitignored), and a content-free summary.

## 6. After merge (not yet automated; needs a PI decision on who judges)

1. **Stage-2 equivalence:** pairs of a model item and an adjudicated reference item on the same slide, proposed with `metrics.candidate_alignment`, plus every reference item without a candidate. They are judged independently by the four participants or by the adjudicator, and the choice is recorded before judging. Stage 2 is what yields **validated recall**. Exact recall needs no Stage 2.
2. **Unseal** `annotations/sealed/item_model_key.json` and compute per-model metrics (`adjudication_protocol.md` §6) with lecture-cluster CIs. Design-weighted (Hájek, `expert_pilot_manifest_v1.csv` π) estimates are secondary.
3. **Matcher validation:** unseal `pair_source_key_v1.json` and report each proposer's precision against adjudicated `equivalent` verdicts, and the recall estimated from the control stratum. The predeclared embedding results are labelled "automatic proximity, not verified equivalence" until this is done.

## 7. Not claimed

No participant, permission, determination, label or result exists. The template packages are not evidence of human evaluation.
