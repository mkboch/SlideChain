#!/usr/bin/env bash
# Pilot v1: 5 slides x 4 models x 2 tasks = 40 generations. GPUs chosen after checking nvidia-smi at launch.
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
EXP=${1:-pilot_v1}
MNT=${2:-1024}
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
LOG=results/pilot/$EXP/logs; mkdir -p "$LOG"
nvidia-smi > "$LOG/nvidia_smi_start.txt"
CUDA_VISIBLE_DEVICES=0,1 $PY -I scripts/pilot_infer.py --model OpenGVLab/InternVL3-14B --exp-id "$EXP" --max-new-tokens "$MNT" > "$LOG/internvl3_14b.log" 2>&1 &
CUDA_VISIBLE_DEVICES=2 $PY -I scripts/pilot_infer.py --model Qwen/Qwen2-VL-7B-Instruct --exp-id "$EXP" --max-new-tokens "$MNT" > "$LOG/qwen2_vl_7b.log" 2>&1 &
( CUDA_VISIBLE_DEVICES=3 $PY -I scripts/pilot_infer.py --model Qwen/Qwen3-VL-4B-Instruct --exp-id "$EXP" --max-new-tokens "$MNT" > "$LOG/qwen3_vl_4b.log" 2>&1
  CUDA_VISIBLE_DEVICES=3 $PY -I scripts/pilot_infer.py --model llava-hf/llava-onevision-qwen2-7b-ov-hf --exp-id "$EXP" --max-new-tokens "$MNT" > "$LOG/llava_ov_7b.log" 2>&1 ) &
wait
nvidia-smi > "$LOG/nvidia_smi_end.txt"
echo "pilot $EXP done"
