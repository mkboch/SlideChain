#!/usr/bin/env bash
# Modality ablation v1 queue (configs/modality_ablation_v1.json) under the 2-GPU cap: GPUs 0 and 1 only; GPUs 2 and 3 untouched.
# InternVL3-14B is not scheduled (3-GPU protocol). One model process per GPU, never two on one GPU, never a GPU used by others.
#   GPU 0: Qwen2-VL-7B (all 4 conditions), then LLaVA-OV M_combined, M_image_only
#   GPU 1: Qwen3-VL-4B (all 4 conditions), then LLaVA-OV M_transcript_only, M_blank_image
# Each (condition, model) has its own exp dir and ledger, so the LLaVA split across GPUs cannot collide. The frozen runner resumes.
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
pgrep -f "scripts/run_(production|sensitivity|inference|modality_ablation)\.py" >/dev/null && { echo "SlideChain inference still running; refusing"; exit 1; }
for g in 0 1; do
  u=$(nvidia-smi -i $g --query-gpu=uuid --format=csv,noheader)
  nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader | grep -q "$u" && { echo "GPU $g busy; refusing"; exit 1; }
done
LOG=results/runs/modality_v1/logs; mkdir -p $LOG
QWEN2=Qwen/Qwen2-VL-7B-Instruct; QWEN3=Qwen/Qwen3-VL-4B-Instruct; LLAVA=llava-hf/llava-onevision-qwen2-7b-ov-hf
ALL="M_combined M_image_only M_transcript_only M_blank_image"

run() {  # gpu model condition
  case $1 in 0|1) ;; *) echo "GPU $1 outside the 2-GPU cap"; return 1;; esac
  local u; u=$(nvidia-smi -i $1 --query-gpu=uuid --format=csv,noheader)
  if nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader | grep -q "$u"; then
    echo "$(date -u +%FT%TZ) skip $3__$(basename $2) gpu $1 busy" >> $LOG/queue.txt; return 1; fi
  local name; name="$3__$(basename $2)"
  echo "$(date -u +%FT%TZ) start $name gpu=$1" >> $LOG/queue.txt
  CUDA_VISIBLE_DEVICES=$1 $PY -I scripts/run_modality_ablation.py --condition $3 --model $2 >> $LOG/$name.log 2>&1
  echo "$(date -u +%FT%TZ) end $name rc=$?" >> $LOG/queue.txt
}
echo "$(date -u +%FT%TZ) modality queue start (GPUs 0,1 only)" >> $LOG/queue.txt
( for c in $ALL; do run 0 $QWEN2 $c; done; run 0 $LLAVA M_combined; run 0 $LLAVA M_image_only ) &
( for c in $ALL; do run 1 $QWEN3 $c; done; run 1 $LLAVA M_transcript_only; run 1 $LLAVA M_blank_image ) &
wait
echo "$(date -u +%FT%TZ) modality queue finished" >> $LOG/queue.txt
