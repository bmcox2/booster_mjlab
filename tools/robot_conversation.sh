#!/usr/bin/env bash
# On the K1: start the whole conversation in one tmux session called "conv" (notes/onboard_plan.md).
#
#   ~/gesture_conv/tools/robot_conversation.sh
#
# Three windows (switch with Ctrl-b then the number; leave everything running with Ctrl-b d):
#   1 planner  `gesture live --robot`: gesture library + planner, writes the reference to /dev/shm
#   2 speech   the hands-free speech loop: K1 mic -> Groq Whisper -> LLM -> cloud TTS -> K1 speaker
#   3 tracker  booster_deploy's k1_gesture_live: press X (home pose) then A (policy) here or on the controller;
#              Ctrl-C hands the robot back to Booster's Walking mode
# Order matters only for the speech loop, which waits for the planner. The tracker holds its pose until
# frames arrive, and fades in when they do.
#
# DEPLOY_DIR (default ~/booster_deploy_gesture) and DEPLOY_PY (default python3; the Python that ran
# k1_gesture_tracking on 2026-11-12) choose the tracker side.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
DEPLOY_DIR=${DEPLOY_DIR:-$HOME/booster_deploy_gesture}
DEPLOY_PY=${DEPLOY_PY:-python3}
export PATH="$HOME/.local/bin:$PATH"

grep -q XFM /proc/asound/cards || echo "!! no XFM mic in /proc/asound/cards (it dropped off USB before: reboot)"
[[ -d "$DEPLOY_DIR" ]] || { echo "no $DEPLOY_DIR: run booster_deploy's scripts/sync_to_robot.sh first"; exit 1; }
tmux has-session -t conv 2>/dev/null && { echo "already running: tmux attach -t conv (or tmux kill-session -t conv)"; exit 1; }

mkdir -p logs
tmux new-session -d -s conv -n planner \
  "PYTHONPATH=$ROOT/src GESTURE_CLIP_PACK=$ROOT/data/clips_v0.npz $ROOT/p2venv/bin/python -m booster_mjlab.gesture.cli live --robot \
     --policy $ROOT/policy/y1r48dhc.onnx --library $ROOT/data/library_v0.npz --out-dir $ROOT/logs/gesture_live \
     2>&1 | tee $ROOT/logs/planner.txt; echo 'planner stopped (Enter closes)'; read"
echo -n "waiting for the planner"
for _ in $(seq 60); do
  curl -s -m 1 http://127.0.0.1:8765/health >/dev/null && break
  echo -n .; sleep 1
done
echo
curl -s -m 1 http://127.0.0.1:8765/health >/dev/null || { echo "planner didn't start: tmux attach -t conv"; exit 1; }

tmux new-window -t conv -n speech \
  "cd $ROOT/speech && SPEECH_PROFILE=robot uv run --no-group local python -m speech.loop --hands-free; \
   echo 'speech loop stopped (Enter closes)'; read"
tmux new-window -t conv -n tracker \
  "cd $DEPLOY_DIR && $DEPLOY_PY scripts/deploy.py --task k1_gesture_live; echo 'tracker stopped (Enter closes)'; read"
tmux select-window -t conv:tracker
exec tmux attach -t conv
