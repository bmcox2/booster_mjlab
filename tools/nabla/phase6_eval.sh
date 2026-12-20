#!/usr/bin/env bash
# Phase 6 of notes/plans/nablamimic_plan.md on the club PC: a ∇PO K1 run vs y1r48dhc through our referee.
#
#   tools/nabla/phase6_eval.sh <run dir> [quality|curve|all]
#
# quality: the run's last checkpoint and y1r48dhc on heldout-val:v0 (with and without pushes) and val:v1, 50 rollouts
#          per clip (y1r48dhc rerun so both have the self-contact count).
# curve:   every checkpoint of the run on heldout-val, 10 rollouts per clip (training minutes in each checkpoint).
# Results in logs/eval/; summarize with tools/eval_summary.py. Run in tmux from the booster_mjlab checkout, GPU free.
set -euo pipefail
RUN=${1:?run directory, e.g. ~/bmcox2/nabla/runs/full_native_dr_1219}
WHAT=${2:-all}
source ~/bmcox2/.wandb_env
E=bmcox2-university-of-illinois-urbana-champaign
T=Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation
HV=$E/motion_upload/beat2-full-torso-heldout-val:v0
V1=$E/motion_upload/beat2-full-torso-val:v1
LAST=$(ls "$RUN"/ckpt/actor_*.npz | sort | tail -1)
ev() { nice -n 5 uv run eval-tracking --task $T "$@" 2>&1 | grep -v "^Module\|Warning" | tail -8; }

if [[ $WHAT == quality || $WHAT == all ]]; then
  echo "== quality: $LAST"
  ev --nabla-policy "$LAST" --registry-name $HV
  ev --nabla-policy "$LAST" --registry-name $HV --push
  ev --nabla-policy "$LAST" --registry-name $V1
  ev --wandb-run-path $E/mjlab/y1r48dhc --registry-name $HV
  ev --wandb-run-path $E/mjlab/y1r48dhc --registry-name $HV --push
  ev --wandb-run-path $E/mjlab/y1r48dhc --registry-name $V1
fi
if [[ $WHAT == curve || $WHAT == all ]]; then
  for c in $(ls "$RUN"/ckpt/actor_*.npz | sort); do
    [[ $(basename "$c") == actor_000000.npz ]] && continue
    echo "== curve: $c"
    ev --nabla-policy "$c" --registry-name $HV --num-rollouts 10 --out-dir logs/eval/curve
  done
fi
