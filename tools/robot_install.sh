#!/usr/bin/env bash
# Copy the onboard conversation to the K1 and set up its Python environments (notes/onboard_plan.md, step 1.6).
# Everything goes into ~/gesture_conv on the robot; the club's files aren't touched.
#
#   ROBOT=booster@<k1-ip> tools/robot_install.sh            # copy code + policy + library, set up environments
#   ROBOT=booster@<k1-ip> tools/robot_install.sh --keys     # also copy the API keys (speech/.env.robot, else .env)
#   tools/robot_install.sh --to-dir DIR                     # same, into a local folder (to test what gets sent)
#
# What goes over (~230 MB the first time, then only the code):
#   src/booster_mjlab/{gesture,deploy,robots/booster_k1}  the gesture planner (`gesture live --robot`)
#   policy/y1r48dhc.onnx                                  the planner reads its joint order and timing
#   data/library_v0.npz                                   the gesture library (220 MB; skipped if unchanged)
#   data/clips_v0.npz                                     the source clips the planner stitches (98 MB; `uv run gesture
#                                                         clip-pack` makes it; skipped if unchanged)
#   tools/ground_clip.py                                  the planner's foot lock uses its leg model
#   speech/                                               the speech loop (no runs/, no .env unless --keys)
#   tools/robot_conversation.sh                           starts everything on the robot
# Then on the robot: p2venv/ (planner: numpy scipy mujoco onnxruntime tyro) and speech/.venv (uv sync without the
# laptop's local models: no torch). booster_deploy's own scripts/sync_to_robot.sh copies the tracker side.
set -euo pipefail
cd "$(dirname "$0")/.."
HOST=${ROBOT:-}
DEST=${DEST:-gesture_conv}
POLICY=${POLICY:-logs/sim2sim/y1r48dhc/policy.onnx}
LIBRARY=${LIBRARY:-$HOME/robotics/data/gesture/library_v0.npz}
CLIPS=${CLIPS:-$HOME/robotics/data/gesture/clips_v0.npz}
SSH=(ssh -o ConnectTimeout=8 -o ControlMaster=auto -o ControlPath="/tmp/ssh-k1-%r@%h:%p" -o ControlPersist=120 "$HOST")

for f in "$POLICY" "$LIBRARY" "$CLIPS" speech/models/silero_vad.onnx speech/config.robot.toml; do
  [[ -f "$f" ]] || { echo "missing $f (clips: uv run gesture clip-pack)"; exit 1; }
done
# The clip pack must hold every clip the library and named_gestures.json use: rebuild it if either is newer.
if [[ "$LIBRARY" -nt "$CLIPS" || src/booster_mjlab/gesture/named_gestures.json -nt "$CLIPS" ]]; then
  echo "== clip pack older than the library or named gestures: rebuilding"
  uv run gesture clip-pack --library "$LIBRARY" --out "$CLIPS"
fi

pack() {  # code + policy as a tar stream, laid out as on the robot
  local stage; stage=$(mktemp -d)
  mkdir -p "$stage/src/booster_mjlab/robots" "$stage/policy" "$stage/speech" "$stage/tools"
  cp src/booster_mjlab/__init__.py "$stage/src/booster_mjlab/"
  cp -r src/booster_mjlab/gesture src/booster_mjlab/deploy "$stage/src/booster_mjlab/"
  cp -r src/booster_mjlab/robots/booster_k1 "$stage/src/booster_mjlab/robots/"
  cp "$POLICY" "$stage/policy/y1r48dhc.onnx"
  cp -r speech/src speech/models speech/pyproject.toml speech/uv.lock speech/config.toml speech/config.robot.toml \
    "$stage/speech/"
  cp tools/robot_conversation.sh tools/ground_clip.py "$stage/tools/"
  tar czf - -C "$stage" --exclude=__pycache__ .
  rm -rf "$stage"
}

setup_cmds='set -e
cd ~/'"$DEST"'
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  echo "== installing uv (Python package manager) into ~/.local/bin"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
echo "== planner environment (p2venv)"
[ -d p2venv ] || uv venv -q --python 3.12 p2venv
VIRTUAL_ENV=$PWD/p2venv uv pip install -q numpy scipy mujoco onnxruntime tyro
echo "== speech environment (no local models, no torch)"
(cd speech && uv sync -q --no-group local)
if ! ldconfig -p 2>/dev/null | grep -q libportaudio; then
  echo "!! libportaudio2 is missing: the speech loop cannot open the mic or speaker. Install it once:"
  echo "!!   sudo apt install libportaudio2"
fi
echo "== done: $(du -sh . | cut -f1) in ~/'"$DEST"'"'

if [[ "${1:-}" == "--to-dir" ]]; then
  dir=$(realpath -m "$2")
  mkdir -p "$dir/data"
  pack | tar xzf - -C "$dir"
  cp "$LIBRARY" "$dir/data/library_v0.npz"
  cp "$CLIPS" "$dir/data/clips_v0.npz"
  echo "copied to $dir; setting up environments there"
  bash -c "${setup_cmds//\~\/$DEST/$dir}"
  exit 0
fi

[[ -n "$HOST" ]] || { echo "set the K1's address: ROBOT=booster@<k1-ip> $0"; exit 1; }
"${SSH[@]}" true || { echo "can't reach $HOST: same network as the robot (cable, or campus network)?"; exit 1; }
[[ "$("${SSH[@]}" hostname)" != sigrobotics ]] || { echo "$HOST is the club GPU PC (sigrobotics), not the K1"; exit 1; }

echo "== copying code + policy to $HOST:~/$DEST"
pack | "${SSH[@]}" "mkdir -p ~/$DEST/data && tar xzf - -C ~/$DEST"
remote_size=$("${SSH[@]}" "stat -c %s ~/$DEST/data/library_v0.npz 2>/dev/null || echo 0")
if [[ "$remote_size" != "$(stat -c %s "$LIBRARY")" ]]; then
  echo "== copying the gesture library ($(du -h "$LIBRARY" | cut -f1))"
  scp -o ControlPath="/tmp/ssh-k1-%r@%h:%p" "$LIBRARY" "$HOST:$DEST/data/library_v0.npz"
fi
remote_size=$("${SSH[@]}" "stat -c %s ~/$DEST/data/clips_v0.npz 2>/dev/null || echo 0")
if [[ "$remote_size" != "$(stat -c %s "$CLIPS")" ]]; then
  echo "== copying the clip pack ($(du -h "$CLIPS" | cut -f1))"
  scp -o ControlPath="/tmp/ssh-k1-%r@%h:%p" "$CLIPS" "$HOST:$DEST/data/clips_v0.npz"
fi
if [[ "${1:-}" == "--keys" ]]; then
  keys=speech/.env.robot
  [[ -f "$keys" ]] || keys=speech/.env
  echo "== copying API keys from $keys (only readable by the robot's user)"
  "${SSH[@]}" "umask 077 && cat > ~/$DEST/speech/.env" < "$keys"
fi
"${SSH[@]}" "$setup_cmds"
echo "Next: booster_deploy side:  (cd ../booster_deploy && ROBOT=$HOST scripts/sync_to_robot.sh)"
echo "Then on the robot:          ~/$DEST/tools/robot_conversation.sh"
