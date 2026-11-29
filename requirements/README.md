# Environments

| File | For | Python | GPU |
|---|---|---|---|
| `analysis.txt` | metric analysis, claim checks, independent recomputation, reconciliation, provenance-record and human-evaluation tooling, most tests | 3.10+ | no |
| `embedding.txt` | `scripts/embedding_matching_sensitivity.py`, `scripts/build_human_eval_pairs.py`, `tests/test_embedding_matching.py` | 3.10 | no (CPU fp32) |
| `inference.txt` | VLM inference (`scripts/run_inference.py`, `pilot_infer.py`, modality and sensitivity runs) | 3.10 | yes (CUDA 12.1) |

- **`analysis.txt`** lists only Pillow, which one test (`tests/test_modality_ablation.py`) uses. That test is skipped when Pillow is absent. Everything else in this group uses the standard library only.
- **`embedding.txt`** pins the versions in the environment that produced `results/analysis/embedding_sensitivity_v1/`, as recorded in its `provenance.json`. The models are pinned by revision in `configs/embedding_matching_sensitivity_v1.json`.
- **`inference.txt`** is the frozen pip list of the inference environment, `data_manifests/myenv_pip_freeze_2026-10-28.txt`. That file is hash-pinned in `configs/production_v2.json`, so it is referenced rather than copied. Installing the `+cu121` wheels needs `--extra-index-url https://download.pytorch.org/whl/cu121`. Model checkpoints are pinned by revision and weight SHA-256 in `configs/production_v2.json`; the weights are not distributed.

Node (Hardhat) and Go (transparency log) dependencies are locked in `chain/package-lock.json` and `tlog/go.sum`.
