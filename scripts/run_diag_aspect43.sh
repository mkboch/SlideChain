#!/usr/bin/env bash
# Bounded 4:3 infrastructure compatibility check (docs/18 §4). Frozen runner and prompt spec, unchanged; Lecture 3 (960x720) slides
# 10 (longest transcript) and 25 (median transcript), chosen by transcript size only. Output goes to results/runs/diag_aspect43_L3,
# which is NOT part of the production dataset or ledger (production L3 is generated separately under prod_v2/L3).
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
OUT=results/runs/diag_aspect43_L3; mkdir -p $OUT/logs
run() { CUDA_VISIBLE_DEVICES=$1 $PY -I scripts/run_inference.py --model "$2" --exp-id diag_aspect43_L3 --lectures 3 --slides 10 25 \
        > $OUT/logs/$(basename $2).log 2>&1; echo "$2 rc=$?" >> $OUT/logs/rc.txt; }
run 0,1,2 OpenGVLab/InternVL3-14B &
( run 3 Qwen/Qwen2-VL-7B-Instruct; run 3 Qwen/Qwen3-VL-4B-Instruct; run 3 llava-hf/llava-onevision-qwen2-7b-ov-hf ) &
( while sleep 5; do nvidia-smi --query-gpu=timestamp,index,memory.used,utilization.gpu --format=csv,noheader >> $OUT/logs/gpu.csv; done ) &
MON=$!
wait %1 %2
kill $MON
