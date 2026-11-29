# SlideChain expert annotation handbook (v0.2, 2026-10-31; draft for review by the PI and institutional oversight)

**Status: READY FOR HUMAN ANNOTATION — NOT STARTED.**
- No annotations exist.
- Nothing in this repository is, or may be reported as, expert or human-validated data until completed annotation files with annotator IDs and dates are present.
- The file `/scratch/manikm/ground_truth_human_reference.*` is TinyLlama-generated and **must not** be used as a reference.

**v0.2 changes, made before any annotation:**
- Concept rows are unique terms pooled across models, with a multi-category judgement.
- A triple direction field is added.
- Explicit rules cover synonyms, granularity, image evidence and hallucination (§5).
- The time guidance is updated to the measured workload (§8).
- The schema is `annotation-schema-v0.2`.

## 1. Purpose

For a sample of lecture slides, the study measures:
- **(a)** whether model-extracted concepts and triples are relevant, correct and supported by the slide image and/or transcript;
- **(b)** what an expert-built reference inventory contains, so that precision, recall and F1 can be computed;
- **(c)** which differently worded items are semantically equivalent, giving validated semantic agreement rather than string matching.

## 2. Who annotates

- **Annotators (≥ 2):**
  - **Expertise:** demonstrable expertise in medical imaging, for example graduate students who have passed this course or an equivalent one, postdocs, or instructors.
  - **Independence:** not authors of the model outputs. If feasible, not SlideChain paper authors. Any author who annotates is disclosed in the paper.
  - **Conflict of interest:** not the lecturer whose slides are annotated. The lecturer may serve as a consultant on factual questions recorded in `notes`, but never as a rater.
  - **Training:** the calibration batch (10 slides, §6) before the main batch.
- **Adjudicator (1):** a senior domain expert who resolves disagreements and does not annotate the same slides first.
- **Coordinator:** a project member who distributes sheets, records hashes on receipt and never edits labels.

## 3. Materials shown

For each slide, the annotator sees:
- the slide image at full resolution;
- the transcript;
- the slide's position (lecture, slide number).

**What is hidden:**
- Model names, model evidence quotes and per-model counts are **never shown**.
- Model items are pooled across the four models and deduplicated by normalized string (norm-v1, the frozen metric identity). Each is shown once, in a seeded random order (`scripts/build_annotation_sheets.py`).
- The item → model key is sealed (`annotations/sealed/`) until adjudication is complete.

## 4. Tasks (in this order, per slide)

### Task A — Reference inventory (blind; done BEFORE the slide's model items are opened)

- **Concepts:** write the key concepts a student must understand from this slide, ≤ 15.
- **Relations:** write the key factual relations, ≤ 10, using the predicate set {uses, via, represents, depends_on, measures, produces, reconstructs_with}.
- **Support source:** give `transcript`, `image` or `both` for each item.
- **Unmatched relations:** if a relation matters but fits none of the predicates, record it with predicate `other` and a free-text note. These are counted separately.

### Task B — Item judgements (model items, model-blind; sheets `concept_items.csv`, `triple_items.csv`)

Concepts (one row per unique term):

| Field | Values |
|---|---|
| `relevance` | `key` (central to this slide), `peripheral` (mentioned but not central), `irrelevant` (filler, logistics, wrong) |
| `correct` | `yes` (a real, correctly named technical concept), `no`, `unsure` |
| `categories_correct` | the subset of `categories_proposed` that fits the category definitions in `configs/prompt_spec_v1_1.json`, joined by `\|`; or `none`, or `unsure` |
| `support` | `transcript`, `image`, `both`, `none` (hallucinated or not stated on this slide), `unsure` |

Triples:

| Field | Values |
|---|---|
| `subject_ok` / `object_ok` | `yes` / `no` / `unsure`: a meaningful entity present on this slide (image or transcript) |
| `predicate_ok` | `yes` / `no` / `unsure`: the predicate's definition fits the relation between s and o |
| `direction_ok` | `yes` / `no` / `unsure`: the relation holds **from s to o** as written |
| `relation` | `supported` (stated on the slide or in the transcript), `unsupported` (not stated), `contradicted` (the slide states otherwise), `unsure` |
| `support` | `transcript`, `image`, `both`, `none`, `unsure` |

### Task C — Equivalence adjudication

Candidate pairs are model item ↔ reference item and model item ↔ model item. They are proposed by `metrics.candidate_alignment` after Task A, plus all reference items.

For each pair, choose one verdict:
- `equivalent`
- `broader`
- `narrower`
- `related_not_equivalent`
- `unrelated`

Only `equivalent` counts as a match. Equivalence is judged pairwise and is **not transitive**.

## 5. Decision rules

**Evidence.** Judge only from this slide's image and transcript, not from outside knowledge of what the lecture "should" say.
- A factually true item that the slide does not state is `support = none`.
- Use `image` when the item is visible on the slide and not in the transcript: slide text, labels, equations, or figure content an expert can read off the figure.
- Use `both` when it is in both. An item visible only in a figure counts as `image` only if an expert can identify it from the figure without outside context.

**Correct concept.**
- A real, correctly named technical or scientific concept that is about this slide.
- Exact copying is not required. A correct concept may be phrased differently from the slide.
- Misspellings that change meaning, invented terms, and wrong expansions of acronyms are `correct = no`.
- Names of people, course logistics and generic words are `relevance = irrelevant`.

**Correct triple.** A triple is positive only when:
- s and o are meaningful entities on the slide;
- the predicate's one-line definition fits;
- the direction holds (`A produces B` is not `B produces A`);
- the relation is `supported`.

A relation the slide implies but does not state is `unsupported`.

**Unsupported or hallucinated output.**
- `support = none` covers any item whose entity or relation does not appear on the slide (image) or in the transcript, including plausible general-knowledge additions.
- `contradicted` is reserved for relations that the slide states otherwise.

**Synonyms and abbreviations (Task C).**
- `equivalent`:
  - an abbreviation and its expansion ("CT" ↔ "computed tomography");
  - singular/plural or inflection ("projection" ↔ "projections");
  - spelling variants;
  - an exact synonym in this context.
- Not `equivalent`: a near-synonym that changes the technical meaning ("resolution" ↔ "spatial resolution" when the slide distinguishes kinds of resolution).

**Granularity (Task C).**
- `broader`: a more general item ("imaging" vs "CT imaging").
- `narrower`: a more specific item.
- `related_not_equivalent`: a part, property or associated item ("detector" vs "detector efficiency").
- None of these counts as a match. They are reported separately.

**Unsure.** Use it honestly.
- It is excluded from κ and reported.
- Precision is reported with unsure excluded and, as a sensitivity, with unsure counted as negative.

## 6. Calibration, agreement, adjudication and reporting

- **Calibration:** 10 slides (`role = calibration_not_analysed`), never analysed. Annotators discuss them with the adjudicator afterwards. Any handbook clarification is versioned before the main batch.
- **Adjudication:** see `adjudication_protocol.md`.
- **Agreement:** κ and α are computed **before** adjudication on independently produced labels.
- **Analysis code:** `src/slidechain_rev/annotation_analysis.py` (synthetic-fixture tests only).

## 7. Privacy and handling

- Slides may show instructor identity and medical images.
- Annotation files hold slide keys, item text and labels only, with no images.
- Materials are distributed only inside the institution, after the permissions in `oversight/dataset_permission_checklist.md` (D2, D3, D7) are confirmed.
- Sheets are never posted to external services.

## 8. Workload (measured from the built sheets, `results/annotation/sheet_workload.json`)

- **Volume:** 171 slides, 7,505 pooled item rows (3,875 concepts, 3,630 triples), a mean of 43.9 rows per slide (range 7–73). The 161 analysis slides hold 7,071 rows.
- **Time:** at about 20 s per item plus about 5 min for Task A, one slide takes about 20 min. The full sample is therefore **about 57 h per annotator**, before Task C and adjudication.
- **Breaks and recording:** annotators work in sessions of ≤ 2 h and record `seconds_spent` per slide.
- **Scope decision:** reducing the scope (for example, double-coding a random subset only) is a PI decision. It must be recorded before annotation starts (HANDOFF §5).
