# Annotation sampling specification (v0.1)

**Frame:** 1,117 slides (23 lectures). Excluded and counted: hidden slides (1) and transcripts under 20 words. Calibration batch: 10 slides drawn
first (seed 7), and never analysed.

**Target n:** 160 slides (≈ 7 per lecture; adjustable to annotator availability, with the reason recorded). Rationale: at a pooled
precision near 0.5, a lecture-clustered design effect of about 2 gives a 95 % CI half-width of about ±0.11 with 160 slides × ~10 items per
model. Precise power depends on unknown ICC, so this is a planning value, not a guarantee.

**Stratification (proportional allocation within lecture, then balanced across):**
1. Lecture (23 strata, ≥ 5 slides each where available).
2. Content type from model-independent features (`scripts/slide_features.py`): text-heavy (on-slide text ≥ corpus p75), image-rich
   (picture area ≥ p75 and text ≤ median), mathematical (OMML > 0 or on-slide math chars ≥ 3), other.
3. **After full regeneration only:** cross-model dispersion tertile (`relative_dispersion_stratum`) and parse/generation-failure status. Failed
   records are deliberately oversampled (≥ 15 slides with at least one failed model record) so that failure modes are characterised.
4. Model-contribution check: report how many sampled slides have ≥ 1 item unique to each model.

**Procedure:** `scripts/build_annotation_sample.py` with seed 20261029. It writes `sampling_manifest.csv` with stratum labels and inclusion
probabilities (for weighting). The **draft** manifest built now uses strata 1–2 only and is marked `DRAFT_PRE_REGENERATION`. It is rebuilt
after regeneration so that stratum 3 can be added. Neither the draft nor the final version may be filtered by model performance.

## v0.2 (2026-10-30): final manifest built after the production freeze

- **Inputs:**
  - `results/annotation/dispersion_strata_v1.csv` from `scripts/annotation_dispersion_strata.py`, which reads the frozen `results/analysis/publication_v1`.
  - Stratum 3 is `failure` when any of the slide's 8 model-task records is ineligible (394 slides). Otherwise it is the rank tertile of the mean of the concepts and triples slide dispersion (n_pairs = 6, primary; 723 slides).
  - These are definitional sampling strata only, not stability classes.
- **Design change from v0.1, declared before any annotation:**
  - Stratum 3 is applied as *implicit* stratification: systematic sampling with a random start inside each lecture × content-type cell, over units sorted by stratum 3.
  - Lecture × content-type cell sizes are unchanged, and each unit's inclusion probability is exactly n_cell / N_cell.
  - Reason: v0.1's round-robin over content × stratum-3 cells left late-sorted cells (e.g. text-heavy) unreachable when cells outnumbered the per-lecture allocation. The 1/π estimate of the text-heavy share fell to 0.024 against a frame share of 0.220.
  - The failure share is therefore proportional, about 35 %, which exceeds the ≥ 15-slide oversample target.
- **Output:** `annotations/sampling_manifest_FINAL.csv` (161 analysis + 10 calibration slides, seed 20261029) and `annotations/sampling_audit_FINAL.md`.
  - 59 failure-stratum slides; dispersion tertiles 38 / 28 / 36.
  - All 23 lectures, with at least 5 per lecture; the 1/π content-type shares match the frame.
  - The DRAFT manifest is kept unchanged for the record.
- **Not done:** no annotator has been recruited and no label exists. The study remains blocked on H1–H4 (permissions, human-subjects determination, annotators).
