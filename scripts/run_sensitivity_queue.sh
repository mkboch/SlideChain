#!/usr/bin/env bash
# Sensitivity/reproducibility GPU queue (docs/21). Runs ONLY after the production queue has ended: refuses while run_production.py
# is alive, while any GPU compute process exists, or if prod_v2 has no queue_end event with status complete.
# Lane A: InternVL3-14B on GPUs 0-2 (all conditions), then Qwen3-VL on GPU 0 and Qwen2-VL on GPU 1 in parallel.
# Lane B: LLaVA-OV on GPU 3 (all conditions).
# Each (condition, model) is one process over the pre-registered sample (configs/sensitivity_sample_v1.json); the frozen runner's
# ledger/resume policy applies, so re-running this script resumes. Logs: results/runs/sens_v1/logs/.
set -u
# Superseded on 2026-10-30 by the 2-GPU cap (scripts/run_sensitivity_queue_2gpu.sh, docs/25); this script uses all 4 GPUs.
[ "${SLIDECHAIN_ALLOW_4GPU:-0}" = 1 ] || { echo "2-GPU cap in force: use scripts/run_sensitivity_queue_2gpu.sh"; exit 1; }
cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"
export HF_HOME="${HF_HOME:?set HF_HOME to the local model cache}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONWARNINGS=ignore
pgrep -f "scripts/run_production.py" >/dev/null && { echo "production queue still running; refusing"; exit 1; }
[ -n "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader)" ] && { echo "GPU compute processes present; refusing"; exit 1; }
grep -q '"event": "queue_end".*"status": "complete"\|"status": "complete".*"event": "queue_end"' results/runs/prod_v2/scheduler.jsonl \
  || { echo "production not complete; refusing"; exit 1; }
SAMPLE=configs/sensitivity_sample_v1.json
LOG=results/runs/sens_v1/logs; mkdir -p $LOG
LECS=$(seq 1 23)
INTERNVL=OpenGVLab/InternVL3-14B; QWEN2=Qwen/Qwen2-VL-7B-Instruct; QWEN3=Qwen/Qwen3-VL-4B-Instruct; LLAVA=llava-hf/llava-onevision-qwen2-7b-ov-hf
CORE_CONDS="replay B1_matched_medium B2_low prompt_v1_1p"
SAMP_CONDS="sample_T07_seed1 sample_T07_seed2 sample_T07_seed3"

run() {  # gpus model condition subset
  local name; name="$3__$(basename $2)__$4"
  echo "$(date -u +%FT%TZ) start $name gpus=$1" >> $LOG/queue.txt
  CUDA_VISIBLE_DEVICES=$1 $PY -I scripts/run_sensitivity.py --condition $3 --model $2 --lectures $LECS --sample $SAMPLE --subset $4 \
    >> $LOG/$name.log 2>&1
  echo "$(date -u +%FT%TZ) end $name rc=$?" >> $LOG/queue.txt
}
model_all() {  # gpus model
  for c in $CORE_CONDS; do
    $PY -I -c "import sys;sys.path.insert(0,'scripts');import run_sensitivity as R;sys.exit(0 if '$2' in R.CONDITIONS['$c'] else 1)" && run $1 $2 $c core
  done
  for c in $SAMP_CONDS; do run $1 $2 $c sampling_subset; done
}
( model_all 0,1,2 $INTERNVL; ( model_all 0 $QWEN3 ) & ( model_all 1 $QWEN2 ) & wait ) &
( model_all 3 $LLAVA ) &
wait
echo "$(date -u +%FT%TZ) queue finished" >> $LOG/queue.txt
