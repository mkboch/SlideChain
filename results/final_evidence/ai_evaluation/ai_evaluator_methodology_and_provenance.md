# Four AI-generated semantic-assessment outputs: methodology and provenance

## What these outputs are

**Four AI-generated semantic-assessment outputs (P01–P04), reviewed by two researchers (Md Motaleb Hossen Manik and Md Zabirul Islam).**

They are **not**:
- human-expert annotations;
- an independent expert panel;
- a gold standard;
- adjudicated accuracy.

Researcher review does not turn them into independent medical-expert ground truth.

| Item | Record |
|---|---|
| Evaluator model identities | **UNKNOWN.** Not recorded anywhere on the server |
| Evaluator configurations, prompts, sampling settings, dates of generation | **UNKNOWN.** Not recorded |
| Packets given to the evaluators | 4 packets built by `scripts/build_human_eval_packages.py` on 2026-11-12 (the same 48 slides and items for P01–P04). The instruction file described the tasks and output format only |
| Returned files | `annotations/received/four_rater_pilot_v1/output{1..4}.csv`, received 2026-11-13. Files are read-only, gitignored and never packaged |
| SHA-256 | output1 `63a3fa6d…62bed9` · output2 `d6ba9494…a78c8` · output3 `d2894a93…07900f86` · output4 `9a583f37…b367777c` (all four verified again here) |
| Content-free signs consistent with automated generation | 0 `unsure` labels in 44,812 field judgements; notes are repeated templates (P04: one note 29 times; P01: one note 5 times; P03: 11 distinct notes over 25 rows) |

## What a file contains

Each file has **3,958 rows**, and the four files are aligned by `row_id`. In all four, the fixed and content cells are identical.

| Row type | Rows | What a row is |
|---|---:|---|
| `A_concept` | 720 | **Reference slot** (15 per slide × 48 slides). The evaluator writes the concepts it thinks the slide teaches. These are not judgements of model output, and slots may be blank |
| `A_relation` | 480 | Reference slot for relations (10 per slide) |
| `B_concept` | 1,055 | Judgement of one model-extracted concept, in 4 fields: `categories_correct`, `relevance`, `correct`, `support` |
| `B_triple` | 1,056 | Judgement of one model-extracted triple, in 6 fields: `subject_ok`, `object_ok`, `predicate_ok`, `direction_ok`, `relation`, `support` |
| `C_concept_pair` | 216 | Equivalence verdict for a concept pair (mixed proposed-match and control strata; sealed key) |
| `C_triple_pair` | 431 | Equivalence verdict for a triple pair |

**Sample:**
- 48 slides from 21 lectures, drawn as a stratified second phase from the 161-slide annotation sample (`annotations/expert_pilot_manifest_v1.csv`).
- The sample is **not** representative of the course without design weights.

## Statistics (`scripts/s05_ai_evaluation.py`)

**Krippendorff's α (nominal):**
- Implemented from the values-by-units formula: α = 1 − (n − 1)·Σ_u Σ_{c≠k} n_uc·n_uk/(m_u − 1) / Σ_{c≠k} n_c·n_k.
- This is independent of the repository's coincidence-matrix code. Both give identical α for all 16 fields.
- `unsure` and blank labels are excluded and counted; there are none in these files.

**Confidence intervals:**
- Lecture-cluster percentile bootstrap: B = 10,000, seed 20261028, 21 lecture clusters.
- The protocol-replica stream reproduces the repository's CIs exactly.
- A second, independent stream (NumPy PCG64) gives intervals within about 0.01.

**Other statistics:**
- Cohen's κ for all 6 pairs and their mean, and Fleiss' κ.
- Four-way unanimity among items labelled by all four outputs.
- Strict majority: at least 3 of 4 outputs give the same label.

**Derived fields** (exactly as in the original analysis):
- `concept_positive`: `correct` is yes, `relevance` is key or peripheral, and `support` is transcript, image or both.
- `triple_positive`: all four `*_ok` fields are yes and `relation` is supported.
- `equivalent_vs_not`: whether the Task C verdict is `equivalent`.

**The supplied (externally produced) analysis:**
- Its α point estimates are identical for the 11 fields it reports.
- Its CIs differ slightly, e.g. concept `correct` [0.096, 0.257] vs [0.097, 0.250] here, because it used a different bootstrap (seed and design not recorded). The repository's protocol CIs are the ones reported.

## Why high unanimity can coexist with low α

`B_concept.correct`:
- Unanimity is 84.3 %.
- Mean pairwise percent agreement is about 0.92.
- Yet α = 0.183.

The reason is prevalence. Each output labels 91–99 % of concepts `yes`, so the expected agreement under the marginal distribution is already very high, and α measures agreement **beyond** that expectation. The handful of `no` labels rarely coincide across outputs, so chance-corrected agreement is low.

The same effect explains several triple fields:
- `subject_ok`: 92 % unanimity, α 0.33.
- `direction_ok`: 90 % unanimity, α 0.29.

These values describe **agreement among AI outputs**. They say nothing about whether the model extractions are correct.

## Not computed, and why

No precision, recall or F1, correctness rate, hallucination rate, grounding accuracy or "expert-validated" equivalence rate is computed. These would need a genuinely independent reference standard, and none exists.

Strict-majority counts, such as 1,005 of 1,055 concepts with a majority `yes`, are **majority labels of four AI outputs**, not accuracy.

The Task A reference inventories are reported only as:
- sizes (P01–P04: 444 / 452 / 421 / 484 concepts; 207 / 186 / 183 / 211 relations);
- exact-string Dice overlap between pairs of outputs (0.43–0.46).

That overlap is a lower bound on inventory agreement, not recall.

## Wording for the manuscript

Use: "four AI-generated semantic-assessment outputs reviewed by two researchers".

Report:
- α with lecture-cluster CIs;
- κ;
- label distributions;
- denominators;
- the 48-slide, 21-lecture pilot scope.

IEEE requires AI-generated content to be disclosed in the acknowledgments, naming the system(s) used. The systems are not recorded here, so the authors must supply them.

Several repository documents still describe a "four-participant (human) evaluation", for example:
- `docs/FOUR_RATER_PILOT_RESULTS.md`;
- `docs/MANUSCRIPT_EVIDENCE_TRACEABILITY.md` §3;
- `docs/IEEE_TMM_SUBMISSION_CHECKLIST.md` S2–S4.

They were written before the AI origin was confirmed (2026-11-28) and are **superseded on this point** by this document. This task did not edit them.
