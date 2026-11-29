# 04 — Semantic metrics specification — v1.0 (FROZEN 2026-10-28)

Frozen **before** any metric value was computed. Implementation: `src/slidechain_rev/metrics.py` (METRICS_VERSION 1.0.0),
`views.py`, `parser_v2.py` (parser-v2.0.0). Tests: `tests/test_metrics.py`, `tests/test_parser_v2.py`, `tests/test_loader.py`.
Any change after freezing gets a new version number and a changelog entry at the bottom. Results computed under an older
version are kept with their version label.

These metrics **describe model agreement and union-relative content.** None of them measures correctness, relevance or
grounding truth. Those require the expert annotation protocol (`annotations/`), and no such labels exist yet.

## 1. Units and keys

- Slide key `(lecture:int, slide:int)`, discovered from `Lecture N/Images/SlideK.JPG` (1,117 slides; 29–64 per lecture).
- Model set M4 = {OpenGVLab/InternVL3-14B, Qwen/Qwen2-VL-7B-Instruct, Qwen/Qwen3-VL-4B-Instruct, llava-hf/llava-onevision-qwen2-7b-ov-hf}.
  Six unordered pairs. Baseline for §7: InternVL3-14B.
- Record = (slide, model, task ∈ {concepts, triples}). 4,468 model–slide units × 2 tasks = 8,936 records.

## 2. Record states and eligibility

### 2a. Legacy outputs (Nov 2025; `loader.py`)

| State | Eligible in V-strict? |
|---|---|
| `ok_nonempty`, `accepted_empty` (sub-flag `filter_removed_all` vs `model_emitted_none`) | yes |
| `legacy_single_item`, `template_echo`, `parse_null`, `generation_empty`, `generation_degenerate`, `invalid_json`, `missing_file`, `unexpected_shape` | no → `Ineligible(state)` |

- **V-legacy** (`views.legacy_view`): frozen `parsed` as-is, and every failure becomes an empty set. Labelled `legacy_invalid`. It is shown only to quantify the distortion.
- **V-strict** (`views.strict_view`): the primary analysis *of the legacy data*.
- **V-reparse is withdrawn.** Recovering items from truncated legacy completions would reconstruct truncated semantic content, which the
  revision directive forbids. The regenerated corpus replaces it.

### 2b. Regenerated outputs (parser-v2)

Generation-level: `completed_eos` | `hit_token_limit` | `generation_error`. Answer-level (mutually exclusive):

| Status | Meaning | Eligible? |
|---|---|---|
| `ok_nonempty` | one complete JSON value, `{"<task>": [...]}` with ≥ 1 item | yes |
| `ok_empty` | same, 0 items: a legitimate empty extraction | yes (empty set) |
| `empty_answer` | no non-whitespace generated text | no |
| `truncated` | token limit reached and JSON incomplete | no |
| `invalid_json` | stopped normally, answer not one complete JSON value (incl. prose around JSON) | no |
| `schema_invalid` | JSON but wrong shape (e.g. a bare item or a list) | no |

**A generation failure is never an empty extraction.** Failure rates are reported per model × task, separately from every
agreement metric, with explicit denominators.

Item-level flags (parser-v2 never deletes items; it flags them):
- concepts: `schema_valid`, `category_allowed`, `grounded_in_transcript`, `modalities_valid`
- triples: `schema_valid`, `predicate_allowed`, `s_grounded_in_transcript`, `o_grounded_in_transcript`, `modalities_valid`, `confidence_valid`

`grounded_in_transcript` = `norm(span)` is a substring of `norm(transcript)`. It is an automatic lexical check only. Image-claimed
items cannot be verified automatically and are left for expert judgement.

**Item sets used by metrics.** Primary set = schema-valid items. Sensitivity sets: (S1) schema-valid ∧ category/predicate allowed;
(S2) S1 ∧ transcript-grounded. That reproduces the legacy post-filter as an explicit, reported step rather than a silent one.

## 3. Normalization `norm-v1` (primary) and `norm-v1p` (sensitivity)

`norm-v1`: Unicode NFKC → legacy quote/dash map → `casefold` → collapse whitespace → strip edge characters `` .,;:!?"'`()[]{} ``.
No lemmatization, acronym expansion or synonym merging. Predicates: `norm` then whitespace → `_`.
`norm-v1p`: additionally drops a trailing `s` from tokens longer than 3 characters unless they end in `ss`/`us`/`is`. Known over-stripping
(e.g. "lens" → "len") is why it is a sensitivity variant only. Items whose identity is empty after normalization are dropped and counted
(`n_dropped_unusable`), and within-model duplicates are counted (`n_within_model_duplicates`).

## 4–5. Item identity

- Concepts: **C-term** `norm(term)` (primary) and **C-term+cat** `(norm(term), norm(category))`. **Category disagreement** = the share of
  term-matched cross-model pairs whose categories differ.
- Triples: **T-spo** `(norm(s), pred(p), norm(o))` (primary) and **T-so** `(norm(s), norm(o))` (predicate-agnostic sensitivity).
  `modalities`, `confidence` and `evidence` are metadata only.

## 6. Per-slide exact-match metrics (`slide_agreement`)

Over eligible models E ⊆ M4:
- **Union breadth** UB = |∪ S_m|. Descriptive breadth only, **not** disagreement (unit test `test_breadth_is_not_disagreement`). Always
  reported with |E|.
- **Mean set size**, **blank count** (eligible models with an empty set).
- **Pairwise Jaccard distance** d(a,b) = 1 − |a∩b|/|a∪b|. **Both empty → 0** ("no observed divergence", counted as `n_pairs_both_empty`).
  **Exactly one empty → 1.**
- **Cross-model dispersion** D = mean d over eligible pairs, with `n_pairs` (0–6). Also reported: `dispersion_excl_both_empty`.
  Primary aggregate uses slides with n_pairs = 6. Sensitivity: n_pairs ≥ 1.
- **Pair-weighted aggregate** = mean of d over all eligible pairs pooled across slides. **Slide-macro** = mean of per-slide D. Both reported.
- **k-support share** = |items in ≥ k eligible models| / UB, for k = 2..4. Undefined when UB = 0.
- **Relative dispersion strata** (`relative_strata`): rank-based thirds labelled `relative_dispersion_stratum_i_of_3`. They are
  definitional and carry no stability or predictive meaning. Words like "stable/unstable" are not used unless calibrated against expert labels.

## 7. Union-relative lexical omission (`union_relative_omission`)

B = InternVL3-14B set and U = union over eligible models (B ⊆ U). Slides with an ineligible baseline are counted (`n_baseline_ineligible`)
and excluded. Slides with |U| = 0 are counted (`n_union_empty`) as **undefined**, never as 0. **Macro** = mean of |U∖B|/|U|.
**Micro** = Σ|U∖B| / Σ|U|. Terminology is fixed: "union-relative lexical omission". It is never called recall, false negative or coverage loss.
The union may contain hallucinated, ungrounded or duplicate-variant items.

## 8. Uncertainty

Per-lecture tables (heterogeneity) and a **lecture-cluster bootstrap** (`cluster_bootstrap`): B = 10,000, seed 20261028, percentile 95 % CI.
Ratio estimators are recomputed per replicate, and undefined replicates are counted. 23 clusters from one course, so the CIs describe this corpus only.

## 9. Semantic equivalence (separate layer)

- `candidate_alignment`: deterministic, symmetric, one-to-one greedy matching on a similarity function (default: char-trigram Dice ≥ 0.8;
  exact matches first; no transitive merging). Output = **candidates for expert audit**, never a reported agreement. A lexical aligner
  cannot detect synonyms (unit test: "CT" vs "computed tomography" is not matched).
- `validated_equivalence_distance` + `equivalence_from_table`: Jaccard-style distance using only **expert-adjudicated** equivalences
  (symmetric, non-transitive, one-to-one). Reported as "validated semantic agreement" only on the adjudicated sample. Exact-match metrics stay primary.

## 10. Chain cost formula

`cost_USD = gas_used × gas_price_gwei × 1e-9 × ETH_USD`. Every assumption is stated. L2 scenarios list the L2 execution fee and the L1 data fee separately.
Legacy check: 231,430 gas × 30 gwei × $3,000 = $20.83 per slide and $23,265.66 per 1,117 slides; the legacy $780 ≈ 1.006 gwei.

## 11. Reporting contract

Every results CSV comes with a `*.dictionary.csv` (column, definition, unit, denominator) and a `run_provenance.json` (code SHA-256, input manifest
hash, metric/normalizer/parser versions, command, host, UTC time, seeds). Pilot results are **descriptive only** and are not inferential until
the protocol is frozen and the full corpus is generated.

## Changelog

- v0.1 (draft, 2026-10-28): initial.
- v1.0 (2026-10-28): froze definitions; added the parser-v2 states and item flags; withdrew V-reparse; added pair-weighted vs slide-macro and S1/S2 sensitivity sets.
