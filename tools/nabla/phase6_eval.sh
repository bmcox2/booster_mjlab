#!/usr/bin/env bash
# Phase 6 of notes/plans/nablamimic_plan.md on the club PC: a ∇PO K1 run vs y1r48dhc through our referee.
#
#   tools/nabla/phase6_eval.sh <run dir> [quality|nabla|curve|sim2sim|all|allnabla]
#
# quality:  the run's last checkpoint and y1r48dhc on heldout-val:v0 (with and without pushes) and val:v1, 50 rollouts
#           per clip (y1r48dhc rerun so both have the self-contact count).
# nabla:    the same for the run's checkpoint only (y1r48dhc's results already there).
# curve:    every checkpoint of the run on heldout-val, 10 rollouts per clip (training minutes in each checkpoint).
# sim2sim:  Arm B (obs122) runs only: the last checkpoint as policy.onnx (tools/nabla/to_onnx.py) through sim2sim on
#           every heldout-val clip from standing, sensor delay 1 and 2 steps, pushes; y1r48dhc too if not done yet.
# all = quality + curve (+ sim2sim for Arm B); allnabla = nabla + curve (+ sim2sim for Arm B).
# Results in logs/eval/ (curve: logs/eval/curve/, sim2sim: logs/eval/sim2sim/). Run in tmux from the booster_mjlab
# checkout, GPU free.
set -euo pipefail
RUN=${1:?run directory, e.g. ~/bmcox2/nabla/runs/full_native_dr_1219}
WHAT=${2:-all}
source ~/bmcox2/.wandb_env
E=bmcox2-university-of-illinois-urbana-champaign
T=Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation
HV=$E/motion_upload/beat2-full-torso-heldout-val:v0
V1=$E/motion_upload/beat2-full-torso-val:v1
HV_FILE=artifacts/beat2-full-torso-heldout-val:v0/motion.npz
LAST=$(ls "$RUN"/ckpt/actor_*.npz | sort | tail -1)
VARIANT=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['task']['obs'])" "$RUN/policy_spec.json")
ev() { nice -n 5 uv run eval-tracking --task $T "$@" 2>&1 | grep -v "^Module\|Warning" | tail -8; }
has() { [[ " $WHAT " == *" $1 "* || $WHAT == all || ($WHAT == allnabla && $1 != quality) ]]; }

if has quality || has nabla; then
  echo "== quality: $LAST ($VARIANT)"
  ev --nabla-policy "$LAST" --registry-name $HV
  ev --nabla-policy "$LAST" --registry-name $HV --push
  ev --nabla-policy "$LAST" --registry-name $V1
fi
if has quality && [[ $WHAT != allnabla ]]; then
  ev --wandb-run-path $E/mjlab/y1r48dhc --registry-name $HV
  ev --wandb-run-path $E/mjlab/y1r48dhc --registry-name $HV --push
  ev --wandb-run-path $E/mjlab/y1r48dhc --registry-name $V1
fi
if has curve; then
  for c in $(ls "$RUN"/ckpt/actor_*.npz | sort); do
    [[ $(basename "$c") == actor_000000.npz ]] && continue
    echo "== curve: $c"
    ev --nabla-policy "$c" --registry-name $HV --num-rollouts 10 --out-dir logs/eval/curve
  done
fi
if has sim2sim && [[ $VARIANT == obs122 ]]; then
  OUT=logs/nabla/$(basename "$RUN")_$(basename "$LAST" .npz)
  uv run python tools/nabla/to_onnx.py "$LAST" --out "$OUT" --run-path "club:$RUN" 2>&1 | tail -1
  echo "== sim2sim: $OUT/policy.onnx"
  uv run python tools/nabla/sim2sim_batch.py --policy "$OUT/policy.onnx" --motion-file $HV_FILE \
    --label "$(basename "$RUN")_$(basename "$LAST" .npz)" --delays 1 2 --jobs 6
  if [[ ! -f logs/eval/sim2sim/y1r48dhc_motion.json ]]; then
    echo "== sim2sim: y1r48dhc"
    uv run python tools/nabla/sim2sim_batch.py --policy logs/sim2sim/y1r48dhc/policy.onnx --motion-file $HV_FILE \
      --label y1r48dhc --delays 1 2 --jobs 6
  fi
fi
