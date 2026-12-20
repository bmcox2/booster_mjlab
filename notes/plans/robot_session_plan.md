# Robot session plan: first live conversation on the K1

Written 2026-11-17 for the next robot session (then targeted for Thursday 2026-11-19; **that session never happened**:
this is still the plan for whenever the robot is next available. Re-run `tools/robot_install.sh` first: the speech
loop has changed since, e.g. barge-in; the robot stays half-duplex until `plans/barge_in_plan.md` B4). Goal: **a 5-minute spoken conversation
on the floor, the K1's own mic and speaker, gestures in sync, no fall, no manual restarts.**

What is already known from 2026-11-12 (4 floor runs, no falls): SSH, `sync_to_robot.sh`, `deploy.py`, the X / A
buttons, the policy `y1r48dhc` on real motors, Ctrl-C handing back to Walking. **New this time:** the mic and speaker
used from Python, internet calls from the robot, and the reference coming live from a second program instead of a
clip file. The stages below add those one at a time, so a problem points at one new thing.

**[LAPTOP]** = a terminal on the laptop. **[ROBOT]** = an SSH window (`ssh k1`), running on the K1's computer.

**Stop rules (any stage):** Ctrl-C in the tracker window at once on buzzing or shaking joints (ankles first), a joint
pressing into its stop, a sudden jump, or the robot leaning and not coming back. Someone other than you is on the
e-stop: if SSH drops, your Ctrl-C can't reach the robot. Don't go to the next stage until the cause is understood.

## The three programs

```
K1 mic ─► speech loop ─► Groq Whisper ─► Claude Haiku ─► Cartesia voice ─► K1 speaker
               │ each piece of the reply, with the moment it will play
               ▼
        gesture planner ─► 50 reference poses per second, in shared memory (/dev/shm)
                                        ▼
        tracker (deploy.py --task k1_gesture_live): policy y1r48dhc ─► motors
```

`~/gesture_conv/tools/robot_conversation.sh` starts all three in **tmux** (a terminal that keeps running if SSH
drops, with several windows in one). Window names are in the bar at the bottom: `planner`, `speech`, `tracker`.
Keys: **Ctrl-b then n** = next window; **Ctrl-b then d** = leave it running and return to the normal prompt
(`tmux attach -t conv` goes back in).

What the tracker does by itself (rehearsed on the simulated robot):

| Situation | The robot |
|---|---|
| Speech loop crashes, or the internet drops | keeps standing with small idle motion; restart the speech window |
| Planner stops or crashes | holds its pose 0.5 s, eases to the home pose over 2 s, stands |
| Ctrl-C in the tracker window | back to Booster's Walking controller (stands) |
| Trunk more than 60° from the reference | safety stop: **limp** (Damping). This is why the gantry comes first |

---

## Before leaving (laptop, 15 min)

1. Laptop charged + charger, USB-C Ethernet adapter + cable, phone for filming, this page open.
2. Cartesia (the voice) has credit left: check the usage page of your Cartesia account. The robot has no offline
   voice; if Cartesia fails it falls back to Groq Orpheus (100 requests/day on the free tier).
3. Optional, 5 min: one last conversation in sim with the mic, `tools/live_test.sh` (the robot runs the same planner
   and speech code).
4. [LAPTOP] set the robot's address once per terminal (the IP can change: the Booster app shows it; over the cable
   it is `booster@192.168.10.102`):
   ```
   export ROBOT=booster@10.193.195.162
   ```

## Stage 1. Look (5 min, changes nothing)

Robot on, standing in Booster's controller or resting. [LAPTOP]
```
cd ~/projects/booster-mjlab
tools/robot_probe.sh
```
It prints the clock, memory, disk, network round trips to the three cloud services, the sound cards, and records 4 s
from the mic. Lines starting with `!!` are problems, repeated under `== Result`. The usual ones:

| `!!` line | Fix |
|---|---|
| clock is off | [LAPTOP] `date +%s` → [ROBOT] `sudo date -s @<that number>` (the K1 has no clock battery; a wrong date breaks every internet call) |
| no XFM mic | reboot the robot (the mic dropped off USB on 2026-11-12), probe again |
| `libportaudio2` / `tmux` missing | [ROBOT] `sudo apt install libportaudio2 tmux` |
| can't reach `https://api...` | robot not on IllinoisNet → phone hotspot |
| tracker Python not `OK` | [LAPTOP] `(cd ../booster_deploy && scripts/sync_to_robot.sh --check)` lists the environments; use the one marked OK as `DEPLOY_PY=<env>/bin/python` in the stages below |

**Pass:** `no problems found`, or only "not installed yet" lines.

## Stage 2. Install (10 min the first time, 1 min after)

[LAPTOP]
```
tools/robot_install.sh --keys                              # planner + speech + library + API keys -> ~/gesture_conv
(cd ../booster_deploy && scripts/sync_to_robot.sh)         # tracker -> ~/booster_deploy_gesture
tools/robot_probe.sh --sound                               # again; --sound plays 4 s of beeps on the K1 at 60%
```
The first install copies ~330 MB and downloads the Python packages on the robot (needs its internet).
Changed code on the laptop later? Run the same two commands again; only the changes are copied.

**Pass:** you heard the beeps from the robot; under `What the speech loop sees`, the last two lines read
`input device: k1_mic` and `output device: k1_speaker` (or another name, as long as there is no `!!`); the quiet
mic recording is well below the level when you talk (copy in `logs/robot_probe/<time>/`, play with `ffplay`).

## Stage 3. Talk, no gestures (10 min)

The robot stands in Booster's own controller; our tracker is not started. This tests mic → cloud → speaker alone.
[ROBOT]
```
~/gesture_conv/tools/robot_conversation.sh --no-tracker
```
The first start downloads one small model (Smart Turn, decides when you have finished a sentence). When the
`speech` window prints `(listening...)`, talk from about 1 m: 5 turns ("Hi, who are you?", "Can you wave?", ...).
End: [ROBOT] Ctrl-b d, then `tmux kill-session -t conv`.

**Pass:** it hears you from 1 m with the motors on, replies come out of the K1 within ~2 s, and it never answers
its own voice.

| Problem | Try |
|---|---|
| Too loud / too quiet | `VOLUME=45 ~/gesture_conv/tools/robot_conversation.sh --no-tracker` |
| It answers itself | raise `echo_tail_ms` (to 500–800) in `~/gesture_conv/speech/config.robot.toml` (`nano <file>`), restart |
| "No usable input device" | `cat /proc/asound/cards`; reboot if the XFM line is gone |
| Replies slow (> 3 s) | same file: uncomment the two `[llm]` lines (Groq: faster, less smart), restart |
| Cuts you off mid-sentence | note it and go on; tune `[vad]` later |

## Stage 4. One canned clip (5 min, known from 2026-11-12)

Confirms the tracker side is unchanged before anything live. Floor with the harness, or gantry. [ROBOT]
```
cd ~/booster_deploy_gesture && source /opt/booster/BoosterRos2Interface/install/setup.bash
python3 scripts/deploy.py --task k1_gesture_tracking --motion tasks/gesture_tracking/motions/ayana_0_11_11_t8-23.npz
```
**X**, then **A** within ~2 s (keyboard: `x`, `r`). After the end hold, Ctrl-C → Walking.

**Pass:** looks like 2026-11-12: smooth, feet still, no buzzing.

## Stage 5. Live tracker, dry run (5 min, sends nothing)

The live task reads the robot and the planner's frames, runs the policy, and sends **nothing**; the robot stays in
Booster's controller. [ROBOT]
```
TRACKER_ARGS=--dry-run ~/gesture_conv/tools/robot_conversation.sh --replay ctx_commands
```
In the `tracker` window press **A** (`r`), wait until the `planner` window has replayed its 7 replies (you hear
them: "hi", a wave, hands up, pointing; about 1.5 min in all), Ctrl-C in the tracker window, then:
```
tmux kill-session -t conv
cd ~/booster_deploy_gesture && python3 scripts/check_dry_run.py $(ls -t logs/dry_run_*.npz | head -1)
```
**Pass:** `loop period median 20.0 ms`, `RESULT: no problems found`, and the tracker window showed
`attached` → `fade_in` → `tracking`. (`hold (torn)` followed by `tracking (blip)` now and then is normal: one
frame was read while being written, and the next one is used.) A loop period well above 20 ms means the Orin is too
busy with three programs: stop and note the numbers (the planner's piece sizes and the policy's thread count are
the knobs; we fix that at home).

## Stage 6. Gantry: recorded replies, voice + gestures (10 min)

First time the live reference moves the real robot. No mic, no internet. On the gantry add
`TRACKER_ARGS="--exit-mode damping"` (limp at Ctrl-C instead of Walking). [ROBOT]
```
TRACKER_ARGS="--exit-mode damping" ~/gesture_conv/tools/robot_conversation.sh --replay ctx_commands
```
You have 60 s after the planner is up (`REPLAY_DELAY=90` for more): in the `tracker` window press **X**, then **A**.
The robot blends into small idle motion over 2 s; then the replies play with their gestures. When the recording
ends the robot eases to the home pose; Ctrl-C in the tracker window; `tmux kill-session -t conv`. Film it.

**Watch:** gestures start with the words (wave on "hi", both arms up on "hands up"); arms stop cleanly, no jerks at
the joins between gestures; ankles quiet. The library has a few forward bows (trunk up to ~20° in the reference,
followed without trouble in sim): on the gantry, see how the hips and ankles take them.

**Pass:** nothing from the stop rules, and after the run
`python3 scripts/check_run.py $(ls -t logs/run_*.npz | head -1)` shows the loop at 20 ms and arm tracking error
around 3° (2026-11-12: 3.0°, simulated rehearsal: 3.4°).

Repeat with `--replay ctx_script` (8 conversational replies, ~2 min) if the first looked right.

## Stage 7. Gantry: the real conversation (10 min)

[ROBOT]
```
TRACKER_ARGS="--exit-mode damping" ~/gesture_conv/tools/robot_conversation.sh
```
`tracker` window: **X**, **A**. Then talk for 2 minutes; the standard lines are in `notes/guides/live_test_script.md`.

Then the failure test, still on the gantry: go to the `planner` window (Ctrl-b n) and press Ctrl-C.
**Expected:** the robot holds, eases to the home pose within ~3 s and stands; the speech loop keeps talking
without gestures. Ctrl-C in the tracker window, `tmux kill-session -t conv`.

**Pass:** gestures in time with the voice, mic still alive after 2 minutes of arm motion (it dropped off USB under
motion once), the planner-stop test ends standing.

## Stage 8. Floor (20 min)

Slack harness, spotter, e-stop held. Robot standing in Booster's controller. Default exit mode (Walking). [ROBOT]
```
~/gesture_conv/tools/robot_conversation.sh
```
**X**, then **A within ~2 s**. Conversation for **5 minutes**. If clean, a second run of **10 minutes**.
End each run: Ctrl-C in the `tracker` window first (robot → Walking), then `tmux kill-session -t conv`. Film both.

**Pass = the goal:** 5 minutes, no fall, no restarts, gestures in sync.

## Stage 9 (if time). The ∇Mimic tracker, Arm B (15 min; added 2026-12-20)

The ∇Mimic-trained tracker (W&B `rx07jnc3`, `checkpoints/nabla_obs122.onnx`, already copied by `sync_to_robot.sh`) takes
`y1r48dhc`'s exact 122 inputs, so it runs in the same tasks with `--checkpoint`. In simulation it tracks 2–3× tighter
(heldout-val hands 1.56 vs 3.82 cm; `plans/nablamimic_plan.md`). The only new thing here is the policy, so run it
after `y1r48dhc` has done the same steps, and compare `check_run.py` side by side.

1. **[ROBOT]** Dry run on a known clip (Stage 4's): `python scripts/deploy.py --task k1_gesture_tracking --checkpoint checkpoints/nabla_obs122.onnx --dry-run`, then `check_dry_run.py`. Expect one CHECK: on the fake robot its first target was 0.32 rad from the right elbow-yaw joint (`y1r48dhc` 0.18); harmless there, but watch the first second.
2. **Gantry**, same clip, `--exit-mode damping`. Watch the ankles: on the fake robot its ankle-roll torque RMS was 1.9–2.7 N m vs `y1r48dhc`'s 1.0–1.5.
3. **Floor**, same clip; then the live task: `TRACKER_ARGS="--checkpoint checkpoints/nabla_obs122.onnx" tools/robot_conversation.sh` (passed straight to `deploy.py`).

Rehearsed 2026-12-20 on `scripts/fake_robot.py`: clip `ayana_0_15_15_t75-95` from standing, no fall, joints head / arms / legs
1.1 / 1.8 / 1.2 deg vs `y1r48dhc` 4.5 / 3.5 / 1.7; live replay of `speech/runs/2026-12-08_18-14-45` (2 min, 11 turns) no fall,
0.9 / 1.2 / 0.9 deg vs 2.5 / 3.5 / 1.5, tilt max 9.5 vs 8.1 deg.

## Wrap-up (5 min)

[LAPTOP]
```
D=~/projects/booster-mjlab/logs/robot_$(date +%F); mkdir -p $D
scp -r "$ROBOT:booster_deploy_gesture/logs" $D/tracker_logs
scp -r "$ROBOT:gesture_conv/logs" $D/planner_logs
scp -r "$ROBOT:gesture_conv/speech/runs" $D/speech_runs
(cd ../booster_deploy && for f in $D/tracker_logs/run_k1_gesture_live_*.npz; do uv run --project ../booster-mjlab python scripts/check_run.py $f; done)
```
Plus the phone videos. Note per stage: passed / stopped and why. At home: `/log-session`.

## If something goes wrong

| You see | Likely | Do |
|---|---|---|
| `already running: tmux attach -t conv` | a session from before | `tmux kill-session -t conv` (after Ctrl-C in its tracker window) |
| `planner didn't start` | missing file or package | `tmux attach -t conv`, read the `planner` window; usually `tools/robot_install.sh` again |
| Tracker: "Waiting for first '/low_state' message" forever | ROS setup not found, or another program holds the robot | `ls /opt/booster/BoosterRos2Interface/install/setup.bash`; else `ROS_SETUP=<path>` before the command |
| Tracker: import error (onnxruntime / torch) | wrong Python | `DEPLOY_PY=<env from --check>/bin/python` before the command |
| Tracker stays at `hold`, never `fade_in` | planner not writing frames | `planner` window: is it running? `ls -la /dev/shm/k1_gesture_reference` |
| Robot gestures but no voice | speaker device | Stage 2's `--sound` probe; `SPEAKER_CARD=<name in brackets from /proc/asound/cards>` before the command |
| Voice but the robot idles through replies | speech loop can't reach the planner | `speech` window shows a `[gesture]` warning: start order; restart the session |
| Gestures clearly late (> 0.5 s after the words) | Orin slow at planning | note the `planning ... ms` numbers in the `planner` window; continue if stable |
| Speech window: 401 / authentication | keys not copied | [LAPTOP] `tools/robot_install.sh --keys` |
| Speech window: certificate error | robot clock wrong | Stage 1's clock fix |
| Mic gone mid-run | USB dropout | reboot; if it repeats, tell the lead (cable) and use a USB conference mic |
| Safety stop (robot limp) | trunk > 60° from the reference | back to the gantry; copy the logs; note what it was doing |

## Not tested before the session (the honest list)

- The real mic and speaker through Python on the robot (device names and sample rates are handled by a fallback
  list and Stage 1–2 show which one was taken).
- Three programs at once on the Orin's CPU (laptop: planner 6.7 s to start, ~1 GB RAM, planning 0.15–0.4 s per
  piece; expect several times slower). Stage 5 measures it with nothing at risk.
- The speech loop with a live mic against `gesture live --robot` (only recorded sessions were replayed into the
  simulated robot; the cloud path was tested from the robot's slim install).
- Echo: the loop mutes the mic while it talks, so it shouldn't hear itself, but the K1's speaker is next to its
  mics.
