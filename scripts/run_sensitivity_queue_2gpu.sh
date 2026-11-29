#!/usr/bin/env bash
# Sensitivity queue under the 2-GPU cap (2026-10-30 instruction: SlideChain uses at most 2 GPUs; GPUs 2 and 3 released).
# Same conditions, wrapper, sample and frozen runner as scripts/run_sensitivity_queue.sh; only placement differs:
#   GPU 0: Qwen3-VL-4B (all its pre-registered conditions);  GPU 1: Qwen2-VL-7B (all its pre-registered conditions).
# InternVL3-14B is NOT scheduled: the frozen protocol fixes a 3-GPU layer split (docs/12 item 5; 2-GPU split OOMed in the
# pilot, docs/10), so its remaining conditions are deferred (docs/25). LLaVA-OV is complete.
# Refuses if any SlideChain inference is running or if GPU 0 or GPU 1 hosts any compute process (never shares a GPU with others).
set -u
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
pgrep -f "scripts/run_(production|sensitivity|inference)\.py" >/dev/null && { echo "SlideChain inference still running; refusing"; exit 1; }
for g in 0 1; do
  u=$(nvidia-smi -i $g --query-gpu=uuid --format=csv,noheader)
  nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader | grep -q "$u" && { echo "GPU $g busy; refusing"; exit 1; }
done
SAMPLE=configs/sensitivity_sample_v1.json
LOG=results/runs/sens_v1/logs; mkdir -p $LOG
LECS=$(seq 1 23)
QWEN2=Qwen/Qwen2-VL-7B-Instruct; QWEN3=Qwen/Qwen3-VL-4B-Instruct
CORE_CONDS="replay B1_matched_medium B2_low prompt_v1_1p"
SAMP_CONDS="sample_T07_seed1 sample_T07_seed2 sample_T07_seed3"

run() {  # gpu model condition subset
  case $1 in 0|1) ;; *) echo "GPU $1 outside the 2-GPU cap"; return 1;; esac
  local name; name="$3__$(basename $2)__$4"
  echo "$(date -u +%FT%TZ) start $name gpus=$1" >> $LOG/queue.txt
  CUDA_VISIBLE_DEVICES=$1 $PY -I scripts/run_sensitivity.py --condition $3 --model $2 --lectures $LECS --sample $SAMPLE --subset $4 \
    >> $LOG/$name.log 2>&1
  echo "$(date -u +%FT%TZ) end $name rc=$?" >> $LOG/queue.txt
}
model_all() {  # gpu model
  for c in $CORE_CONDS; do
    $PY -I -c "import sys;sys.path.insert(0,'scripts');import run_sensitivity as R;sys.exit(0 if '$2' in R.CONDITIONS['$c'] else 1)" && run $1 $2 $c core
  done
  for c in $SAMP_CONDS; do run $1 $2 $c sampling_subset; done
}
echo "$(date -u +%FT%TZ) queue_2gpu start (GPUs 0,1 only)" >> $LOG/queue.txt
( model_all 0 $QWEN3 ) &
( model_all 1 $QWEN2 ) &
wait
echo "$(date -u +%FT%TZ) queue_2gpu finished" >> $LOG/queue.txt
