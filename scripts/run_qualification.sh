#!/usr/bin/env bash
# One-lecture qualification run (production runner, protocol candidate v1.1, max_new_tokens 1536).
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
EXP=${EXP:-qual_L18_v1_1}
LEC=${LEC:-18}
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
LOG=results/runs/$EXP/logs; mkdir -p "$LOG"
nvidia-smi > "$LOG/nvidia_smi_start.txt"; date -Is > "$LOG/started.txt"
( while true; do nvidia-smi --query-gpu=timestamp,index,memory.used,utilization.gpu,power.draw --format=csv,noheader >> "$LOG/gpu_trace.csv"; sleep 30; done ) & TRACE=$!
CUDA_VISIBLE_DEVICES=0,1,2 $PY -I scripts/run_inference.py --model OpenGVLab/InternVL3-14B --exp-id "$EXP" --lectures "$LEC" > "$LOG/internvl3_14b.log" 2>&1 &
( for M in Qwen/Qwen2-VL-7B-Instruct Qwen/Qwen3-VL-4B-Instruct llava-hf/llava-onevision-qwen2-7b-ov-hf; do
    CUDA_VISIBLE_DEVICES=3 $PY -I scripts/run_inference.py --model "$M" --exp-id "$EXP" --lectures "$LEC" > "$LOG/$(basename "$M").log" 2>&1
  done ) &
wait %2 %3
kill $TRACE
nvidia-smi > "$LOG/nvidia_smi_end.txt"; date -Is > "$LOG/finished.txt"
echo "qualification $EXP done"
