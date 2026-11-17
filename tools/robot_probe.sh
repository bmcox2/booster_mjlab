#!/usr/bin/env bash
# Look at the K1 before a conversation session: clock, memory, network, sound cards, what is installed.
# Changes nothing on the robot except (with --sound) the speaker volume. Run it from the laptop:
#
#   ROBOT=booster@<k1-ip> tools/robot_probe.sh            # quiet: reads + a 4 s mic recording
#   ROBOT=booster@<k1-ip> tools/robot_probe.sh --sound    # also plays 4 s of beeps on the K1's speaker while the
#                                                         # mic records (how loud the robot hears itself)
#   tools/robot_probe.sh --local                          # the same checks on this machine (to test the script)
#
# Output is also saved, with the recordings, in logs/robot_probe/<time>/. Lines starting with "!!" need a look;
# they are repeated at the end.
set -euo pipefail
cd "$(dirname "$0")/.."
HOST=${ROBOT:-}
SOUND=0; LOCAL=0
for a in "$@"; do
  case "$a" in
    --sound) SOUND=1 ;;
    --local) LOCAL=1 ;;
    *) echo "unknown option $a"; exit 1 ;;
  esac
done
OUT=logs/robot_probe/$(date +%F_%H-%M-%S)
mkdir -p "$OUT"

body() {  # the script that runs on the robot: robot_audio.sh's functions, then the checks
  cat tools/robot_audio.sh
  cat <<'EOF'
set -u
export PATH="$HOME/.local/bin:$PATH"
CONV=${CONV:-$HOME/gesture_conv}
DEPLOY=${DEPLOY:-$HOME/booster_deploy_gesture}
WAVS=${WAVS:-$HOME/probe_wavs}
PROBLEMS=()
bad() { echo "!! $*"; PROBLEMS+=("$*"); }
have() { command -v "$1" >/dev/null 2>&1; }

echo "== Machine"
echo "$(hostname): $(uname -m), $(. /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-?}"), up $(uptime -p 2>/dev/null | sed 's/^up //')"
[[ "$(hostname)" == sigrobotics ]] && bad "this is the club GPU PC (sigrobotics), not the K1"
now=$(date +%s); off=$(( now - LAPTOP_EPOCH ))
echo "clock: $(date '+%F %T'), ${off#-} s $([[ $off -lt 0 ]] && echo behind || echo ahead of) the laptop"
# No clock battery on the K1: a wrong date makes every https call (STT, LLM, TTS) fail its certificate check.
[[ ${off#-} -gt 120 ]] && bad "clock is off by ${off#-} s: on the robot run  sudo date -s @\$(date +%s)  with the laptop's epoch (laptop: date +%s)"

echo; echo "== Compute"
echo "cores: $(nproc)   load (1 / 5 / 15 min): $(cut -d' ' -f1-3 /proc/loadavg)"
free -h | sed -n '1,2p'
avail_mb=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
[[ $avail_mb -lt 2500 ]] && bad "only ${avail_mb} MB of memory available (planner ~1 GB, speech ~0.4 GB, tracker ~1 GB)"
echo "disk: $(df -h ~ | tail -1 | awk '{print $4 " free of " $2}')"
free_mb=$(df -m ~ | tail -1 | awk '{print $4}')
[[ $free_mb -lt 2000 ]] && bad "only ${free_mb} MB of disk free (the install needs ~1 GB)"
echo "busiest processes (% of one core):"
ps -eo pcpu,pmem,comm --sort=-pcpu | sed -n '2,7p' | sed 's/^/  /'
for z in /sys/class/thermal/thermal_zone*/temp; do
  [[ -r $z ]] && printf '  %s %s C\n' "$(cat "${z%temp}type" 2>/dev/null)" "$(( $(cat "$z") / 1000 ))"
done 2>/dev/null | head -4

echo; echo "== Tools"
for t in tmux curl aplay arecord amixer; do have $t && echo "$t: yes" || bad "$t is not installed (sudo apt install $([[ $t == a* ]] && echo alsa-utils || echo $t))"; done
have uv && echo "uv: $(uv --version)" || echo "uv: not yet (robot_install.sh installs it into ~/.local/bin)"
if ldconfig -p 2>/dev/null | grep -q libportaudio; then echo "libportaudio2: yes"
else bad "libportaudio2 is missing (the speech loop can't open the mic or speaker): sudo apt install libportaudio2"; fi
ROS=/opt/booster/BoosterRos2Interface/install/setup.bash
[[ -f $ROS ]] && echo "ROS 2 setup: $ROS" || bad "no $ROS (the tracker needs it; ask the lead where it is)"
printf 'tracker Python (system python3): '
python3 -c "import onnxruntime, torch, numpy, yaml, evdev; print('OK  onnxruntime', onnxruntime.__version__, '| numpy', numpy.__version__)" 2>&1 | tail -1

echo; echo "== Installed"
if [[ -d $CONV ]]; then
  echo "$CONV: $(du -sh "$CONV" 2>/dev/null | cut -f1)"
  for f in p2venv/bin/python speech/.venv/bin/python policy/y1r48dhc.onnx data/library_v0.npz data/clips_v0/dof_pos.npy tools/robot_conversation.sh; do
    [[ -e $CONV/$f ]] && echo "  $f: yes" || bad "$CONV/$f is missing: run tools/robot_install.sh again"
  done
  if [[ -f $CONV/speech/.env ]]; then
    echo "  API keys in speech/.env: $(sed -n 's/^\([A-Z_]*\)=..*/\1/p' "$CONV/speech/.env" | tr '\n' ' ')"
    for k in GROQ_API_KEY ANTHROPIC_API_KEY CARTESIA_API_KEY; do
      grep -q "^$k=." "$CONV/speech/.env" || bad "$k is not in $CONV/speech/.env (tools/robot_install.sh --keys)"
    done
  else bad "no $CONV/speech/.env: copy the API keys with  tools/robot_install.sh --keys"; fi
else echo "$CONV: not installed yet (tools/robot_install.sh --keys)"; fi
if [[ -d $DEPLOY ]]; then
  for f in tasks/gesture_tracking/gesture_live.py tasks/gesture_tracking/shared_reference.py checkpoints/y1r48dhc.onnx; do
    [[ -e $DEPLOY/$f ]] && echo "  $(basename "$DEPLOY")/$f: yes" || bad "$DEPLOY/$f is missing: run booster_deploy's scripts/sync_to_robot.sh again"
  done
else echo "$DEPLOY: not installed yet (booster_deploy: scripts/sync_to_robot.sh)"; fi
pgrep -af 'deploy.py|gesture.cli|speech.loop' | grep -v pgrep | sed 's/^/  already running: /' || true

echo; echo "== Network (time for one https round trip; the keys aren't used)"
for url in https://api.anthropic.com https://api.groq.com https://api.cartesia.ai; do
  times=()
  for _ in 1 2 3; do
    t=$(curl -s -o /dev/null -m 8 -w '%{time_total}' "$url" 2>/dev/null) || t=fail
    times+=("$t")
  done
  echo "  $url: ${times[*]} s"
  [[ " ${times[*]} " == *" fail "* ]] && bad "can't reach $url (internet? clock? try a phone hotspot)"
done

echo; echo "== Sound cards"
cat /proc/asound/cards
k1_audio_find
[[ -n $MIC_CARD ]] && echo "mic: card '$MIC_CARD'" || bad "no XFM mic in /proc/asound/cards (it dropped off USB on 2026-11-12: reboot the robot)"
[[ -n $SPEAKER_CARD ]] && echo "speaker: card '$SPEAKER_CARD'" || bad "no USB speaker card found (set SPEAKER_CARD=<name in the [brackets] above>)"
if have fuser; then
  held=$(fuser -v /dev/snd/pcm* 2>&1 | grep -v '^ *USER' | grep -v '^$' || true)
  [[ -n $held ]] && { echo "programs holding a sound device right now:"; echo "$held" | sed 's/^/  /'; } || echo "no program is holding a sound device"
fi
if have pactl; then
  pactl info 2>/dev/null | grep -E 'Server Name|Default Sink|Default Source' | sed 's/^/  PulseAudio /' || echo "  PulseAudio: not answering"
fi
[[ -n $SPEAKER_CARD ]] && amixer -c "$SPEAKER_CARD" get PCM 2>/dev/null | grep -o '\[[0-9]*%\]' | head -1 | sed 's/^/speaker volume (PCM): /'

level() {  # level FILE: loudness of a 16-bit WAV in dBFS (0 = loudest possible, -60 = very quiet)
  python3 - "$1" <<'PY'
import array, math, sys, wave
w = wave.open(sys.argv[1]); a = array.array("h", w.readframes(w.getnframes()))
if not a: print("empty"); raise SystemExit
rms = math.sqrt(sum(x * x for x in a) / len(a)) / 32768; peak = max(abs(x) for x in a) / 32768
db = lambda x: 20 * math.log10(max(x, 1e-6))
print(f"{len(a) / w.getframerate():.1f} s, loudness {db(rms):.0f} dBFS, peak {db(peak):.0f} dBFS")
PY
}
mkdir -p "$WAVS"; rm -f "$WAVS"/*.wav
if [[ -n $MIC_CARD ]] && have arecord; then
  echo; echo "== Mic recording, 4 s, nothing playing (stay quiet, or talk from 1 m to see your level)"
  if arecord -q -D "plughw:CARD=$MIC_CARD,DEV=0" -d 4 -f S16_LE -r 16000 -c 1 "$WAVS/mic_quiet.wav" 2>"$WAVS/err.txt"; then
    echo "  $(level "$WAVS/mic_quiet.wav")"
  else bad "arecord could not open the mic: $(head -1 "$WAVS/err.txt")"; fi
fi
if [[ $SOUND == 1 && -n $MIC_CARD && -n $SPEAKER_CARD ]]; then
  echo; echo "== Speaker test: 4 s of beeps at ${VOLUME:-60}% while the mic records"
  amixer -q -c "$SPEAKER_CARD" set PCM "${VOLUME:-60}%" || true
  python3 - "$WAVS/beeps.wav" <<'PY'
import array, math, sys, wave
sr = 24000; a = array.array("h")
for i in range(4 * sr):
    t = i / sr; on = (t % 0.5) < 0.3            # 0.3 s beeps, 0.2 s gaps, alternating 440 / 660 Hz
    f = 440 if int(t / 0.5) % 2 == 0 else 660
    a.append(int(9000 * math.sin(2 * math.pi * f * t)) if on else 0)
w = wave.open(sys.argv[1], "w"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(a.tobytes())
PY
  arecord -q -D "plughw:CARD=$MIC_CARD,DEV=0" -d 5 -f S16_LE -r 16000 -c 1 "$WAVS/mic_while_playing.wav" 2>/dev/null &
  rec=$!
  sleep 0.5
  aplay -q -D "plughw:CARD=$SPEAKER_CARD,DEV=0" "$WAVS/beeps.wav" 2>"$WAVS/err.txt" || bad "aplay could not open the speaker: $(head -1 "$WAVS/err.txt")"
  wait $rec || true
  [[ -f $WAVS/mic_while_playing.wav ]] && echo "  mic while the speaker plays: $(level "$WAVS/mic_while_playing.wav")"
  echo "  (did you hear beeps from the robot? The mic level here vs the quiet one = how loud the robot hears itself;"
  echo "   the speech loop mutes the mic while it talks, so this only matters for barge-in later)"
fi

if [[ -x $CONV/speech/.venv/bin/python ]]; then
  echo; echo "== What the speech loop sees (devices, and which open at its sample rates)"
  k1_audio_conf "$CONV/asound.k1.conf"
  (cd "$CONV/speech" && SPEECH_PROFILE=robot .venv/bin/python -m speech.audio --devices 2>&1 | grep -v '^ALSA lib\|^Expression\|^Cannot connect\|jack' | sed 's/^/  /')
  (cd "$CONV/speech" && SPEECH_PROFILE=robot .venv/bin/python - 2>&1 <<'PY' | grep -v '^ALSA lib\|^Expression\|^Cannot connect\|jack' | sed 's/^/  /'
from speech.audio import find_device
from speech.config import load_config
cfg = load_config()["audio"]
for kind in ("input", "output"):
    try:
        find_device(cfg[f"{kind}_device"], kind)
    except SystemExit as e:
        print("!!", e)
PY
  ) | tee "$WAVS/devices.txt"
  grep -q '^  !!' "$WAVS/devices.txt" && PROBLEMS+=("the speech loop found no usable mic or speaker (see the device list above)")
fi

echo; echo "== Result"
if [[ ${#PROBLEMS[@]} == 0 ]]; then echo "no problems found"
else for p in "${PROBLEMS[@]}"; do echo "!! $p"; done; fi
EOF
}

if [[ $LOCAL == 1 ]]; then
  # Run from a file, not from a pipe: arecord / aplay / curl would otherwise read the rest of the script as input.
  body > "$OUT/probe_script.sh"
  LAPTOP_EPOCH=$(date +%s) SOUND=$SOUND WAVS=$PWD/$OUT CONV=${CONV:-$HOME/gesture_conv} bash "$OUT/probe_script.sh" 2>&1 < /dev/null | tee "$OUT/probe.txt"
  rm -f "$OUT/probe_script.sh"
  echo; echo "saved in $OUT/"
  exit 0
fi

[[ -n "$HOST" ]] || { echo "set the K1's address: ROBOT=booster@<k1-ip> $0   (or --local)"; exit 1; }
SSH=(ssh -o ConnectTimeout=8 -o ControlMaster=auto -o ControlPath="/tmp/ssh-k1-%r@%h:%p" -o ControlPersist=120 "$HOST")
"${SSH[@]}" true || { echo "can't reach $HOST: same network as the robot (cable, or campus network)?"; exit 1; }
body | "${SSH[@]}" "cat > /tmp/k1_probe.sh"
"${SSH[@]}" "LAPTOP_EPOCH=$(date +%s) SOUND=$SOUND bash /tmp/k1_probe.sh < /dev/null; rm -f /tmp/k1_probe.sh" 2>&1 | tee "$OUT/probe.txt"
scp -q -o ControlPath="/tmp/ssh-k1-%r@%h:%p" "$HOST:probe_wavs/*.wav" "$OUT/" 2>/dev/null || true
echo; echo "saved in $OUT/ (recordings: ffplay -nodisp -autoexit $OUT/mic_quiet.wav)"
