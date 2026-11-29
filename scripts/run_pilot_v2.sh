#!/usr/bin/env bash
# Pilot v2 (confirmation): candidate frozen protocol, max_new_tokens=1536; InternVL3-14B on a fixed 3-GPU split.
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
EXP=${1:-pilot_v2_mnt1536}
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
LOG=results/pilot/$EXP/logs; mkdir -p "$LOG"
nvidia-smi > "$LOG/nvidia_smi_start.txt"
CUDA_VISIBLE_DEVICES=0,1,2 $PY -I scripts/pilot_infer.py --model OpenGVLab/InternVL3-14B --exp-id "$EXP" --max-new-tokens 1536 > "$LOG/internvl3_14b.log" 2>&1 &
( for M in Qwen/Qwen2-VL-7B-Instruct Qwen/Qwen3-VL-4B-Instruct llava-hf/llava-onevision-qwen2-7b-ov-hf; do
    CUDA_VISIBLE_DEVICES=3 $PY -I scripts/pilot_infer.py --model "$M" --exp-id "$EXP" --max-new-tokens 1536 > "$LOG/$(basename "$M").log" 2>&1
  done ) &
wait
nvidia-smi > "$LOG/nvidia_smi_end.txt"
echo "pilot $EXP done"
