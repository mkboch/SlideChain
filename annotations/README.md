# Assessment and sampling materials

## What the assessment actually is

The semantic assessment reported for SlideChain consists of **four AI-generated semantic-assessment outputs (P01–P04), reviewed by two researchers** (Md Motaleb Hossen Manik and Md Zabirul Islam).
- It is not a human-expert annotation.
- It is not a gold standard.
- It is not adjudicated accuracy.

The evaluator models and their configurations were not recorded.

**Results** (agreement and label distributions only): `results/final_evidence/ai_evaluation/` and `results/human_eval/four_rater_pilot_v1/agreement.json`.

## Files in this directory

| File | Content |
|---|---|
| `sampling_manifest_FINAL.csv`, `sampling_spec.md` | The 161-slide input-stratified sample (lecture, slide, content type, dispersion stratum, inclusion probability). It is used by the modality ablation. **The sample is not representative**: it over-weights high-dispersion and high-failure strata |
| `expert_pilot_manifest_v1.csv`, `expert_pilot_audit_v1.json` | The 48-slide second-phase sample (21 lectures) given to the four AI evaluators |
| `four_rater_pilot_v1/instruction_template.md` | The task and label definitions given to the evaluators |
| `four_rater_pilot_v1/row_manifest.csv`, `pair_manifest.csv` | Content-free row and pair layout: 3,958 rows; 647 pairs from the proposed and control strata. **Item text is withheld** |
| `handbook.md`, `templates/`, `schema/` | Label vocabulary and blank templates. They were written for a planned expert study that was not run. No labels are included |
| `four_rater_pilot_addendum_v1.md` | The design of the four-output pilot |

**Withheld:**
- The four evaluator output files. Their SHA-256 hashes are in `results/human_eval/four_rater_pilot_v1/incoming_sha256_at_receipt.txt`.
- The released packets with slide images and transcripts.
- The sealed pair-source key.

These are withheld because they contain restricted lecture content.
