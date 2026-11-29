# Release manifest

**Source:** SlideChain research repository, commit `c64b203` (branch `revision/tmm-major-2026`).
- Files were taken from committed git blobs, then curated and screened (2026-11-29).
- The repository starts a fresh history. It is **not** a mirror or fork of the earlier public SlideChain repository, which held the superseded single-registration implementation.

## Included

| Group | Content |
|---|---|
| Contract and verifier | `chain/contracts/VersionedProvenanceRegistry.sol` (v1.1). From a fresh install it compiles to the runtime code hash pinned in the 9,102-version experiment (`0x301fa8ef…6669b83`). Also `chain/lib/canonical.js` and `chain/lib/verifier.js` (verifier-2.2.0) |
| Baselines and attack harnesses | B1–B4 in `chain/baselines/backends.js` and `chain/test/baselines.test.js`; B5 in `tlog/` and `chain/bench/tlog_matrix.js` |
| Benchmarks | `chain/bench/*.js`, `scripts/run_matched_perf_trials.py`, `scripts/check_matched_perf.py`, `scripts/chain_cost_analysis.py` |
| Tests | `chain/test/` (36), `tlog/cmd/sctlog/main_test.go` (10), `tests/` (119 Python tests) |
| Example | `chain/examples/synthetic_history_demo.js` (synthetic records only) |
| Generation pipeline | Inference harness, frozen production configuration, prompt specs, parser, loader, provenance-record builder |
| Analysis | Corpus metrics, matching sensitivity, modality ablation, sensitivity grid, AI-assessment tooling and agreement analysis, claim checks, reconciliation |
| Independent recalculation | `analysis/independent_recalculation/` and its outputs in `results/final_evidence/` |
| Aggregate results | `results/`: per-slide numbers keyed by lecture/slide/model, summaries, attack matrices, benchmark trials, history and code-commitment manifests (digests only), figures (SVG/PNG/PDF) |
| Documents | `docs/04`, `05`, `06`, `12`; `annotations/` (sampling manifests, templates, content-free row and pair manifests) |
| Environments | `requirements/`, `chain/package-lock.json`, `tlog/go.sum`, `data_manifests/myenv_pip_freeze_2026-10-28.txt` |

## Not included

| Material | Reason |
|---|---|
| Lecture slides (images, PPTX) and transcripts | Restricted course material. Patient-identifier screening and the third-party image inventory are not complete |
| Raw VLM generations (`results/runs/**/generations`), canonical records (`results/e2e/store`, `results/provenance_v2/store`) | They contain model outputs derived from the restricted course material. The licence for item-level model output has not been reviewed |
| Embedding cache, equivalence-candidate examples | They embed or list model-output strings |
| The four evaluator output files, released evaluation packets, sealed pair key | Item-level lecture content. Hashes of the evaluator files are included |
| An externally supplied analysis of the evaluator outputs | It describes the outputs as a human evaluation, which is incorrect. The same agreement values are recomputed in `results/final_evidence/ai_evaluation/` |
| Model weights, caches, `node_modules`, build output, virtual environments | Not redistributable or not source |
| Run ledgers, session records, queue and progress logs, preflight records | Operational records holding host and path metadata. The aggregates derived from them are included |
| Sepolia testnet script and configuration | Never run. The study uses no public network |
| Operator-authorization record | An internal record. Only the empty template is included, and its test skips without the record |
| Inventory of the original course files and the source-integrity report | They list restricted files with server paths. The test and the 2 claim checks that read them skip or fail without them |
| Legacy-transfer tooling, internal review and planning documents, submission correspondence | Not part of the research implementation |
| Pilot, qualification and diagnostic runs | Superseded preparatory experiments, not reported |

## Hash-pinned files published unchanged

Some files are referenced by SHA-256 in the frozen configuration or in recorded results, for example:
- `configs/production_v2.json`;
- `scripts/run_inference.py`;
- `src/slidechain_rev/metrics.py`;
- `chain/lib/verifier.js`;
- `annotations/handbook.md`;
- several provenance JSON files.

They are published byte-identical so that the recorded hashes still verify. As a consequence, a few of them still contain research-server paths, and many records contain the recorded course identifier `course:medical-imaging:axis1-corpus-2025`, which is part of every record hash and subject key.

Recorded result files are likewise published as recorded. Scripts that are not hash-pinned were changed to read paths from environment variables instead (`.env.example`).

## Decisions still open (authors)

1. **Licence.** None has been chosen, so no `LICENSE` file is included. The Solidity file carries `SPDX-License-Identifier: MIT`. It is left unchanged because editing it would change the pinned code hash.
2. **Public visibility.** This repository is private until the authors approve otherwise.
3. **Slide content.** Patient-identifier screening and the third-party image inventory must be completed before any slide-derived item-level material can be released.
4. **Item-level model outputs.** A decision on model licences is needed (InternVL3 lists apache-2.0 plus a Qwen licence reference).
5. **Evaluator identities.** The AI systems that produced P01–P04 must be identified for the AI-use disclosure.
6. **Citation.** `CITATION.cff` will be added once the author list and DOI are final.
7. **Host name in recorded results.** The recorded host name `axis1` remains in pinned and recorded files. Decide whether this is acceptable for a public release.
