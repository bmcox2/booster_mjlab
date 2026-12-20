#!/usr/bin/env bash
# On the K1: start the whole conversation in one tmux session called "conv" (notes/archive/onboard_plan.md).
#
#   ~/gesture_conv/tools/robot_conversation.sh
#
# Three tmux windows, named in the bar at the bottom (Ctrl-b then n = next window, Ctrl-b then 0 / 1 / 2 = that
# window; Ctrl-b then d leaves everything running, `tmux attach -t conv` comes back):
#   0 planner  `gesture live --robot`: gesture library + planner, writes the reference to /dev/shm
#   1 speech   the hands-free speech loop: K1 mic -> Groq Whisper -> LLM -> cloud TTS -> K1 speaker
#   2 tracker  booster_deploy's k1_gesture_live: press X (home pose) then A (policy) on the controller, or type
#              x then r in this window; Ctrl-C hands the robot back to Booster's Walking mode
# Order matters only for the speech loop, which waits for the planner. The tracker holds its pose until
# frames arrive, and fades in when they do.
#
#   ~/gesture_conv/tools/robot_conversation.sh --replay ctx_commands
# plays a recorded conversation instead (replay/<name>: the robot's replies with their voice and gestures; no mic,
# no internet, no speech loop). The first reply comes REPLAY_DELAY seconds (default 60) after the planner is up:
# press X, then A in the tracker window in that time. When the recording ends the tracker eases to standing.
#
# VOLUME (default 60, percent) sets the speaker. --no-tracker starts only the planner and the speech loop (to
# talk with the robot while Booster's own controller keeps it standing: no gestures).
# DEPLOY_DIR (default ~/booster_deploy_gesture) and DEPLOY_PY (default python3; the Python that ran
# k1_gesture_tracking on 2026-11-12) choose the tracker side; TRACKER_ARGS=--dry-run makes the tracker send nothing.
# Stop everything: Ctrl-C in the tracker window first (robot back to Walking), then  tmux kill-session -t conv
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
DEPLOY_DIR=${DEPLOY_DIR:-$HOME/booster_deploy_gesture}
DEPLOY_PY=${DEPLOY_PY:-python3}
ROS_SETUP=${ROS_SETUP:-/opt/booster/BoosterRos2Interface/install/setup.bash}
TRACKER_ARGS=${TRACKER_ARGS:-}           # extra deploy.py options, e.g. TRACKER_ARGS=--dry-run (sends nothing)
export PATH="$HOME/.local/bin:$PATH"

# Sound: find the USB mic and speaker, define the two devices the speech loop opens (tools/robot_audio.sh says
# why), and turn the speaker down (it is very loud at 100%).
source "$ROOT/tools/robot_audio.sh"
k1_audio_find
[[ -n "$MIC_CARD" ]] || echo "!! no XFM mic in /proc/asound/cards (it dropped off USB before: reboot)"
[[ -n "$SPEAKER_CARD" ]] || echo "!! no USB speaker card in /proc/asound/cards (set SPEAKER_CARD=<name in [brackets]>)"
k1_audio_conf "$ROOT/asound.k1.conf"
[[ -z "$SPEAKER_CARD" ]] || amixer -q -c "$SPEAKER_CARD" set PCM "${VOLUME:-60}%" || true
[[ "${1:-}" == "--no-tracker" || -d "$DEPLOY_DIR" ]] || { echo "no $DEPLOY_DIR: run booster_deploy's scripts/sync_to_robot.sh first"; exit 1; }
tmux has-session -t conv 2>/dev/null && { echo "already running: tmux attach -t conv (or tmux kill-session -t conv)"; exit 1; }

CLIP_PACK=$ROOT/data/clips_v0            # folder of .npy files, read memory-mapped (fast first frames)
[[ -d "$CLIP_PACK" ]] || CLIP_PACK=$ROOT/data/clips_v0.npz   # older install: the one-file pack
mkdir -p logs
REPLAY=()
if [[ "${1:-}" == "--replay" ]]; then
  [[ -d "$ROOT/replay/${2:-}" ]] || { echo "no recording '$ROOT/replay/${2:-}'; there are: $(ls "$ROOT/replay" 2>/dev/null | tr '\n' ' ')"; exit 1; }
  REPLAY=(--replay-session "$ROOT/replay/$2" --replay-delay-s "${REPLAY_DELAY:-60}")
  [[ -z "$SPEAKER_CARD" ]] || REPLAY+=(--replay-audio --replay-player "'aplay -q -D plughw:CARD=$SPEAKER_CARD,DEV=0'")
fi
tmux new-session -d -s conv -n planner \
  "PYTHONPATH=$ROOT/src GESTURE_CLIP_PACK=$CLIP_PACK $ROOT/p2venv/bin/python -m booster_mjlab.gesture.cli live --robot \
     --policy $ROOT/policy/y1r48dhc.onnx --library $ROOT/data/library_v0.npz --out-dir $ROOT/logs/gesture_live ${REPLAY[*]} \
     2>&1 | tee $ROOT/logs/planner.txt; echo 'planner stopped (Enter closes)'; read"
echo -n "waiting for the planner"
for _ in $(seq 120); do   # the library takes a while to load on the Orin
  curl -s -m 1 http://127.0.0.1:8765/health >/dev/null && break
  echo -n .; sleep 1
done
echo
curl -s -m 1 http://127.0.0.1:8765/health >/dev/null || { echo "planner didn't start: tmux attach -t conv"; exit 1; }

[[ ${#REPLAY[@]} -gt 0 ]] || tmux new-window -t conv -n speech \
  "cd $ROOT/speech && ALSA_CONFIG_PATH=$ALSA_CONFIG_PATH SPEECH_PROFILE=robot uv run --no-group local --no-group present-build python -m speech.loop --hands-free; \
   echo 'speech loop stopped (Enter closes)'; read"
if [[ "${1:-}" == "--no-tracker" ]]; then
  echo "no tracker (Booster's controller keeps the robot standing): talk to it; Ctrl-b d leaves it running"
  tmux select-window -t conv:speech
  exec tmux attach -t conv
fi
# The tracker talks to the robot through ROS 2: its setup file must be loaded in that shell first.
tmux new-window -t conv -n tracker \
  "cd $DEPLOY_DIR && { [ ! -f $ROS_SETUP ] || source $ROS_SETUP; } && $DEPLOY_PY scripts/deploy.py --task k1_gesture_live $TRACKER_ARGS; \
   echo 'tracker stopped (Enter closes)'; read"
tmux select-window -t conv:tracker
exec tmux attach -t conv
