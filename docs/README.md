# Design and protocol documents

| Document | Status |
|---|---|
| `04_metrics_spec.md` | Semantic metric specification v1.0, frozen 2026-10-28 before any metric value was computed. It is implemented by `src/slidechain_rev/metrics.py` |
| `05_threat_model.md` | Threat model, trust anchors K0/K1, and adversaries for the five provenance backends |
| `06_contract_design.md` | Design of `VersionedProvenanceRegistry` v1.1, key derivation, test coverage, and the known design gaps (§8) |
| `12_frozen_protocol.md` | The VLM generation protocol. This document was written as a proposal; it was adopted unchanged as `configs/production_v2.json` (frozen 2026-10-29) |

**How to read these documents:**
- **Historical records.** They were written during the research. Cross-references such as `docs/08`, `docs/14`, `docs/20` or `docs/26` point to internal working notes of the research log, which are not part of this repository. The numbers that matter are in `results/final_evidence/`.
- **"Expert annotation."** Where these documents mention an "expert annotation protocol", they refer to a study that was planned but not run. The assessment actually performed consists of **four AI-generated semantic-assessment outputs reviewed by two researchers**. It reports agreement, not accuracy. See `results/final_evidence/ai_evaluation/ai_evaluator_methodology_and_provenance.md`.

**Further documents:**
- Trust assumptions, and which guarantees come from contract logic versus independent infrastructure: `results/final_evidence/provenance/provenance_protocol_and_trust_assumptions.md`.
- Methodological discrepancies and superseded values: `results/final_evidence/DISCREPANCY_REPORT.md`.
