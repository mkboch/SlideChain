# 12 — Proposed frozen inference protocol, v2 (PROPOSED — awaiting explicit GO after docs/14)

v1 of this document (commit 8f8fdfd) is superseded; the change log is in §3. **Metrics specification v1.0 is unchanged.**
The full 8,936-attempt run has **not** been started.

## 1. Protocol

| Element | Setting |
|---|---|
| Models (exact checkpoints) | `OpenGVLab/InternVL3-14B` @ `419aa10d2db7da6c64382ad3124f79a60cec42aa`; `Qwen/Qwen2-VL-7B-Instruct` @ `eed13092ef92e448dd6875b2a00151bd3f7db0ac`; `Qwen/Qwen3-VL-4B-Instruct` @ `ebb281ec70b05090aa6165b016eac8ec08e71b17`; `llava-hf/llava-onevision-qwen2-7b-ov-hf` @ `0d50680527681998e456c7b78950205bedd8a068` |
| Hashes | all 18 safetensors shards SHA-256-verified against HF LFS blob names; every config/tokenizer/processor/chat-template file SHA-256 recorded (`data_manifests/pilot_checkpoints.json`; embedded in every run session file) |
| Tokenizer / processor / chat template | from the same snapshot revision (no separate revisions exist). Processor classes as loaded: Qwen2/Qwen3 → `Qwen2VLImageProcessorFast`; LLaVA → `LlavaOnevisionImageProcessor` (slow); InternVL → official `dynamic_preprocess` (448 px, max_num 12, thumbnail) + `AutoTokenizer(use_fast=False)` + remote-code `conversation.py` template `internvl2_5` |
| Loading | local snapshot path, `HF_HUB_OFFLINE=1`; InternVL `trust_remote_code=True` from the pinned snapshot |
| Environment | Python 3.10.19 (inference environment, `requirements/inference.txt`), torch 2.5.1+cu121, transformers 5.0.0.dev0 @ `f065e402…`, cuDNN 9.1.0, driver 610.43.02, 4× RTX A5000 |
| Precision | bf16 (all models; LLaVA weights stored fp16) |
| Parallelism | no tensor parallelism. InternVL3-14B: pipeline-style layer split over 3 GPUs (official `split_model` layout, vision tower + embeddings + head on GPU 0); others: single GPU. Batch size 1 |
| Attention | SDPA (HF models); eager (InternVL; flash_attn not installed) |
| Prompt | `configs/prompt_spec_v1_1.json` (system + one user text per task; identical across models); message layout [system], [user: image, text] via each model's official chat template; fully rendered prompt stored per generation |
| Image preprocessing | **native/official** per model (sensitivity study: docs/16) |
| Decoding | greedy: `do_sample=False`, `num_beams=1`, `temperature/top_p/top_k=None` (vendor sampling defaults overridden), `repetition_penalty=1.0`, `use_cache=True` (InternVL sets it internally) |
| Output limit | `max_new_tokens=1536`. Qualification (L18, 440 gens): longest EOS-terminated answer 1,187 tokens, 3/421 > 1,024, 0 > 1,280; all 19 limit hits degenerate (loops / runaway evidence) (docs/14 §4) |
| Stopping | first EOS of the model (`<|im_end|>` family per generation_config / InternVL template sep); stop reason logged (`eos` / `length`) |
| Seeds | `torch.manual_seed(20261028)` + `cuda.manual_seed_all` before every generation; `cudnn.deterministic=True`, `benchmark=False` |
| Answer extraction | generated token ids separated from input ids at the token level (asserted); special tokens stripped; parser-v2.1 removes at most one code fence; no repair, no reconstruction |
| Outcome layers (each recorded separately) | (1) harness success; (2) complete (EOS) vs truncated (limit); (3) syntactically valid JSON; (4) schema-valid container; (5) items of permitted category/predicate; (6) transcript-grounded items and evidence-in-transcript; (7) semantic correctness = **not_assessed** (requires expert annotation). Empty valid extraction (`ok_empty`) is a success, never a failure |
| Recovery policy | no automatic retries (greedy reproduces). Interrupted attempts (no `end` in ledger) are re-run as attempt n+1 and reported separately from first attempts; generation errors are final records; any later retry is a separately declared experiment |
| Runner | `scripts/run_inference.py` (run-inference-1.0.0), append-only fsync'd ledger, atomic writes, `scripts/audit_ledger.py` after every run |
| Records for registration | `src/slidechain_rev/provenance_record.py` (canonical-json-v1), one stream per slide × model; on-chain commitments inputs/model/prompt/code |

## 2. Known limitations carried into the full run

Visual-token budgets differ ~7× across models (docs/16). LLaVA does not follow the closed predicate vocabulary (v1.1 reduces but does not remove
violations). Greedy repetition loops occur and are recorded as truncated failures. The dev transformers build is pinned by commit but not a release.
No constrained decoding: grammar-constrained JSON (e.g. outlines/xgrammar) would need new packages and must be validated on all four models first.
It is proposed as a separate sensitivity study, not as primary.

## 3. Change log vs draft v1 (8f8fdfd)

| # | Change | Reason / evidence |
|---|---|---|
| 1 | Prompt spec v1 → **v1.1**: predicate definitions + "omit if no predicate fits"; concepts unchanged | 5-slide check: predicate violations InternVL 14→10, Qwen2-VL 8→0, Qwen3-VL 2→3, LLaVA 33→21 (`results/runs/predcheck_v1_1/v1_vs_v1_1_triples.csv`) |
| 2 | Pilot harness → production runner with ledger/resume/atomic writes and git/prompt/config hashes per session | directive §2–3; resume test passed (docs/14 §6) |
| 3 | parser-v2.0 → **v2.1**: layered status fields, item-cap and duplicate flags (statuses unchanged) | directive §2 |
| 4 | Processor fast/slow classes made explicit | transformers 5.0.0.dev0 loads Qwen fast processors although the checkpoints were saved with slow ones (library warning) |
| 5 | Tensor/pipeline parallel layout stated (InternVL 3-GPU layer split) | pilot OOM on 2 GPUs |
| 6 | Outcome-layer definitions and recovery policy made normative | directive §2 |
| — | max_new_tokens 1536, greedy, bf16, native preprocessing | unchanged; length distribution in docs/14 §4 supports 1,536 (1,024 would truncate 3 complete LLaVA answers) |

## 4. Qualification findings carried into the full run (docs/14 §5)

No protocol change follows from the qualification run: changing prompt or decoding after seeing outputs would be outcome tuning.
Recorded model properties: Qwen2-VL concepts 14/55 truncated (loops); Qwen2-VL triples 41 % duplicate items; predicate violations
18–60 % across models; confidence values partly template echoes (0.0) and **not** an analysis variable; LLaVA ignores the item cap.
