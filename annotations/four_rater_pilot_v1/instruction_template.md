# SlideChain evaluation: how to evaluate

**Evaluator ID:** `{pid}`
**Output file to return:** `{out}` (fill in the file included in this package and return it with exactly this name).

## 1. Task

The concepts and relational triples (subject, predicate, object) in this package were extracted automatically from {n_slides} medical-imaging lecture slides. For each slide you:

- **(A)** write down the key concepts and relations the slide contains (the reference);
- **(B)** judge each extracted concept and triple: is it relevant, correct and supported by the slide?
- **(C)** judge whether two items from the same slide mean the same thing.

## 2. Materials

{materials}

Use only the slide image and its transcript as evidence. Slide keys look like `L3_S12` (lecture 3, slide 12).

## 3. The output file

`{out}` has **{n_rows} rows**. Each row has a fixed `row_id`.

**Column rules:**
- Never add, delete or rename rows or columns.
- Do not change the given columns: `row_id` through `content_status`, and `item`, `categories_proposed`, `s`, `p`, `o`, `item_a`, `item_b`.
- Fill only the columns listed for each row type below. Leave every other column empty.

| `row_type` | Rows | What it is | Columns to fill |
|---|---|---|---|
| `A_concept` | {n_ac} | reference concepts: {slots_c} empty slots per slide | `ref_item`, `support`, `notes` |
| `A_relation` | {n_ar} | reference relations: {slots_r} empty slots per slide | `ref_s`, `ref_p`, `ref_o`, `support`, `notes` |
| `B_concept` | {n_bc} | extracted concepts to judge | `categories_correct`, `relevance`, `correct`, `support`, `notes` |
| `B_triple` | {n_bt} | extracted triples to judge | `subject_ok`, `object_ok`, `predicate_ok`, `direction_ok`, `relation`, `support`, `notes` |
| `C_concept_pair` | {n_cc} | two concepts to compare | `verdict`, `notes` |
| `C_triple_pair` | {n_ct} | two triples to compare | `verdict`, `notes` |

**Writing values:**
- Write values exactly as listed in this document: lower case, no extra spaces, no quotation marks.
- Join several categories with `|` and no spaces, for example `physics|modality`.
- `notes` is always optional free text.

**Saving:**
- Sorting or filtering the rows is fine: rows are matched by `row_id`.
- Save as **CSV in UTF-8** (in Excel, "CSV UTF-8 (Comma delimited)"), not as `.xlsx`.

## 4. Order of work

1. **Step A:** fill all `A_concept` and `A_relation` rows for all slides first, from the slide and transcript alone, **before reading the `B_` and `C_` rows**. Filter on `row_type` so that only the A rows are visible. Do not change the A rows afterwards. This keeps the reference independent of the extracted items.
2. **Step B:** fill the `B_concept` and `B_triple` rows.
3. **Step C:** fill the `C_concept_pair` and `C_triple_pair` rows.

## 5. Evidence rules (all steps)

- **Judge only from this slide's image and its transcript,** not from general knowledge of the topic.
- **`support` values:**

  | Value | Use when the item |
  |---|---|
  | `image` | is visible on the slide (text, labels, equations, or figure content identifiable without outside context) but not in the transcript |
  | `transcript` | is stated in the transcript but not visible on the slide |
  | `both` | is in both |
  | `none` | is in neither, even if it is factually true |
  | `unsure` | cannot be decided after reasonable effort (§7) |

## 6. Scoring definitions

### Step A: reference (`A_concept`, `A_relation`)

**Concepts.** Write one concept per row in `ref_item`, as a short noun phrase. Use at most {slots_c} slots per slide, and only as many as the slide needs.

**Relations.** Write one relation per row as `ref_s`, `ref_p`, `ref_o`. Use at most {slots_r} slots per slide. `ref_p` must be one of:

| `ref_p` | Meaning |
|---|---|
| `uses` | the subject employs the object as a tool, method, component or resource |
| `via` | the subject is achieved or transmitted by way of the object |
| `represents` | the subject depicts, encodes or stands for the object |
| `depends_on` | the subject's value or behaviour is determined by the object |
| `measures` | the subject quantifies or detects the object |
| `produces` | the subject generates, outputs or causes the object |
| `reconstructs_with` | the subject (an image or result) is reconstructed using the object |
| `other` | an important relation that fits none of the above: **describe it in `notes`** |

**Slot rules:**
- `support` is required for every used slot: `transcript`, `image` or `both`.
- A used slot needs all of its fields. Leave unused slots completely empty.
- If a slide has no key content (for example, a title slide), leave its slots empty and write a note in the `notes` cell of its first `A_concept` row (`..._A_C01`).

### Step B: concepts (`B_concept`)

| Field | Values | Definition |
|---|---|---|
| `relevance` | `key` / `peripheral` / `irrelevant` | `key`: central to this slide. `peripheral`: mentioned but not central. `irrelevant`: filler, course logistics, a person's name, a generic word, or wrong for this slide |
| `correct` | `yes` / `no` / `unsure` | `yes`: a real, correctly named technical or scientific concept about this slide; exact wording is not required. `no`: an invented term, a misspelling that changes the meaning, or a wrong expansion of an acronym |
| `categories_correct` | a subset of `categories_proposed` joined by `\|`, or `none`, or `unsure` | which of the proposed categories fit the definitions below. Use only categories listed in `categories_proposed` |
| `support` | `transcript` / `image` / `both` / `none` / `unsure` | as in §5 |

**Category definitions:**

| Category | Meaning |
|---|---|
| `software` | programming tools or environments |
| `workflow` | procedural steps |
| `mathematics`, `signal_processing`, `frequency_domain` | formulas, transforms, filters, spectra |
| `physics` | energy, radiation, waves, attenuation |
| `instrumentation` | scanners, detectors, coils, transducers |
| `data_processing`, `reconstruction` | corrections, backprojection, iterative methods |
| `quality_metric` | SNR, resolution, artifacts, MTF |
| `communication` | networks or data transfer |
| `modality` | CT, MRI, PET, SPECT, ultrasound, optical |
| `anatomy` | biological structures only |
| `algorithm` | computational methods |
| `ai_ml` | machine learning methods |

### Step B: triples (`B_triple`)

| Field | Values | Definition |
|---|---|---|
| `subject_ok` | `yes` / `no` / `unsure` | `s` is a meaningful entity present on this slide (image or transcript) |
| `object_ok` | `yes` / `no` / `unsure` | the same for `o` |
| `predicate_ok` | `yes` / `no` / `unsure` | the predicate's meaning (table in Step A) fits the relation between `s` and `o` |
| `direction_ok` | `yes` / `no` / `unsure` | the relation holds **from `s` to `o` as written**: `A produces B` is not `B produces A` |
| `relation` | `supported` / `unsupported` / `contradicted` / `unsure` | `supported`: stated on the slide or in the transcript. `unsupported`: not stated, including relations the slide only implies. `contradicted`: the slide states otherwise |
| `support` | `transcript` / `image` / `both` / `none` / `unsure` | as in §5 |

A triple counts as correct only when all four `_ok` fields are `yes` and `relation` is `supported`. Judge each field separately.

### Step C: pairs (`C_concept_pair`, `C_triple_pair`)

Each row shows two items from the **same slide**, `item_a` and `item_b`. A triple is shown as `s | p | o`. The pairs were selected in several ways, and some are clearly unrelated. The fact that a pair appears says nothing about the answer.

| `verdict` | Use when |
|---|---|
| `equivalent` | both mean exactly the same thing in this slide's context. For concepts: an abbreviation and its expansion ("CT" and "computed tomography"), singular/plural, a spelling variant, or an exact synonym. For triples: the same subject, the same relation in the same direction and polarity, and the same object |
| `broader` | `item_a` is more general than `item_b` ("imaging" vs "CT imaging") |
| `narrower` | `item_a` is more specific than `item_b` |
| `related_not_equivalent` | related but different: a part, a property or an associated item ("detector" vs "detector efficiency"), a near-synonym that changes the technical meaning, the same entities with a different or reversed relation, or a negated statement |
| `unrelated` | no meaningful relation |
| `unsure` | cannot be decided (§7) |

Only `equivalent` counts as a match. Judge each pair on its own: if a ≡ b and b ≡ c, do not assume a ≡ c.

## 7. Uncertainty

- **When to use `unsure`:** only when the slide and transcript do not allow a decision.
- **How it is counted:** `unsure` is excluded from agreement and precision and counted separately. As a sensitivity, it is also counted as negative.
- **Add a short note** whenever you use `unsure`, `contradicted` or `ref_p = other`, and whenever an image or transcript is unreadable or does not match its slide.

## 8. Output

1. **Fill in:** every `B_concept`, `B_triple`, `C_concept_pair` and `C_triple_pair` row; and the `A_` slots each slide needs.
2. **Save as** **`{out}`**: CSV UTF-8, same rows, same columns.
3. **Return** `{out}`.
