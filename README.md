# SlideChain: Verifiable Semantic Provenance for Multimodal Lecture Artifacts

SlideChain is the research implementation behind the IEEE Transactions on Multimedia submission of the same title (under review).

**What it does:**
- Extracts structured semantics from lecture slides with vision–language models (VLMs): concepts, and subject–predicate–object triples.
- Binds each extraction, together with its generation context, to cryptographic commitments.
- Registers those commitments as **parent-linked versions** in an Ethereum Virtual Machine (EVM) provenance registry.
- Verifies complete version histories with an independent verifier.

**Scope:**
- The study covers one medical-imaging course (23 lectures, 1,117 slides).
- All blockchain experiments run on a **local, private, single-operator** chain.

## Why versioned provenance, and what it does not prove

VLM outputs for the same slide differ across models, prompts, input modalities and time. Hashing a file shows that its bytes did not change after hashing. It does not show:
- which inputs, model revision, prompt, decoding settings and code produced it;
- whether an earlier version existed;
- whether a newer version is being withheld.

SlideChain records each output as one **version** of a **subject**, one subject per (course, lecture, slide, model):
- **Commitments:** the version commits to the record and to its inputs, model, prompt/configuration and code.
- **Parent link:** the version is linked to the previous head of the subject.
- **Contract rules:** the contract rejects stale or forked parents, accepts only allowlisted registrars, and offers no way to rewrite a version in place.
- **Verifier:** an independent verifier checks the complete history against contract storage and the event logs. It also checks the off-chain records and, optionally, a verifier-held inventory and trusted-registrar list.

**Limits:**
- A matching hash proves that the bytes are the registered bytes. **It does not prove that the semantic content is correct.**
- Correctness of model extractions is outside what any provenance mechanism can establish.
- The measured disagreement between models is a lexical statistic, not a correctness rate.

## Architecture

```
 slide image + transcript ──► VLM (4 models, frozen protocol) ──► answer ──► parser-v2.1 ──► structured JSON
                                                                                          │
   inputs / model / prompt+decoding / code digests ──────────────────────────────────────┤
                                                                                          ▼
                                                                    canonical-json-v1 record ──► SHA-256 recordHash
                                                                                          │
 subject key = keccak256(abi.encode(course, lecture, slide, model)) ─────────────────────┤
                                                                                          ▼
                     VersionedProvenanceRegistry v1.1 (Solidity 0.8.28, local Hardhat EDR)
                     versionKey = keccak256(subject, recordHash, parentKey, inputs, model, prompt, code, kind)
                     append-only · parent-linked · stale-head rule · registrar allowlist · events
                                                                                          │
                                                                                          ▼
                     verifier-2.2.0: pinned deployment identity · trusted registrars · events vs storage ·
                     parent links · heads · off-chain content hashes · subject inventory · receipts
```

## Main contributions in this repository

| Component | Where |
|---|---|
| Versioned, parent-linked EVM registry. Kinds: Initial / Revision / Correction (plus Retraction / Migrated) | `chain/contracts/VersionedProvenanceRegistry.sol` |
| Canonical serialisation, subject and version keys (JavaScript); the same canonical bytes in Python | `chain/lib/canonical.js`, `src/slidechain_rev/provenance_record.py` |
| Independent full-history verifier | `chain/lib/verifier.js` |
| Five provenance backends and the attack harness. B1 unsigned hash manifest, B2 signed hash-chained log, B3 SSH-signed Git, B4 versioned private EVM registry, B5 Tessera transparency log with a local witness | `chain/baselines/backends.js`, `chain/test/baselines.test.js`, `tlog/`, `chain/bench/tlog_matrix.js` |
| VLM inference harness, frozen protocol, strict parser and failure taxonomy | `scripts/run_inference.py`, `scripts/run_production.py`, `src/slidechain_rev/parser_v2.py`, `configs/production_v2.json` |
| Semantic metrics: pairwise Jaccard distance, union-relative omission, lecture-cluster bootstrap | `src/slidechain_rev/metrics.py`, `scripts/analyze_corpus.py`, `docs/04_metrics_spec.md` |
| Matching sensitivity: token-normalised, char-trigram, and guarded embedding matching | `scripts/lexical_matching_sensitivity.py`, `scripts/embedding_matching_sensitivity.py` |
| Modality ablation: 4 input conditions | `scripts/run_modality_ablation.py`, `scripts/analyze_modality_*.py` |
| AI-generated assessment tooling and agreement analysis | `scripts/build_human_eval_*.py`, `scripts/validate_human_eval_returns.py`, `scripts/human_eval_four_rater.py`, `src/slidechain_rev/human_eval.py` |
| Matched B4/B5 performance trials and gas analysis | `chain/bench/registry_trial.js`, `chain/bench/tlog_perf.js`, `scripts/run_matched_perf_trials.py`, `scripts/check_matched_perf.py` |
| Independent re-implementation of every reported number, with its validation suite | `analysis/independent_recalculation/` → `results/final_evidence/` |

## Repository layout

```
chain/       Hardhat project: contract, canonical.js, verifier.js, baselines, tests, benchmarks, examples/
tlog/        Go transparency-log baseline (Tessera v1.0.4) and its verifier `sctlog`
src/slidechain_rev/   Python package: parser, metrics, loader, provenance records, assessment tooling
scripts/     inference, analysis, audits, checks (see the table above)
analysis/independent_recalculation/   independent recalculation scripts (s01–s11)
configs/     frozen production config, prompt specs, predeclared analysis configs
results/     privacy-safe aggregate results (CSV/JSON), figures, final_evidence/ (the verified numbers)
annotations/ sampling manifests, assessment templates and content-free row/pair manifests
tests/       Python unit tests
docs/        metric specification, threat model, contract design, generation protocol
requirements/  Python environments (analysis / embedding / inference)
```

`RELEASE_MANIFEST.md` lists what is included, what is withheld, and the decisions that remain open.

## Installation

| Need | Version used | For |
|---|---|---|
| Node.js | 22.x (v22.10.0 tested) | contract, verifier, tests, benchmarks |
| Python | ≥ 3.10 (3.10 and 3.13 tested) | analysis, checks, tests |
| Go | ≥ 1.27 (selected by `tlog/go.mod`) | transparency-log baseline |
| `ssh-agent`, `ssh-keygen` | OpenSSH | B3 (signed Git) and the B5 witness |
| GPU (CUDA 12.1) | 4 × 24 GB were used | **only** for VLM inference, which is not needed to verify anything below |

```bash
# contract, verifier and tests (dependencies are locked by chain/package-lock.json)
cd chain && npm ci && npx hardhat compile

# Python analysis environment (standard library + Pillow)
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements/analysis.txt
```

`requirements/README.md` describes the embedding and inference environments. Optional environment variables are listed in `.env.example`; none are secrets.

## Quick start: a local versioned registry with synthetic records

```bash
cd chain
npx hardhat run examples/synthetic_history_demo.js
```

**What the demo does:**
- Deploys the registry on an in-process local chain.
- Registers one subject with three parent-linked versions (Initial → Correction → Revision) and a second subject.
- Reads the history back: `versionCount`, `versionAt`, `getVersion`, `head`. The on-chain version keys equal the off-chain keys.
- Shows that a stale parent, an unauthorized registrar and a replayed registration are rejected.
- Runs a full-history audit (ok and complete).
- Detects an altered off-chain record (`record_hash_mismatch`) and an omitted subject (`expected_subject_missing`).

It prints a JSON summary and exits non-zero if any expectation fails. All records are synthetic.

## Registration, verification and history audits

**In-process local chain.** `chain/hardhat.config.js` configures only the in-process EDR simulator. No public network or key is configured.

**Library calls** (see the example for complete code):
- `canonical.js`:
  - `recordHash(record)` gives the SHA-256 of the canonical-json-v1 bytes;
  - `slideKey(course, lecture, slide, model)` gives the subject key;
  - `versionKeyOf(registration)` gives the on-chain key.
- Registering is `register(Registration)` or `registerBatch(Registration[])`, where `Registration = {slideKey, parentKey, recordHash, inputsDigest, modelDigest, promptDigest, codeDigest, kind, uri}`. `parentKey` must equal the current head (zero for the first version).
- `verifier.js`: `verifyRegistry({publicClient, address, abi, pinned, store, receipts, expectedSubjects, strictInventory, trustedRegistrars, mode: "full"})` returns `{ok, complete, findings, ...}`.

**Re-registering the 9,102-version history.** `chain/bench/history_registration.js` and `registry_trial.js` do this, with direct audits and the verifier. They need the canonical off-chain records, which embed model outputs derived from restricted course material and are **not distributed** (see *Data availability*). The history manifest with every digest is included: `results/provenance_v2/histories/manifest.tsv`.

## Tests

```bash
# from the repository root
(cd chain && npx hardhat test nodejs)                # 36 tests: contract rules, key binding, verifier completeness,
                                                     # registrar policy, B1–B4 attack harness
(cd tlog && go test ./...)                           # 10 tests: transparency-log verifier
python3 -m unittest discover -s tests                # 119 tests; some skip without restricted data or numpy/scipy
```

**B5 attack harness:**

```bash
# from the repository root
(cd tlog && go build -o bin/sctlog ./cmd/sctlog \
  && GOBIN=$PWD/bin go install filippo.io/torchwood/cmd/litewitness@v0.10.0 filippo.io/torchwood/cmd/witnessctl@v0.10.0)
(cd chain && node bench/tlog_matrix.js)              # writes results/tlog/detection_matrix_tlog.json
```

Both attack harnesses rewrite their result files with a new `generated_utc`. On the release candidate, every matrix cell matched the recorded results.

## Reproducing the reported numbers

**From the included aggregates, without restricted data:**

```bash
python3 scripts/claim_check.py configs/claims_v2_submission_evidence.json claim_check_v2.json   # 65 checks
python3 scripts/claim_check.py configs/claims_v1.json claim_check_v1.json                       # 385 checks; 2 read a withheld file
python3 scripts/check_reconciliation_numbers.py                                                 # 63 checks
python3 scripts/check_matched_perf.py                                                           # recomputes B4/B5 trial statistics
```

**Full recalculation** (`analysis/independent_recalculation/`):
- These scripts recompute every number from the raw generation records, evaluator files and benchmark trials, using code that does not import the analysis package.
- They need the restricted records, given via `SLIDECHAIN_DATA_ROOT` and `SLIDECHAIN_ROOT`.
- Their outputs and validation results are in `results/final_evidence/`. Start with `EXECUTIVE_RESULTS_SUMMARY.md`, `MASTER_RESULTS.csv` and `RECONCILIATION_REPORT.md`.

**Headline results** (all from `results/final_evidence/`):

**Generation:**
- 4 VLMs: InternVL3-14B, Qwen2-VL-7B-Instruct, Qwen3-VL-4B-Instruct, LLaVA-OneVision-qwen2-7b-ov.
- 1,117 slides, 8,936 attempts. Of these, 8,466 were schema-valid (8,346 non-empty, 120 valid empty), 418 were truncated and 52 were invalid JSON.

**Semantic disagreement** (mean pairwise exact Jaccard distance over the six model pairs; complete case; lecture-cluster bootstrap, 95 % CI):
- Concepts **0.701 [0.691, 0.711]** (784 slides).
- Triples **0.957 [0.950, 0.964]** (1,023 slides).
- Under the matching rules tested (token normalisation, char-trigram, guarded embedding matching at τ 0.85), the values fall to 0.625–0.692 (concepts) and 0.935–0.953 (triples).

**Modality ablation:**
- 161 selected slides (not representative), 3 models, 4 conditions, 3,864 attempts.

**AI-generated assessment:**
- **Four AI-generated semantic-assessment outputs (P01–P04), reviewed by two researchers** (Md Motaleb Hossen Manik and Md Zabirul Islam).
- 48 slides from 21 lectures. Krippendorff's α:
  - concept correctness 0.183;
  - triple relation support 0.752;
  - concept-pair equivalence 0.761;
  - triple-pair equivalence 0.571.
- These outputs are not human-expert annotations or a gold standard. Agreement is reported, not accuracy.
- The evaluator model identities are not recorded.

**Provenance history:**
- 4,468 subjects and 9,102 parent-linked versions: 4,468 Initial, 4,358 metadata Corrections and 276 Revisions.
- The verifier reports 0 findings.
- Independently recomputed version keys equal those in contract storage.

**Security:**
- 5 backends × 11 attacks, each at K0 (pinned identity only) and K1 (plus an earlier receipt or checkpoint).
- Detected or prevented, K0 / K1:

  | Backend | K0 | K1 |
  |---|---:|---:|
  | B1 | 1 | 9 |
  | B2 | 4 | 9 |
  | B3 | 4 | 9 |
  | B4 | 7 | 9 |
  | B5 | 6 | 9 |

- B4 and B5 agree on 10 of 11 attacks. Only B4 *prevents* in-place rewriting by the key holder (A5).

**Performance** (5 + 5 fresh-process trials, 9,102 versions each, one host; ± is the sample SD):
- Registration: B4 714.6 ± 4.8 versions/s; B5 386.1 ± 0.9 versions/s.
- Full verification: B4 54.87 ± 0.72 s; B5 3.38 ± 0.03 s.
- These are differences between two implementations, not between substrates.

**Gas and fees:**
- Gas: 2,301,655,416 for the full history.
- Projected fees at an illustrative $3,000/ETH: $6,905 at 1 gwei and $207,149 at 30 gwei. **These are projections; no fee was paid.**

## Security assumptions and deployment limitations

- **Local, single operator.** All chain results come from a local Hardhat EDR chain run by one operator, with automine. The chain provides no decentralisation, no independent finality, and no protection against the operator resetting or replacing the chain (A6b). The verifier detects such a reset only with pinned deployment data or receipts.
- **The witness is not independent.** The B5 witness ran as a separate process with its own key, but on the same host and under the same administrator.
- **No public deployment.** There was no testnet or public-chain deployment and no independent witness. Third-party verifiability without trusting the operator is therefore not demonstrated.
- **Key holders.** Registrar or owner keys can append valid versions, including malicious ones (A5b). Revocation stops further appends. Owner-key protection is operational.
- **Off-chain records.** Loss of an off-chain record is detected, not recovered (A8). Incorrect content registered at publication time is never detected (A7).
- **Further analysis:** `docs/05_threat_model.md` and `results/final_evidence/provenance/provenance_protocol_and_trust_assumptions.md`. `docs/06_contract_design.md` §8 lists the known design gaps of contract v1.1.

## Data availability

**Not distributed:**
- Lecture slides and transcripts.
- Raw VLM outputs and the canonical records that embed them.
- The four evaluator output files.
- The embedding cache.
- Model weights.

The course material belongs to the research team and was used under its authorisation. Patient-identifier screening and an inventory of third-party images in the slides have not been completed, so slide content cannot be redistributed.

**Models:** pinned by Hugging Face revision and weight SHA-256 in `configs/production_v2.json`, and subject to their own licences.

**Included:** content-free manifests, configurations, aggregate results and hashes, enough to check every reported number against the recorded aggregates.

## Licence

**No licence has been chosen for this repository yet.** The decision is pending with the authors (see `RELEASE_MANIFEST.md`).
- The Solidity source carries an SPDX MIT identifier from its development. It is left unchanged because any edit changes the compiled code hash pinned by the experiments.
- Third-party dependencies keep their own licences (npm, Go and Python packages are not vendored).

## Citation

The manuscript is under review at IEEE Transactions on Multimedia. Citation information (authors, DOI) will be added here and in a `CITATION.cff` file on acceptance.

## Reproducibility notes

- **Frozen files.** 100 files are hash-pinned by the frozen configuration or by recorded results. They are published byte-identical, which is why a few of them still contain research-server paths or the host name used in the recorded course identifier `course:medical-imaging:axis1-corpus-2025`. That identifier is part of every record hash and subject key.
- **Metrics.** The metric definitions were frozen before any metric value was computed (`docs/04_metrics_spec.md`). Union cardinality is reported as descriptive breadth only, never as disagreement. No quartile-based "stability" classes are used.
- **One course.** The evidence comes from a single course. No cross-domain generalisation is claimed.
