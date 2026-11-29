# Executive results summary

**Scope:** one medical-imaging course (23 lectures, 1,117 slides), four VLMs and two tasks.

**How the numbers were obtained:**
- Every number was recomputed in this package from raw records, using code written for it.
- It was then compared with the preserved pipeline outputs.

**Result:**
- No recomputed value contradicts a previous checkpoint.
- 197 master results: 179 RAW-RECOMPUTED, 14 PIPELINE-REPRODUCED, 4 AGGREGATE-VERIFIED, 0 CONTRADICTED.
- Validation 18/18 passed.

## 1. Dataset and generation

**Corpus:**
- 23 lectures, 1,117 slides; every image and transcript hash verified.
- 4 models: InternVL3-14B, Qwen2-VL-7B-Instruct, Qwen3-VL-4B-Instruct, LLaVA-OneVision-qwen2-7b-ov.
- 2 tasks.
- 8,936 first-attempt records; no retries.

**Outcomes:**
- 8,466 eligible (94.7 %): 8,346 non-empty plus 120 valid empty.
- 418 truncated (4.7 %) and 52 invalid JSON (0.6 %). No other failure types.

**Failures by model × task:**

| | Concepts | Triples |
|---|---|---|
| InternVL3 | 0.1 % | 0 % |
| Qwen2-VL | **22.9 %** (22.0 % truncation) | 1.0 % |
| Qwen3-VL | 1.3 % | 0.1 % |
| LLaVA-OV | 9.2 % | 7.4 % |

**Truncation-rescue pilot** (4,096 tokens): 23 of 24 selected records were still truncated.

## 2. Semantic variability (exact match; a lexical statistic, not correctness)

**Complete-case slide-macro mean pairwise Jaccard distance:**
- Concepts: **0.701 [0.691, 0.711]**, 784 slides.
- Triples: **0.957 [0.950, 0.964]**, 1,023 slides.
- The complete case covers 70.2 % of slides for concepts and 91.6 % for triples.

**Other estimands:**
- Slides with at least 2 eligible models: 0.697 (n = 1,114) and 0.957 (n = 1,117).
- Pair-weighted: 0.699 and 0.957.
- Lecture-macro: 0.702 (SD 0.025) and 0.957 (SD 0.017).
- Predicate-agnostic triples: 0.931.
- Category disagreement on matched terms: 0.316 [0.279, 0.357].

**Pairwise means** (pair-available slides):
- Concepts: 0.624 (InternVL3–Qwen3) to 0.746 (Qwen2–Qwen3).
- Triples: 0.928 to 0.967.

**Union-relative lexical omission** (InternVL3 baseline, macro):
- Concepts 0.480 [0.469, 0.492]; triples 0.711 [0.702, 0.720].
- This is not recall.

## 3. Matching sensitivity (complete case)

| Matcher | Concepts | Triples |
|---|---:|---:|
| Exact | 0.701 | 0.957 |
| Token normalisation | 0.692 | 0.953 |
| Char-trigram Dice 0.8 | 0.673 | 0.949 |
| MPNet τ 0.85, guarded for triples | 0.670 | 0.947 |
| BGE τ 0.85, guarded for triples | 0.625 | 0.935 |

**Across the τ grid 0.60–0.95:**
- MPNet: concepts 0.581–0.696; guarded triples 0.925–0.954.
- BGE: concepts 0.395–0.688; guarded triples 0.855–0.951.

**Guard probes:** the guards reject every synthetic negation, antonym and direction-swap probe at τ 0.85. An unguarded whole-triple embedding admits all of them.

## 4. Modality ablation

**Design:** 161 selected slides (not representative), 3 models, 4 conditions, 3,864 attempts.

**Cross-model distance** (3 models, complete case):

| Condition | Concepts | Triples |
|---|---:|---:|
| Combined | 0.717 | 0.962 |
| Image only | 0.718 | 0.914 |
| Transcript only | 0.668 | 0.966 |
| Blank image | 0.641 | 0.960 |

**Within-model shift vs Combined:**
- Image only shifts outputs most: concept distance 0.79–0.89, and 2.8–5.6 fewer concepts.
- Transcript only and blank image shift outputs least: concept distance 0.53–0.63.

**Transcript only vs blank image:** the matched differences are near 0, with every CI including 0.

**Caveat:** modality effects are confounded with prompt framing, except in the blank-image vs combined comparison.

## 5. Four AI-generated assessment outputs (reviewed by two researchers)

**Data:** 48 slides from 21 lectures; 3,958 aligned rows per output.

**Krippendorff α** (lecture-cluster CI):
- Concept correctness 0.183 [0.097, 0.250]. Unanimity is 84 %; α is low because of prevalence.
- Triple relation 0.752 [0.723, 0.782].
- Concept-pair equivalence 0.761 [0.713, 0.806].
- Triple-pair equivalence 0.571 [0.499, 0.631].
- The other 12 fields are in `ai_evaluation/`.

**Not reported:** P/R/F1, correctness rates or hallucination rates. There is no independent reference standard.

## 6. Versioned provenance history (local private chain)

**History:**
- 4,468 subjects and 9,102 versions: 4,468 Initial + 4,358 Correction + 276 Revision.
- Subjects with 1, 2 and 3 versions: 104, 4,094 and 270.

**Verification:**
- Independent checks of the records and ledger found 0 failures.
- All 9,102 version keys, recomputed with own keccak, equal the keys read back from contract storage in a fresh replay.
- Code-file commitments: 4,358 subjects; 110 not established.
- Verifier: 0 findings on the honest history.
- Tests: Hardhat 36/36 and Go 10/10 (2026-11-13).

## 7. Security (5 backends × 11 attacks)

**Detected or prevented, K0 / K1:**

| Backend | K0 | K1 |
|---|---:|---:|
| B1 | 1 | 9 |
| B2 | 4 | 9 |
| B3 | 4 | 9 |
| B4 | 7 | 9 |
| B5 | 6 | 9 |

**B4 vs B5:**
- They agree on 10 of 11 attacks.
- A5 (insider in-place rewrite) is **prevented** by the contract logic, whereas B5 detects it only with a prior checkpoint.

**Detected by no backend:** A5b (a malicious but well-formed append) and A7 (incorrect content at publication).

**Caveats:**
- All runs are local.
- The witness is administered by the same operator.

## 8. Performance and gas (implementation-level; one host)

**Five fresh-process trials per backend, 9,102 versions each:**

| | B4 (private EVM) | B5 (witnessed log) |
|---|---|---|
| Throughput | **714.6 ± 4.8 versions/s** | **386.1 ± 0.9** |
| Time to last confirmation | 12.74 ± 0.09 s | 23.58 ± 0.05 s |
| Full verification | 54.87 ± 0.72 s, 90 % of it in JSON-RPC reads (49.42 s) | 3.38 ± 0.03 s |

± is the sample SD.

**Gas:**
- 2,301,655,416 for the full history, summed over 184 receipts; mean 252,874 per version.
- Projected fee at $3,000/ETH: $6,905 at 1 gwei and $207,149 at 30 gwei. These are projections; no fee was paid.
