# K1 Co-Speech Gesture Project: Run Log

October 2026 (setup → BEAT2 tracker → deploy prep): `notes/archive/log_2026-10.md`. Newest entry last; open work in "Next" at the bottom.

## 2026-11-05: deploy audit against the club's `booster_deploy`

Analysis only, no code changed, nothing trained. Full findings: **`notes/deploy_audit.md`**. Reference clone at `~/projects/booster_deploy` (`main` `9a677ad`, `hoi-dev` `295ce53`).

**Results**
- Verdict: **needs config fixes on `y1r48dhc`**, not deployable as-is. `1de2pner` needs retraining (it observes `motion_anchor_pos_b` and `base_lin_vel`)
- Found run **`y1r48dhc`** (`deploy-nse-train-ab`, No-State-Estimation task, `train-ab:v0`, 6k it, finished 2026-10-29, not logged here until now). `policy.onnx`: `obs [1, 122]` → `actions [1, 22]`, normalizer baked in, no history. **No eval or sim2sim from standing yet**
- `booster_deploy` `main` has `tasks/beyond_mimic/`, a K1 motion-tracking task: use it as the playback template and `mjlab_velocity` as the config template. Not reusable unchanged: Isaac joint order (`sim_joint_names`), 119 inputs (no `projected_gravity`), action scale from `K1_CFG` (arms 0.875 vs 0.35)
- `K1_CFG` mismatches to override: default pose, Kp/Kd (training head 4/0.25, arms 20/2, legs 80/4, ankles 50/2), effort limits, `prepare_mode`. Matches: joint order by position, 50 Hz, 50 fps clips, link masses and inertias
- Real K1 bags on `hoi-dev` (`/low_state`, 500 Hz): home pose in the expected order and signs. **Ankles are physically parallel, but the interface is serial**: drive motors match `parallel_ankle_ik.py` to ~1 mrad. Keep training serial
- `tests/test_deploy.py`: 2 passed

**Open risk**
- How the firmware applies ankle `kp`/`kd`. Per motor, at the home pose, ankle roll would be 12.7 / 0.51 instead of the trained 50 / 2, far outside the ±20% randomization, and that could force a retrain. Ask the lead or test on the gantry (`deploy_audit.md`)

**Sim2sim from standing** (`y1r48dhc` `policy.onnx`, plain MuJoCo, 15 held-out clips, CPU; table in `deploy_audit.md`)
- **0 falls in 225 runs**, hands 3.05–3.11 cm, drift ~5 cm: with prepare-pose hold, actuator lag up to 40 ms, sensor delay, pushes, and the ankle what-ifs
- **The old `sim2sim` default fell (15/15 at ~0.75 s), an artifact:** `--settle-s` 1.0 held home at the policy's gains and the robot tipped 22° before the policy started. Default changed to 0 in `scripts/sim2sim.py`. Checked with the CLI on 3 clips that used to fall (no falls; Stewart with 40 ms delay + pushes 3/3); `tests/test_deploy.py` still passes
- Ankle what-ifs (gains if applied per motor, linkage inertia and torque, home-pose values in the serial model): no falls, action rate up about a third. Lowers the retrain risk without removing it
- Quick-check sweep scripts were scratch only, not in the repo

**Eval: `y1r48dhc` vs `1de2pner`** (`model_5999`, `heldout-val:v0`, club GPU, `tools/eval_summary.py`)

| group | `1de2pner` | `y1r48dhc` |
|---|---|---|
| all | 194/194, 3.46 cm | 193/194, 3.82 cm |
| tier A | 162/162, 3.39 | 161/162, 3.76 |
| tier B | 32/32, 4.48 | 32/32, 4.55 |
| ayana | 47/47, 3.75 | 47/47, 4.23 |
| kieks | 31/31, 3.07 | 30/31 (99.9% of rollouts), 3.81 |
| li | 28/28, 3.47 | 28/28, 3.80 |
| nidal | 44/44, 3.34 | 44/44, 2.88 |
| stewart | 30/30, 3.52 | 30/30, 4.51 |
| yingqing | 14/14, 4.13 | 14/14, 4.81 |

- Dropping the two sim-only inputs cost 0.36 cm of hand error overall (~10%) and one clip with a failed rollout. Stewart is worst (+1.0 cm); Nidal improved
- `kieks_0_9_9_t19-38`: 1/50 failed, at 0.52 s (`ee_body_pos`), so near the start. The lead-in on the robot avoids the eval's jittered start

**Eval on `val:v1`** (472 clips, ~5 min each on the club GPU; `1de2pner` rerun, its older `val` numbers were on `v0`)

| group | `1de2pner` | `y1r48dhc` |
|---|---|---|
| all | 466/472, 99.5% of rollouts, 4.39 cm | 468/472, 99.3%, 4.57 cm |
| tier A | 281/282, 3.97 | 281/282, 4.25 |
| tier B | 185/190, 5.48 | 187/190, 5.40 |

- Hand error +0.18 cm (~4%). Speakers vary: worst Kexin (2.77 → 4.26) and Katya (4.31 → 5.89); several improve (Zhao, Lawrence, Goto, Solomon, Scott, Lu, Jorge)
- `y1r48dhc` failures, all `ee_body_pos`:

| clip | `y1r48dhc` failed | `1de2pner` failed | first failure |
|---|---|---|---|
| `solomon_0_13_13_t29-40_shift` | 50/50 | 50/50 | ~10.2 s, both |
| `solomon_0_16_16_t19-23_shift` | 50/50 | 50/50 | ~3.1 s, both |
| `solomon_0_16_16_t59-67_shift` | 50/50 | 10/50 | ~7.7 s, both |
| `lawrence_0_12_12_t26-38` | 6/50 | 7/50 | 0.08 s, both |

- The clips look like the problem: both policies first fail at the same moment on all four. `t59-67` is new to the notes and `y1r48dhc` handles it worse (50/50 vs 10/50). `solomon_0_12_12_t58-77_shift`, in the older watch list, isn't in `val:v1`
- `1de2pner` alone also failed 1/50 on `solomon_0_14_14_t0-15_shift` and `lawrence_0_12_12_t65-72_shift`
- **Decision: `y1r48dhc` `model_5999` is the deployment candidate.** No retrain needed from these evals

**Demo clip candidates** (held-out Tier A; arm motion from the local `heldout-val` file)
- Lowest hand error is a poor way to pick: the 25 lowest-error clips of the 72 that pass 50/50 with foot tilt ≤ 10° are mostly quiet Nidal and Kieks clips (hand speed above 0.4 m/s < 5% of the time for most). The strongest motion (Ayana, Yingqing) often exceeds `Right_Elbow_Yaw`'s real limit, by up to 0.19 rad
- Shortlist, none tested with `eval-tracking --push` yet:

| clip | length | mean hand speed | hands fast | over limit | `eval-tracking` |
|---|---|---|---|---|---|
| `ayana_0_15_15_t75-95` | 19.9 s | 0.20 m/s | 26% | 0.006 rad, 4% of frames | 50/50, 3.1 cm, tilt 8.9° |
| `ayana_0_11_11_t8-23` | 15.2 s | 0.16 m/s | 20% | none | 50/50, 3.1 cm, tilt 6.6° |
| `ayana_0_9_9_t52-69` | 17.2 s | 0.22 m/s | 30% | none | not checked (outside the top 25) |

- Sim from standing, 6 candidates incl. `ayana_0_16_16_t15-30`, `yingqing_0_9_9_t48-59`, `kieks_0_14_14_t18-35`: repo MuJoCo 72 runs (lag 25/40 ms, pushes, ankle what-ifs), 0 falls; `booster_deploy` controller 12 runs (0/40 ms command lag), 0 falls, targets never clamped. `ayana_0_16_16_t15-30` dropped: a torque limit reached on ~14% of steps (others 1–3%; which joint not checked)
- Audio: only 5 Scott takes are downloaded (`wave16k/`), so these clips have no audio on disk yet

**Deploy task** (`~/projects/booster_deploy`, local branch `gesture-tracking`, not committed; guide: `docs/k1_gesture_deploy.md` there)
- `tasks/gesture_tracking/`: task `k1_gesture_tracking`. Observation order from the ONNX metadata, training gains, no joint remapping, lead-in + end hold, heading alignment, targets clamped to `k1.xml` limits, tilt safety stop, `exit_mode="damping"`. `scripts/deploy.py` and `render_video.py` got `--motion`
- This repo: `tools/export_deploy_clip.py` (one clip per file, with joint and body names), `tools/make_deploy_golden.py` (numbers from `booster_mjlab.deploy` for the task's tests)
- Tests: `tests/test_gesture_tracking.py` 2 passed: observation (1e-5) and reference match `booster_mjlab.deploy`
- Refuses at startup: 128-input `1de2pner`, velocity `baseline.onnx`, combined motion file, `K1_CFG` default gains, wrong default pose
- `booster_deploy`'s `MujocoController` on `K1_22dof.xml` (ground friction 0.4, condim 1, unlike training), 3 held-out clips, each with 0 / 20 / 40 ms command lag: 9/9 no falls, drift ≤ 5 cm, max trunk tilt 11.6° (`li` Tier B)
- Not tested: the real-robot controller path (needs ROS and the robot); parallel-ankle model (the `ParallelAnkle` code is on `hoi-dev`)
- Decided: the ankle `kp`/`kd` question is deferred; keep trained gains and deal with it if bring-up shows a problem

## 2026-11-08: dry-run mode and demo audio

**Audio**
- Downloaded 4 BEAT2 takes' audio (`H-Liu1997/BEAT2`, same source as the motion): `21_ayana_0_15_15`, `21_ayana_0_11_11`, `21_ayana_0_9_9`, `27_yingqing_0_9_9`
- `tools/export_deploy_clip.py --audio`: writes `<clip>.wav` (16-bit, 16 kHz), the exact segment span from `segments.json`. Lengths match the motion to 0.01 s
- Clips + audio for the 4 candidates in `booster_deploy/tasks/gesture_tracking/motions/` (gitignored)
- Dubbed sim videos: `logs/videos/<clip>_audio.mp4` (sim2sim from standing, audio delayed 3 s for the lead-in). 4/4 no falls, hands 2.2–3.1 cm

**`booster_deploy` (branch `gesture-tracking`, not committed yet)**
- `deploy.py --audio <wav>`: plays it with `aplay` on the machine running the policy, starting at the clip's first frame (checked in MuJoCo: frame 150, after the 3 s lead-in). A missing player prints a warning and the motion continues
- `deploy.py --dry-run` (robot only): reads `/low_state` and runs the policy, but never publishes `/joint_ctrl` and never changes the robot's mode. Logs every step to `logs/dry_run_<task>_<time>.npz`
- `scripts/check_dry_run.py`: loop timing, stale `/low_state`, trunk tilt, joint limits, and the gap between the first 0.1 s of targets and the joints
- Tested without a robot, using faked ROS / `booster_interface` modules and simulated `/low_state` at 500 Hz: 0 publishes and 0 mode-change calls, 50 Hz loop (p99 22 ms), log written. Correct wiring: first targets ≤ 0.22 rad, passes. Left/right shoulder roll swapped: 1.18 rad, flagged
- Not tested on the robot; the real ROS path runs for the first time at bring-up

**Demo clip ranking** (watched the dubbed videos): 1. `ayana_0_9_9_t52-69`, 2. `ayana_0_15_15_t75-95`, 3. `yingqing_0_9_9_t48-59`, 4. `ayana_0_11_11_t8-23`
- The top pick has no `eval-tracking` numbers checked yet (it wasn't in the top-25 list), so it needs the normal eval and the `--push` eval before the robot. Couldn't ssh to the club GPU today
- `logs/videos/*_audio.mp4` also matches the older `0j0flpxj_scott_audio.mp4` / `s5cdzms7_scott_audio.mp4`, which play in the same loop

## 2026-11-08: speech loop v0 (speech_plan step 1) + first benchmarks

**Setup**
- `speech/`: own uv project (Python 3.12). `uv sync`; Groq key in `speech/.env` (gitignored). Stages `speech.audio|stt|llm|tts`, the loop `speech.loop`, voice sampler `speech.voices`; each reads/writes files in `speech/runs/<session>/turn_NN/` and runs alone on saved files. Usage: `speech/README.md`
- Models: STT faster-whisper `small.en` int8 on CPU; LLM Groq `openai/gpt-oss-20b` (reasoning low) via the OpenAI-compatible API; TTS Kokoro-82M on CPU, voice **`bm_daniel`** (picked from the 13 English male voices)
- Audio: laptop mic + laptop speakers through PipeWire (`config.toml` device `pipewire` = the choice in Settings → Sound)

**Results**
- Step 1 exit criteria met: 6-turn spoken conversation with history, every artifact opens, LLM/voice switch in `config.toml`
- Wait per turn ~3.5–6 s: STT 1.6–2.2 s, LLM 0.2–0.4 s, TTS 1.5–3.9 s (grows with reply length)
- Benchmarks (`speech/bench/stt.py`, `tts.py`; tables in `notes/speech_bench.md`): **Groq whisper-large-v3 0.29 s median vs local small.en 1.58 s, and better**; all 3 Groq LLMs < 0.5 s to the whole reply; Kokoro first sentence ~1.0 s at 4 threads (faster than the default 14). Streamed estimate with Groq STT: ~2 s; the rest must come from TTS + end-of-turn

**Problems & fixes**
- AirPods silent on playback once their mic was used (Bluetooth call mode, HFP mSBC) → laptop mic + speakers
- faster-whisper 1.2.1 broke on `av` 19 (`metadata_errors`) → pinned `av<16`
- Kokoro re-downloaded spaCy `en_core_web_sm` every run → added as a URL dependency (hatch `allow-direct-references`)
- Groq dropped Llama 3.1 8B; models on 2026-11-08: gpt-oss-20b/120b, qwen3.8-27b, Whisper, Orpheus TTS
- Whisper mishears project words ("Booster Lab" → "Ibusa Lab")
- dGPU still missing after two reboots (`lspci` shows no NVIDIA), so everything runs on CPU

## 2026-11-08: speech step 2 (instrumentation, test set, latency budget)

**Built** (`speech/`)
- STT providers: Groq Whisper (default, now `whisper-large-v3-turbo`) with automatic fallback to local `small.en` (tested with a bad key); hint words `prompt` (Booster K1, Booster Lab, SIGRobotics, mjlab)
- Kokoro `cpu_threads = 4`
- `timing.py`: events on one monotonic clock (0 = speech end) → `timing.json` per turn + `runs/latency.jsonl`; `speech.latency` = median / p90 / max per stage, grouped by setup label
- `speech.testset record|run`: 12 scripted recordings (WAVs gitignored, repo is public; references in `testset/testset.json`), replayed with `--set key=value` overrides; scores word error rate (`metrics.py`, fillers dropped, digits = number words)
- `loop.py` refactored into `Pipeline.run_turn` (shared by the live loop and the test set); LLM stage reports first-sentence time

**Results** (tables in `notes/speech_bench.md`)
- Current setup on the test set: STT 0.35 s, LLM 0.29 s, **TTS 2.95 s median / 4.83 s p90**, reply ready 3.58 / 5.54 s. TTS = 82% of the wait
- STT: Groq turbo 0.33 s, 3.8% word errors; large-v3 0.35 s, 10.1%; local small.en 1.60 s, 8.1%
- Streaming estimate (first chunk): 1.62 s median / 2.01 s p90. Kokoro on CPU needs ≥ 0.72 s for even "Sure thing." → < 1 s needs GPU Kokoro or a cloud TTS
- Latency budget written (end of turn 0.25, STT 0.30, LLM 0.25, TTS 0.15, hand-off 0.05)

**Problems & fixes**
- A bad edit (empty-string replace) blew `config.toml` up to 18,906 lines; rebuilt from git with exact-match edits
- Setup label didn't include the hint prompt, so a no-hints run got grouped with the hints run; label now ends in `+hints`
- Test-set references probably wrong for `pause_short` and `point` (all 4 STT runs agree on different words); listen and fix

## 2026-11-10: plan review against the field (2025–2026) + new next steps

Analysis only: no code changed, nothing trained. Reviewed the repo notes and recent papers, then re-ordered the plan (`roadmap.md` updated, reading list in `papers.md`). Some papers' middle sections were read through summaries: check the PDF before relying on a number.

**What the field does**
- **RoboGesture** (arXiv 2608.28693, Aug 2026, G1): streaming flow-matching generator in 1 s chunks (~0.25 s per chunk), outputs **robot joints directly** (upper body + hands; human motion retargeted offline with GMR for training). Legs use Unitree's built-in standing controller. Its dominant delay is LLM + TTS + chunking, not motion. No code found
- **PhysDrift** (2606.19935, G1): BEAT2 retargeted offline, generator outputs G1 joint space directly. No code found
- **GenTrack** (2608.01410, sim only): generated motion differs from mocap mainly in jerk, foot skating, root height, foot clearance. Frozen SONIC completes 92.6% of generated references; fix trains the tracker on 50/50 mocap + generated references (and the generator against the tracker)
- **EMAGE is offline only** (needs the whole utterance; marked non-streaming by both papers below). Streaming BEAT2 generators: LiveGesture (2604.10927; 200 ms chunks, zero look-ahead, first output 250 ms) and GestureFAR (2609.21576; ~4× real time on a MacBook Air). No code found for either
- **What Matters in Humanoid General Motion Tracking?** (2607.19903; YAHMP, open source on mjlab, `github.com/hucebot/yahmp`; G1, zero-shot real): removing observation history raised base errors 38–50% and key-body ~10%; History-20 no better than History-10; residual actions ~5% better key-body; teacher-student only small gains
- **SONIC / GR00T-WholeBodyControl**: weights, training code and deploy stack released, G1 only. Architecture: one tracker as the interface, planners and a VLA on top

**Decisions**
- Goal: a working system first (experience, resume); a paper is a bonus. Generator and TTS can run on the club GPU. Plan without hands
- **Speech pauses after step 3 live test 2.** Step 4 (streaming) waits until the pieces are connected live; step 5 (barge-in) waits for the K1 mic check. The generator can use saved TTS WAVs from `speech/runs/`
- **Main work: the gesture generator.** EMAGE offline smoke test first (milestone 2), then a **retrieval generator v0**: match TTS audio windows to BEAT2 K1 clips by rhythm/energy, crossfade (~0.3 s), idle stretches, fixed standing lower body. Uses only motion the tracker already passes
- **History experiment** before the final run: No-State-Estimation task with the actor group's `history_length` = 10 (mjlab `ObservationGroupCfg`), same data, compare with `y1r48dhc` on `heldout-val`. If adopted, `deploy/build_observation` and the `booster_deploy` task must stack past frames
- Runtime contract: a **50 Hz K1 reference stream** (joint pos/vel, trunk orientation; later a root velocity command). Keep GMR/`ground_clip` (whole-clip, offline) out of the runtime path

**New risks recorded** (`roadmap.md`): continuous operation (minutes of idle → gesture → idle; drift ~5 cm per clip, heading checked over 8 s only), no listening behaviour, robot self-noise for barge-in, no observation history.

**Built: observation-history experiment** (code only, no real training yet)
- Task **`Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation-History10`**: `booster_k1_flat_tracking_env_cfg(actor_history_length=10)` sets the actor group's `history_length` (critic unchanged). Actor input 1220 = 122 × 10
- mjlab's layout (read from `observation_manager.py` / `circular_buffer.py`): per term, frames oldest → newest (`[A_t-9..A_t, B_t-9..B_t, ...]`); after a reset the first frame fills every slot
- `policy.onnx` metadata gains `observation_history_length` (`observation_dims` stay the stacked sizes the network sees). `TrackingPolicy.history_length` / `.frame_dims`; new `deploy.ObservationHistory` stacks one-frame observations in mjlab's order; `sim2sim` uses it (no change for history 0)
- `tests/test_deploy.py::test_observation_history_matches_mjlab`: deploy stacking vs mjlab for 15 steps incl. a mid-run reset, 1e-5. Suite: 18 passed (CPU, 110 s)
- CPU smoke run (`WANDB_MODE=offline uv run train ...-History10 --env.commands.motion.motion-file logs/motions/waves_2clip.npz --env.scene.num-envs 64 --agent.max-iterations 2 --gpu-ids None`): trains, exports `policy.onnx` (obs 1220, history 10, frame dims sum 122); `sim2sim --policy` on it runs (falls at 1.18 s, expected after 2 iterations)
- `booster_deploy`'s `k1_gesture_tracking` refuses a history policy at startup (its size check expects `command` 44, gets 440). Teach it `ObservationHistory` only if history wins

## 2026-11-11: speech step 4 (streaming) + fixes; speech paused

**Built** (`speech/src/speech/streaming.py`, on by default via `[stream]` in `speech/config.toml`)
- LLM stream → `Chunker` (cut at `, ; : . ! ?` + space; first piece ≥ 2 words, later ≥ 6) → TTS worker thread (Kokoro) → `Player` (one open 24 kHz output stream, plays pieces back to back, measures gaps and when each piece started). Captions print each piece when it starts playing. `tts.json` lists every piece (text, start sample, ready / played times): the hook for gesture sync
- Kokoro padding trimmed (~0.25 s before + ~0.45 s after each piece made 0.7 s pauses); natural pause appended to the end of each piece (300 ms after `. ! ?`, 150 ms after `, ; :`)
- End of turn: Smart Turn needs ≥ 0.95 during the first 800 ms of a pause, then 0.8 (`smart_turn_strict_*`)
- LLM: `<think>` blocks stripped from qwen's stream; an empty reply is retried once with a nudge, then "Mm-hm."; empty replies left out of the history

**Results** (details in `notes/speech_bench.md`)
- Live test 1 with streaming (14 turns): **response 1.79 s median / 2.24 s p90** (was 3.71 / 8.50 s); measured gaps 0; voicing the first piece 0.71 s
- Complaints → fixes: 0.7 s pauses between pieces (Kokoro padding, above); 5 cut-offs in 14 turns at pauses ("...talking about" scored 0.81) → strict threshold (replay of 30 live turns: the 6 cut-offs wait ≥ 1.1 s, finished turns still 0.22 s median)
- Live test 2 (17 turns): fewer cut-offs, pauses more natural; voice still sounds robotic (Kokoro; later). Robot silent on 2 turns: qwen3.8-27b returned 1 token and no text after a statement, and the empty reply in the history primed the next one → retry + history filter above. Replaying that request 5×: 1 empty, retried, answered

**Left for when speech resumes:** barge-in (step 5: you keep talking, the robot stops; also the real fix for pauses > 1 s after a complete sentence), a less robotic voice (Orpheus / ElevenLabs / Cartesia, or GPU Kokoro), < 1 s needs faster first audio than Kokoro on CPU (0.65–1.1 s), Pipecat spike (not done)

## 2026-11-11: gesture step 1 (BEAT2 audio + sync check)

(Moved here from "Next" on 2026-11-13.) Plan: `gesture_plan.md` step 1.

- **Audio downloaded:** Wayne, Lawrence, Miranda (most Tier A training hours with fair arm motion; Scott has only 0.5 h Tier A, Solomon/Sophie have data issues). `uv run hf download H-Liu1997/BEAT2 --repo-type dataset --local-dir ~/robotics/data/BEAT2 --include "beat_english_v2.0.0/wave16k/1_wayne_*.wav" ...` (one `--include` per speaker): 382 files, 1.4 GB. Every take has audio, none shorter than its motion. Library from them: **2,564 `train-a` clips, 8.0 h** (Wayne 2.3, Lawrence 2.6, Miranda 3.2). Only `train`/`additional` takes are in `train-a`; their `val`/`test` takes are extra test audio for step 5
- **WAVs are mixed int16 and float32**: convert to float (int16 / 32768) before any feature
- **Sync check done 2026-11-11** (`tools/gesture_sync_check.py`: loudness (RMS dB, 50 Hz) vs hand speed relative to the trunk, cross-correlation over ±1 s; `--dir` for exported clips, `--motion-file` for library clips). Dubbed `sim2sim --start reference` videos of 3 Scott `test` clips in `logs/sync/`: watched, nothing visibly off, looks fairly natural in short clips (naturalness judged later on full conversations, step 5). **Step 1 done**
  - Video playback from VS Code's terminal: VS Code is a snap and its terminal passes snap GTK variables, so `xdg-open` → VLC crashes (`symbol lookup error ... /snap/core20/...libpthread`). Open from Files, use `ffplay`, or `env -u GTK_PATH -u GTK_EXE_PREFIX -u GIO_MODULE_DIR -u LOCPATH vlc <file>`
  - 3 Scott clips alone: noise (corr 0.03–0.23, lags −0.4 to +0.3 s). Use many clips
  - **Hands lead loudness by ~0.4 s**: Wayne + Lawrence, 400 clips, pooled peak −0.44 s (corr 0.13; 0.05 at 0 s). Their audio is in sync (jaw check below), so this is how people gesture, not an offset. Retrieval keeps it automatically (units carry their own audio), but the generator needs ≥ ~0.5 s of audio ahead of the motion it plays
  - **Loudness alone is a weak predictor** (corr ~0.1): expected; step 2 must test onsets / pitch too
  - Jaw check, first version (jaw **angle** vs loudness): Wayne, Lawrence, Scott −33 ms, Miranda session 1 0 ms, Miranda session 0 0.5–1.9 s off. **Corrected the same day (step 2): that Miranda result was wrong.** With jaw opening **speed** (syllable rate) her session-0 takes are in sync (median +33 ms, 84% within 67 ms); the slow jaw angle also opens to breathe in before a phrase, which fooled the first check
  - ~~Decision: library drops Miranda session 0~~ (withdrawn). The per-take jaw-speed gate (±0.2 s) drops 12 takes instead: Miranda 10 (−0.27 to −0.80 s), Wayne 2

## 2026-11-11: gesture step 2 (features, units, library, does audio predict motion?)

**Built** (`src/booster_mjlab/gesture/`, CLI `uv run gesture build-library | report | analyze`, tests `tests/test_gesture.py`)
- `audio.py`: speech features at 50 fps, each window centered on its motion frame: loudness (RMS dB, 40 ms), onset strength (spectral flux on 40 log bands), voicing + pitch (autocorrelation with window correction, Boersma 1993; shortest-period peak within 90% of the best, to avoid octave errors), speech/pause. Pitch checked against librosa pYIN (installed temporarily with `uv run --with librosa`, not a dependency) on 30 s of Wayne, Lawrence, Miranda (both sessions) and Kokoro: medians within 2–4%, 84–90% of frames within 1 semitone, octave errors 0–3.5%, voicing agreement 77–91%
- `motion.py`: hand speed + position in the **trunk frame**; `cut_units`: cut where the hands pause (dip ≥ 0.1 m/s and at least halving the speed), 0.5–3 s
- `sync.py`: per-take jaw gate (jaw opening **speed** vs loudness, |lag| ≤ 0.2 s)
- `library.py`: per-take features cached in `~/robotics/data/gesture/features/v1/`; library `~/robotics/data/gesture/library_v0.npz` (build 25 s, rebuild 4 s)
- `analysis.py`: the predictability report (`logs/gesture/analysis_v0.json` / `.png`)
- Tests: 7 synthetic-signal tests (frame centering, +20 dB for 10× amplitude, pitch 90–330 Hz within 2% and noise unvoiced, onsets within 1 frame, pauses, unit cuts); full suite 25 passed

**Library v0:** Wayne, Lawrence, Miranda; 310 takes, 12 fail the jaw gate (Miranda 10 at −0.27 to −0.80 s, Wayne 2) → **2,487 clips, 7.77 h, 20,514 units** (median 1.26 s)
- Unit rule: cutting at every speed minimum gave 31,953 units (median 0.82 s) with cuts in mid-movement (p90 0.45 m/s) and on noise while still. The dip rule: median 1.26 s, cuts at median 0.10 / p90 0.34 m/s (`logs/gesture/units_v0.png` vs `units_v1.png`)
- 5 random units rendered with their audio: `logs/gesture/units/*_audio.mp4` (sim2sim `y1r48dhc`, 0 falls); not watched yet

**Does audio predict hand motion?** (`uv run gesture analyze`, 2.5 min; target = mean hand speed z-scored per take; baselines = same model on shuffled labels)

| test | r held out | shuffled |
|---|---|---|
| 1 s windows, unseen takes (ridge) | 0.21 | 0.00 ± 0.03 |
| 1 s windows, unseen speaker (ridge) | 0.19 (Wayne 0.20, Lawrence 0.28, Miranda 0.16) | 0.01 ± 0.05 |
| 1 s windows, unseen speaker, nearest neighbours (retrieval) | 0.15 | 0.00 ± 0.01 |
| units, unseen speaker, nearest neighbours | 0.13 | 0.00 ± 0.01 |

- **Real but weak**: consistent across speakers and to an unseen voice, ~4% of the variation. 2 s windows no better than 1 s
- Hands lead the audio: best lag −0.44 s (loudness r 0.12, onset 0.10, speech 0.11, pitch 0.03). Miranda's lag is shorter (−0.16 s) than Wayne/Lawrence (~−0.5 s)
- Useful features: onset (rhythm) and peak loudness (ridge weights 0.18, 0.14). **Pitch adds nothing**: its −0.15 was a voicing confound (partial r 0.02)
- **Pauses are the clearest signal**: mostly-pause windows −0.49 sd hand activity vs +0.10 during speech
- **Timing:** strong accents (loudness ≥ 2 sd above surroundings) are 1.16–1.25× more likely near a stroke's **end** (hand arriving, ~−0.1 s) than at random; looser accents or the speed peak give ~1.1×

**Implications for step 3** (`gesture_plan.md`)
- Retrieval should beat random clearly in *when* the hands rest (pauses) and modestly in *how much* they move; don't expect audio matching alone to make gestures fit the words
- Match on onset_mean, loud_max, loud_mean, speech_frac (drop pitch); shift motion −0.44 s
- Add an explicit timing term: time-fit units so stroke ends land on strong accents
- The step 5 viewer test (retrieval vs random) decides whether this is enough; words/semantics (BEAT2 TextGrids, LLM tags) are the likely next lever

## 2026-11-11: gesture step 3 (matching + stitching): TTS reply -> K1 reference

**Built** (`src/booster_mjlab/gesture/generate.py`; CLI `uv run gesture generate | render | check`)
- `generate --reply speech/runs/<session>/turn_NN [--random-baseline]` -> `logs/gesture/replies/<session>_<turn>/`: `reference.npz` (combined layout, 50 fps), `motion.pkl` / `motion_grounded.pkl`, `reply.wav`, `plan.json` (segments, units, costs, crossfades, QC, timings)
- Pipeline: reply features (`analysis.recording_features`, same normalization as the library; test added) -> segments at word starts / pauses (~1.3 s) -> per-segment candidates (audio match on onset/peak/mean loudness/speech share; stretch <= 15%; intensity target = activity of the 50 most similar-sounding units; calm units only in mostly-pause segments; reply accents vs the unit's stroke ends) -> Viterbi with transition cost (joints, legs x2, hands, trunk twist relative to the feet, speaker switch) -> stitch the source GMR pkls at 30 fps (time-stretch, heading/position continuity, crossfade using frames past each cut) -> **foot lock** -> `ground_clip` -> `clip_qc` -> `convert_batched`
- `render --dir <ref> [--push --obs-delay-steps 2 --runs 5 --no-video]`: `sim2sim` from standing (`y1r48dhc`, 2 s blend + 1 s hold), reply audio dubbed with delay 3 s + 0.44 s -> `sim_audio.mp4`
- `check --dirs logs/gesture/replies/*`: seams, feet travel, Gate 1, hand speed, accent hits vs chance, pause vs talk
- Speed: features 13–32 ms, search 4–16 ms, stitch 3–36 ms per reply (< 100 ms); foot lock 0.1–0.2 s; library index load 2.8 s once

**Problems found and fixed (in order)**
- Feet slid 17–20 cm per reply (every unit brings its own stance; Gate 1 "K1 feet move 11 cm") -> **foot lock**: one stance per reply, trunk pose kept relative to the feet, legs by IK
- Foot-lock IK diverged on one reply (2.5 m miss -> joint jump -> fall): `Grounder.solve_leg` wants position and full foot orientation; with the trunk twisted against locked feet the hip hit its limit -> own IK with exact position, level sole, soft foot angle, hold the previous legs if unreachable
- A knee flicked at 3.2 rad/s where two units twist the trunk 16° differently relative to the feet -> stance smoothed over 0.8 s in the foot lock + twist term in the transition cost (library now stores per-frame `twist`; trunk vs feet within about ±25° for 90% of frames)
- Forearm spun at 5.5 rad/s at a seam (hands alike, elbow yaw 0.8 rad apart) -> crossfade length per seam so no joint exceeds 2 rad/s (0.3–1.0 s)
- **Replies were subdued** (chosen units −0.70 sd activity): the pause term leaked into speech (`(1 − speech share) × activity`), and units that fit ~1.3 s segments are calmer (short units are quick beats: 0.5–0.8 s +0.34 sd, 2.5–3 s −0.40) -> pause term only below 50% speech + intensity target from audio neighbours -> −0.07 sd; shorter segments not needed
- Mixed speakers within a reply (Lawrence then Miranda) -> speaker-switch cost

**Results** (5 real speech-loop replies, 5.6–13.2 s, + random baselines; `gesture check`)

| | matched | random (audio ignored) |
|---|---|---|
| Strong accents with a stroke end within 0.14 s | **16/19 (84%)**, chance 26% | 7/19 (37%), chance 21% |
| Hand speed | 0.38 m/s (library 0.40) | 0.30 m/s |
| Worst seam | 3.7 rad/s (not above that reply's other motion) | 5.8 rad/s |
| Feet travel | ≤ 0.1 cm | 0 |
| Gate 1 severe | 0 (1 mild: elbow bend at limit 24%) | 0 |
| sim2sim from standing | 5/5, + pushes & 40 ms delay 25/25, hands 2.0–4.5 cm | 5/5, 25/25 |

- The timing number is the term the search optimizes, so it shows the mechanism works, not that it looks natural (step 5 decides)
- Pauses: Kokoro replies barely pause (0.3–1.3 s each), so the pause effect can't be judged here; long pauses are step 4 (idle)
- Lower-body rule: **foot lock** (feet fixed, trunk keeps its sway and lean) replaces the plan's "whole body vs fixed legs" choice; a rigid-trunk version wasn't built
- **Watched by Boston (informal, not blind; step 5 does it properly):** matched clearly better than random on all 5 pairs
  - Matched: "looks very natural" (11-52-04 turn 2), "pretty natural" (joke, but "could have gestured harder on the punch line"), natural "solely based on the way it spoke, not the words" (outfit explanation; could have pointed at parts of its body), "kept its hands in front and moved slightly on the beats" (16-44-29 turn 3), "really liked" 16-57-05 turn 8 ("big movements at the beginning, smaller at the end")
  - Random: "very bad, gestures make no sense, isolated from the audio", "didn't really gesture, just stood there swinging its arms", "just stood there and twitched"; two "not glaringly bad but clearly not great"
  - Nothing glaringly wrong against the rhythm and sound of the speech. **Missing: context**: gestures that follow the words (pointing, self-reference, emphasis on the important part)
  - Concern raised: context matching must not over-gesture or illustrate every word

## 2026-11-11: gesture step 4 (idle, whole conversations, 2- and 10-minute runs)

**Built**
- `uv run gesture conversation --sessions speech/runs/<s1> [<s2> ...] [--max-minutes 10] [--speaker 9_miranda]` -> `logs/gesture/conversations/<name>/`: a speech-loop session replayed on its real timeline (`timing.json`: listen = `input_audio_seconds`, wait = `playback_start` − `endpoint`, then the reply) as one query. Idle while listening/waiting, matched gestures while speaking; one search, one stitch, one foot lock for the whole conversation. Audio track: the user's voice while the robot listens, the reply while it speaks
- Idle units: mean hand speed < 0.10 m/s and never > 0.25 m/s (1,806 units, 53 min in library v0), ~2 s idle segments, calmer preferred plus randomness for variety
- **Persona:** conversations default to one speaker (`9_miranda`: least trunk twist, most calm units)
- Library: per-frame `twist` and `trunk_over_feet`; units whose trunk goes > 8 cm sideways (over one leg) are skipped when the feet are locked
- `sim2sim`: max trunk drift, foot slip and heading error per run, and `--trace <npz>` (positions over time)
- `gesture check`: hand speed while idle; test for conversation segmentation (idle and speech never mixed in a segment)

**Problems found and fixed**
- Idle units looped (10 distinct units for 44 idle segments): the search fixed one repeat per pass, 10 passes. Now forbids all too-early repeats each pass until none are left; rule = no unit back within 60 s
- Mixing speakers broke the foot lock (299 frames unreachable, feet jumped): stances differ (Lawrence twists ~2x Miranda) -> persona
- 10-min Miranda run: foot lock failed on 3,246 frames (worst 78 cm) and Gate 1 found the feet colliding. Not twist or side shift: one unreachable moment and then a **cascade** (every later frame started from the stuck legs; left leg unsolved for 106 s). Fix: retry from fresh starts (that frame's own legs, last good pose) before holding -> 65 frames, all in two units of one clip with the trunk 12 cm over one leg -> side-shift filter -> 0
- Note for later: the reference's stance-direction estimate (line between the feet) differs from the trunk by up to 47°; the feet's own headings agree better (p95 22° vs 36°). Not needed now

**Results** (`gesture conversation`, `render`, `check`; policy `y1r48dhc`)

| | 2.4 min (1 session, 7 replies) | 10.1 min (5 sessions, 49 replies) |
|---|---|---|
| Build | 21 s | ~60 s (search 0.4 s, foot lock 9 s) |
| Gate 1 | clean | clean |
| Falls: plain + 3 runs with pushes and 40 ms delay | 0/4 | 0/4 |
| Max trunk drift, plain / pushes | 6.3 / 7.2 cm | 8.0 / 17.2 cm |
| Max heading error | 6.4° | 7.8° |
| Hand speed idle / talking | 0.05 / 0.36 m/s | 0.06 / 0.34 m/s |
| Strong accents hit (chance) | 50% (14%) | 56% (14%) |

- Drift trace (`conv_10min/drift.png`, previous mixed-speaker version): heading wanders ±6° but doesn't accumulate (the policy sees its orientation); **position creeps** with no steps (trunk 1.0 / 3.4 / 4.5 cm at 2 / 5 / 10 min), with pushes one real step (~5 cm) then ~1 cm/min. The policy can't sense its position, so nothing pulls it back. Fine for 10-min conversations; watch on the robot; **final tracker run: consider a foot-slip penalty** (feet moving while in contact)
- Step 4 exit met: 2-min run with no fall and drift < 10 cm; 10-min run done, no fall. Stitched-clip training is **not** needed for falls; for drift, see above
- Video to watch: `logs/gesture/conversations/conv_2026-11-10_18-19-53_2min/sim_audio.mp4` (user's voice while it listens). The 10-min run has no video (render takes long)

## 2026-11-11: streaming-session video + audio levels

- `gesture conversation --sessions speech/runs/2026-11-11_16-57-05` (the streaming session, 17 turns, 2.6 min): video `logs/gesture/conversations/conv_2026-11-11_16-57-05_streaming/sim_audio.mp4`. No fall, drift 5.8 cm, heading within 7°, idle 0.06 / talking 0.32 m/s
- Turns without a reply (13–14, the glitch) used to be dropped with the user's words; now they play as listening
- **Audio levels:** the laptop mic recorded the user at −10 dBFS speech level (peaks at 0 dBFS in most turns: likely clipping) vs Kokoro −23 dBFS, so the user sounded ~4x louder. `audio.match_level` brings each voice block to −20 dBFS (active speech only, peak guard 0.95); conversation videos now match (both −20.0). Test added
- **Watched by Boston:** transitions between listening and speaking "really well", no issues; stays fairly still on some replies and more expressive on others. What feels least natural is **speech-side**: streaming timing, the voice, the LLM's replies. Context (LLM tags) will help gestures. Wants **context-dependent listening reactions** (nods, surprise): design in `gesture_plan.md` step 7
- Speech-loop to-do: lower the mic input gain (Settings → Sound → Input: volume) so it stops clipping; check whether clipping hurts STT

## 2026-11-11: gesture step 6 (speech loop -> K1 motion per reply)

**Built**
- `uv run gesture serve` (`gesture/serve.py`): local HTTP service (127.0.0.1:8765), library loaded once (2.9 s), warm-up reply at start (ready in ~8 s), persona `9_miranda`. `POST /reply {"turn": <path>}` -> `<turn>/gesture/` (reference.npz, plan.json, pkl, reply.wav, query.npz, `serve.json` with timings); `GET /health`
- Speech loop: `speech/src/speech/gesture.py` (`GestureClient`, stdlib only): posts each finished turn from a background thread after playback ends, never blocks; one warning if the service isn't running. Hooked into `Pipeline.run_turn` (streaming and batch paths); test-set runs wait for pending requests. `[gesture]` in `speech/config.toml` (on by default)
- `uv run gesture replay --session speech/runs/<session> [--no-video]`: conversation + render + check in one command
- `generate`'s `plan.json` times every stage: features, search, stitch, foot lock, ground (runtime path) + qc, convert (offline extras)
- Docs: `speech/README.md` (two-terminal setup)

**Fixed on the way (speech side)**
- Groq refused every `qwen/qwen3.8-27b` request: no `max_tokens`, so Groq assumed a 1,272-token reply, over the free tier's 1,000 output tokens per minute. `llm.py` passes `max_tokens` if set; `config.toml` `max_tokens = 400` (replies ~40 tokens, room for thinking). Checked on 2 test-set items: both answered
- The service's log was empty when redirected to a file (Python buffers output that isn't a terminal) -> line buffering in `serve`

**Results** (test-set replay of 2 items through the real speech loop + service)
- Both turns got motion (Gate 1 ok). 6.3 s reply -> motion 0.86 s after posting; 4.0 s -> 0.59 s
- Per stage (6.3 s / 4.0 s reply): features 26 / 13 ms, search 7 / 4, stitch 6 / 2 (**choosing: 20–40 ms**, under the 100 ms target), foot lock 114 / 76, **ground 240 / 153** (largest runtime stage; mostly redundant after foot lock: feet already planted and level), qc 212 / 165, convert 118 / 73 (offline only)
- Not done yet: a live laptop conversation with the service running (needs Boston). Motion is made after each reply is spoken (offline); playing it live and before its audio is the streaming step

## 2026-11-11: first standard live test (step 6 exit)

- `tools/live_test.sh` (service + speech loop + video) with the standard script `notes/live_test_script.md`; session `speech/runs/2026-11-11_21-34-08`, video `logs/gesture/conversations/conv_2026-11-11_21-34-08/sim_audio.mp4`
- **All 10 turns got motion** while talking (service log `logs/gesture_serve_2026-11-11_21-33-15.txt`); motion ready 0.60 s median / 0.92 s max after each reply was posted (runtime path 278 ms median); Gate 1 clean
- Speech: response (end of user speech -> robot audio) **1.47 s median / 2.08 s max**; line 4's mid-sentence pause not cut off; all 10 lines transcribed correctly; joke has a setup and punch line; replies short and on topic (qwen3.8-27b with `max_tokens = 400`)
- Conversation check: 53 segments, strong accents hit 59% (chance 15%), hands idle 0.08 / talking 0.34 m/s
- **Boston:** "Gesturing is doing really good and looks natural." Context (LLM tags) will still help. Happy with how it's coming together
- **Step 6 exit met** (live conversation, every turn writes a reference, replay video in sync)

## 2026-11-11: gesture step 7 (streaming): the K1 gestures live, motion before its audio

**Built**
- `uv run gesture live` (`gesture/live.py`): one process with three threads. Control loop: policy `y1r48dhc` in plain MuJoCo (`sim2sim`'s robot) in real time, one reference frame per 20 ms, shown in a MuJoCo window. Planner: keeps 3 s of idle planned ahead and turns speech events into motion. HTTP server on the offline service's address (127.0.0.1:8765), answers at once
- `gesture/stream.py`, `MotionStream`: the session timeline of 50 Hz frames (joint positions, velocities, trunk orientation: all the policy sees). A plan (a few units) replaces the timeline from its first frame: stitched at 50 fps from the source clips, crossfaded with what was there, foot-locked, published. Viterbi with the unit playing at the splice fixed; no unit back within 60 s across the session
- Speech loop: `streaming.stream_reply(on_event=...)` reports `begin` (first words exist), `piece` (voiced; audio, word times, when it will play = end of the previous piece or now, + output latency), `end` (when each piece really played). `speech/gesture.py` posts them from a background thread; `/health` says whether the live or the offline service is running, no config change
- `--replay-session speech/runs/<session>`: re-sends a recorded session's events with their recorded timing (no mic needed; `--replay-audio` plays the replies, `--no-viewer --push --obs-delay-steps 2` for checks). Each run: `logs/gesture/live/<time>/` (`pieces.jsonl`, `summary.json`, `timeline.npz`)
- `tools/live_test.sh` now starts `gesture live` (`--offline` = step 6's `gesture serve`) and prints the live timing summary. Tests: `tests/test_gesture_stream.py` (4)

**Decisions and problems (in order)**
- **Stance fixed for the session**, not per reply: each foot's median place in the stance frame over 300 of the persona's units (feet 17.9 cm apart), fixed height, level soles. **`ground_clip` dropped** (feet move 0.002 mm, lowest foot point 0.00 mm)
- Stance smoothing is a **trailing** 0.8 s average (step 3's was centered, which needs 0.4 s of future): replacing the timeline from frame f never changes what was sent before f
- First spoken unit: knee at 0.03 rad, feet missed by 1.3 cm on 19 frames, legs held, then an 11.7 rad/s jump. The unit stood narrower with straight knees, so from its own trunk height the session's wider stance is out of reach -> trunk height adjusted per frame so neither leg is longer than in the unit's own pose -> 0 unreachable frames
- Planning took 140-190 ms per piece (foot lock ~0.7 ms per frame), so plans could only change the timeline from now + 0.25 s -> foot lock + publish in 0.5 s chunks: first frames out in 30-50 ms, **margin 0.1 s**
- **First piece** (plays the moment it is voiced): pre-start gesture at `begin`, chosen without audio (units ~0.3 sd livelier than their take's mean). A first version waited for the estimated play time and started 0.05 s *after* the audio (Kokoro is faster than the estimate: ~0.25 s per second of speech) -> starts at once
- MuJoCo window crashed at start under Wayland (GLib: settings key 'antialiasing') -> `PYGLFW_LIBRARY_VARIANT=x11`, set in `live`
- Speech features per piece: loudness / onsets z-scored with running statistics of the session's voice (`RunningFeatures`); the session's very first piece is scored on itself

**Results** (session `2026-11-11_21-34-08` re-sent with its recorded timing: 10 replies, 21 pieces, 82 s; pushes + 40 ms delay)

| | |
|---|---|
| Falls | 0; max drift 4.5 cm |
| Control loop late | p99 0.0 ms, max 0.7 ms; 0 frames without a reference, 0 plans too late |
| Pieces after the first: motion ready before its audio | **1.22 s median**, min 0.35 s (2 of 11 under 0.44 s: a short first piece leaves little time); all started on time (within 0.04 s) |
| First piece: matched motion | starts 0.09 s after its audio (0.53 s later than ideal) |
| First piece: pre-start gesture | begins **0.43 s median before the audio** (0.25-0.62 s) |
| Planning per piece | ~100 ms median, 175 ms max |

- Real `stream_reply` + real Kokoro + a silent stand-in for the speaker (4 replies): all pieces got motion, pre-start 0.44-0.90 s before the audio
- **Not tested yet:** the standard live test with the microphone (needs Boston): how it looks, and whether response time stays <= 1.47 s median with the sim running next to Kokoro. Step 7's exit criteria wait on that
- Not built: barge-in cancel; a video of the live motion itself (`live_test.sh`'s video is made again offline, so its gestures differ); priming the voice statistics from an earlier session
- Laptop: `nvidia-smi` failed tonight (no driver; see CLAUDE.md gotchas). `gesture live` doesn't need the GPU

## 2026-11-11: second standard live test, with live gestures (step 7 exit)

- `tools/live_test.sh` (now `gesture live`): session `speech/runs/2026-11-11_22-12-58`, live log `logs/gesture_live_2026-11-11_22-12-43.txt`, run `logs/gesture/live/2026-11-11_22-12-50/`
- **Motion:** all 10 replies / 20 pieces got motion live; 0 falls, drift 4.3 cm; 0 plans too late, 0 frames without a reference, foot lock never unreachable; control loop max 12 ms late (p99 0)
- Pieces after the first: motion ready **1.33 s median before its audio, min 0.71 s** (0 of 10 under 0.44 s). First pieces: matched motion 0.04-0.08 s after the audio; **pre-start gesture 0.67 s median before the audio** (min 0.46)
- **Boston:** "did pretty well in the moment", nothing glaring (attention was on reading the script, so not a close look)
- **Response 1.59 s median / 2.16 s max** (first live test 1.47 / 2.08): Kokoro voiced 0.36 s per second of speech vs 0.25 in the first test, so the first piece took 0.70 s vs 0.52 (a faster LLM, 0.22 vs 0.34 s, made up part of it). All 10 lines transcribed right; line 4's pause not cut off; no gaps
- Cause found: **onnxruntime's default thread pool spun at ~350% CPU** for a 0.07 ms network (`gesture live` idle: 190%). `TrackingPolicy` now uses 1 thread, no spinning: 0.11 ms per step, `gesture live` 7% CPU headless / 24% with the window. Bench (Kokoro, 15 lines): alone 0.20 s per s of speech; with `gesture live` + window 0.23 before and 0.22 after the fix. The bench didn't reproduce the live test's +43%, so part of it was likely the laptop's state (GPU with no driver tonight runs at full power and heats the machine; see CLAUDE.md). Same fix matters on the robot's CPU (check `booster_deploy`'s own onnxruntime session)
- Re-sent the session with pushes + 40 ms delay after the fix: 0 falls, motion 1.31 s median before its audio
- **Step 7 exit:** met except response time (+0.12 s); re-check on the next live test with the fix. What you see live isn't recorded (the after-video is generated again offline), which is why the live look was only a glance

## 2026-11-11: filming live runs (`gesture live-video`)

- Screen recording rejected: GNOME's recorder has no sound on Wayland and would take CPU from Kokoro
- `uv run gesture live-video --run logs/gesture/live/<time>` (`gesture/live_video.py`): runs the tracker again on the frames the live run read (`timeline.npz`: plans only replace frames after "now", so these are exactly what it tracked), renders 960x720 at 50 fps, and dubs both voices at their real times on the shared monotonic clock (reply pieces at their measured play times from `pieces.jsonl`, the user's `input.wav` ending at the turn's endpoint; both brought to -20 dBFS). The control step is now one `Tracker` class used by `live` and `live-video`
- Exactness: a 27 s replay with pushes + 40 ms delay re-ran to the identical final state (difference 0.0). `live` now saves `t0_monotonic`, `steps`, `final_qpos`; for the earlier run (no `t0`) it is recovered from the first speaking frame of each reply (10/10 agree exactly). That run used multi-threaded onnxruntime, so its film may differ from what was on screen by rounding
- Cost: ~1 min per 90 s of conversation. `tools/live_test.sh` now films the live run after Ctrl-C (instead of the offline replay; `--offline` keeps step 6's video)
- Film of the second live test: `logs/gesture/live/2026-11-11_22-12-50/live.mp4`

## 2026-11-11: robot session prep (sim to real ready for 2026-11-12)

- **Demo clips, sim2sim from standing, 10 runs each with pushes + 40 ms delay:** 40/40 no fall (`ayana_0_9_9_t52-69` hands 3.1 cm, `ayana_0_15_15_t75-95` 2.4, `yingqing_0_9_9_t48-59` 2.7, `ayana_0_11_11_t8-23` 2.2). The top pick's push check (open since 11-08) is done
- **Robot code's own simulator** (`booster_deploy` `render_video.py`, Booster's `K1_22dof.xml`; needed `booster_assets`, cloned to `~/projects/booster_assets`, installed editable): all 4 clips play with no safety stop. Videos `logs/videos/bd_*.mp4`
- **onnxruntime fix in `booster_deploy`** (`policy_runner.py`, one thread, no spinning), the same 350% CPU problem as `TrackingPolicy`, here on the robot's own computer
- **`booster_deploy/scripts/fake_robot.py`:** runs `deploy.py`'s real-robot path against a simulated K1 (stand-ins for `rclpy` and `booster_interface`; booster_mjlab's training K1 answers `/low_state`, `joint_ctrl` in Custom mode over a localhost socket, mode RPCs). Rehearsed: dry run (50 Hz, 0 commands, no mode change, `check_dry_run.py` "no problems found"); swapped shoulder-roll motors (flagged, 1.17 rad); full X -> A -> clip -> Ctrl-C on the floor (Custom, 1 priming + 500 ramp + 1,243 policy commands, Damping at the end, no fall, max tilt 6°)
- Booster's `K1_22dof.xml` **tips forward within 2 s at the stiff prepare gains without the policy**; booster_mjlab's K1 stands (< 1°). The fake robot uses booster_mjlab's model. On the floor: press A soon after X
- **`booster_deploy/scripts/sync_to_robot.sh`:** `--check` (environments with onnxruntime + torch, ROS setup, speakers, mics, disk) and copy to `~/booster_deploy_gesture` (33 MB; leaves the club's checkout alone); tested into a local folder, and the fake-robot dry run passes from the copy. Robot not reachable tonight (off campus)
- **Demo clip `demo_intro`:** a self-introduction voiced by Kokoro (`speech/runs/_demo/turn_01`), gestures from `gesture generate` (persona Miranda): sim2sim 10/10 with pushes + delay, hands 1.9 cm; exported with its audio (0.44 s silence first: the motion leads the voice); plays in the robot code's simulator and on the fake robot with `--audio`. Video `logs/gesture/replies/demo_intro/sim_audio.mp4`
- **Session card: `notes/archive/robot_session_2026-11-12.md`** (what runs where, rehearsal, the steps with commands and stop rules, measurements, questions for the lead, troubleshooting)
- `booster_deploy` commit `e72b603` on its local `gesture-tracking` branch (not pushed: club repo)

## 2026-11-11: speech: cloud TTS engines + blind voice test (Kokoro vs Orpheus vs ElevenLabs vs Cartesia)

Goal: a less robotic voice without slower responses (now 1.5-1.6 s, Kokoro `bm_daniel` CPU 0.5-0.7 s for the first piece live).

### Setup
- `speech/src/speech/tts.py`: one interface, 4 engines (`[tts] engine` in `speech/config.toml`): `kokoro`, `orpheus` (Groq, same key), `elevenlabs`, `cartesia`. All 24 kHz + word times; a failed / rate-limited cloud call voices that piece with Kokoro (`fallback = "kokoro"`, `"engine"` in tts.json). Streaming pieces and `gesture live` unchanged (same `synthesize` output)
- Keys `ELEVENLABS_API_KEY`, `CARTESIA_API_KEY` added to `speech/.env` (gitignored; pasted in chat, rotate later)
- Kokoro on GPU not possible: dGPU off the PCI bus again (`nvidia-smi` fails, not in `lspci`)
- Orpheus gives no word times (the gesture generator cuts at word starts): `estimate_word_times` spreads words over the voiced audio by syllables (+1 before punctuation). Vs Kokoro's real times on 60 live pieces (`speech/bench/word_times.py`): **55 ms median / 160 ms p90** start error (even spread 159 / 350)

### Results
- `uv run python bench/tts_compare.py` (first piece of 12 live replies; `runs/_bench/tts_compare.json`):

| Engine | First piece median / p90 | First bytes | Word times |
|---|---|---|---|
| Kokoro `bm_daniel` (CPU, idle) | 0.36 / 0.46 s (live 0.65) | n/a | real |
| Groq Orpheus `daniel` | 0.35 / 0.47 s | 0.17 s | estimated |
| ElevenLabs Flash v2.5 (George) | **0.20 / 0.29 s** | 0.20 s | real (letters) |
| Cartesia Sonic 3.6 (Archie) | 0.23 / 0.39 s | 0.14 s | real |

- **Blind listening test** (`--listen-only`, 3 live replies, level-matched): **Boston: Cartesia and Orpheus "by far the best, both sound very human"; Kokoro and ElevenLabs Flash "very robotic".** Little difference between the two; choice = which voice he likes
- **Orpheus free tier = 10 requests/min** (429 message), plus 100/day, 1,200 characters/min (headers count characters). A live reply is ~3 pieces = 1 request each, so ~3 turns/min would hit it. Cartesia free: 20k characters/month (~250 turns). No student plans found (Groq, Cartesia); ElevenLabs has an AI Student Pack (not pursued). Groq pay-as-you-go Orpheus $22 / M characters (~$0.02 per 10-turn conversation); Cartesia Pro $5/month for 100k
- `uv run python -m speech.voices --engine orpheus | cartesia [--list]`: voice sampler for the cloud engines; samples (Orpheus 6 voices, Cartesia 8 shortlisted) cached in `speech/runs/_voices/`, replay costs no requests
- Live test (`tools/live_test.sh`) not run: voice not chosen yet

### Takeaways
- Cloud whole-piece time is close to idle Kokoro; the live gain comes from Kokoro slowing under load (0.65 s) and from the voice itself. Playing from the first bytes would save another ~0.1 s (not built)
- Recommendation: Orpheus as the free main voice with 2 pieces per reply (first piece + the rest) to stay under 10 requests/min; Cartesia for demos (faster, real word times)

## 2026-11-12: speech: qwen cut replies short → gpt-oss-120b; Orpheus free-tier limits

Live test (`speech/runs/2026-11-12_14-51-16`, 10 turns in 80 s, Orpheus `troy`) sounded off: the last reply was "Sounds good. Talk to", then `[tts] orpheus failed (rate limited for 6 s ... RPM Limit 10, Used 10)` and the rest played in Kokoro's voice.

### Problems & fixes
- **The cut-off came from the LLM, not TTS**: `reply.json` already says "Sounds good. Talk to" (6 tokens, `finish_reason` stop). Same session: turns 7–8 lost their final "?" / ".", turn 1 "thank you you". Re-sending turns 7–10 to `qwen/qwen3.8-27b` 3× each: **9/12 cut off**; `reasoning_effort = "none"` 8/12; with the cut-off assistant replies in the history repaired (period added) 7/12 (5/12 with effort none, first token 2.3 s) and garbled text ("pretty strong strength that powerful muscles strong")
- Groq models on this key: only qwen3.8-27b, gpt-oss-20b / -120b (no llama). gpt-oss on turns 8–10 4× each: **0/12 cut off** for both; 120b first token 0.40 s, 20b 0.26 s but writes dashes against the prompt
- **LLM → `openai/gpt-oss-120b`, `reasoning_effort = "low"`** (`speech/config.toml`). All 90 recorded turns (6 sessions, 2026-11-11/12) re-sent through `ChatModel`: **0/90 cut off, 11 words median (max 25), first token 0.35 s median** (max 2.15; qwen ~0.26)
- gpt-oss writes em dashes ("Got it—just a chat"), non-breaking hyphens and curly quotes: `speakable()` in `speech/src/speech/llm.py` turns dashes into commas (word timing splits "it—just" correctly) on every streamed piece
- **Orpheus free tier is the "credits" limit**: 10 requests/min and 100/day (headers: `x-ratelimit-limit-requests 100`, 80 left after this test). This session made ~20 requests (2 pieces per reply + warm-up) in 80 s. When limited, the remaining pieces switch to Kokoro's British voice mid-reply. Options: Groq Dev tier (pay-as-you-go, $22 / M characters), Cartesia main, Kokoro for testing / Orpheus for demos, or 1 request per reply (+~0.25 s; Orpheus synthesis ≈ 0.29 s + ~0.04 s/word). **Decision: leave as is for now**

### Takeaways
- Check `reply.json` before blaming TTS: it holds exactly what the LLM said
- The bot has no name in the system prompt: gpt-oss calls itself "ChatGPT" / "RoboChat"

## 2026-11-12: robot session: gesture tracker on the real K1 (floor)

First session on the real robot (card: `notes/archive/robot_session_2026-11-12.md`). Policy `y1r48dhc`
(`Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation`), task `k1_gesture_tracking` in `~/projects/booster_deploy`.
Laptop work, analysis and the logging change were done with Claude over SSH; the runs were done by Boston at the robot.

### Setup
- **Robot computer:** hostname `robot`, Jetson Orin NX, Ubuntu 22.04.5, aarch64. User `booster`; **password in
  `secrets/k1_access.md` (gitignored: this repo is public)**. Laptop shortcuts in `~/.ssh/config`: `ssh k1`, `ssh k1-cable`
- **Cable:** robot port `enP9p1s0` = `192.168.10.102` (Booster's default). Laptop USB-C Ethernet set to static
  `192.168.10.10/24`, no gateway (`nmcli con mod "Wired connection 1" ipv4.method manual ipv4.addresses 192.168.10.10/24 ipv4.gateway ""`).
  Before that the laptop had no IPv4 on the cable; `ping -6 ff02::1%eth0` found the robot by its IPv6 link-local address
- **Wi-Fi:** IllinoisNet, robot at **`10.193.195.162`** (DHCP, may change; `hostname -I` over the cable), reachable from
  the laptop on IllinoisNet (ping 22–102 ms), robot has internet (chrony synced)
- **Robot clock was 6 days behind** (Fri Nov 6 10:26): no RTC battery (RTC reads 1970); `fake-hwclock` +
  `fix-clock-after-rtc.service` restore the last saved time at boot, `chrony` only fixes it once online. Set by hand
  from the laptop: `sudo date -s @$(date +%s)` (laptop's epoch), then `sudo fake-hwclock save`
- `scripts/sync_to_robot.sh --check`: ROS setup `/opt/booster/BoosterRos2Interface/install/setup.bash`; **system
  python3 OK** (onnxruntime 1.22.0, torch 2.7.0; no venv needed), also `~/booster_deploy/.venv` OK; 364 GB free.
  `scripts/sync_to_robot.sh` copied 34 MB to `~/booster_deploy_gesture`. `pytest tests/test_gesture_tracking.py`: 2 passed

### Runs
- **Dry run 1** (`--dry-run`, 18:45:59): `check_dry_run.py` → 3 CHECKs, all from the robot **sitting** (hip pitch −1.99,
  knees 0.0, trunk tilt 21°, nothing moving), not from a bug. Loop 20.0 ms median, `/low_state` 491 Hz
- **Dry run 2** (18:47:43, robot standing under Booster's controller): all ok (tilt 1.8°, inside limits) except the
  first-target CHECK: knees 0.47–0.56 rad, right elbow yaw 0.35 (limit 0.3). Booster stands straight-legged (hips 0.00,
  knees 0.11), the policy's home is a crouch (hips −0.4, knees 0.8); a real run ramps to home with X first. Left/right
  pairs symmetric (shoulder roll −1.46 / +1.45, elbow yaw −0.51 / +0.50): no joint order or sign problem visible
- **Skipped** (Boston's call, time): Step 6 arm sign check, Steps 7–8 gantry. Straight to the floor
- **Floor, 4 runs, no falls**, spotter's hand close but not holding; robot stood on its own:

  | Time | Clip | Exit | Notes |
  |---|---|---|---|
  | 18:52 | `demo_intro` `--audio` | Damping (old default) | no sound (below) |
  | 18:57 | `ayana_0_9_9_t52-69` | Walking | not filmed |
  | 19:00 | `ayana_0_11_11_t8-23` `--audio` | Walking | filmed `IMG_6338`; no sound |
  | 19:00:45 | `demo_intro` `--audio` | Walking | filmed `IMG_6339`; no sound |

  Every run: policy 50.0 Hz (max step 26–31 ms), `/low_state` 487–496 Hz, Walking ~0.5 s after Ctrl-C.
  Boston: "the movements aren't very dynamic" (BEAT2 gestures are small; Ayana 11_11 is the calmest pick on purpose)
- Command: `python3 scripts/deploy.py --task k1_gesture_tracking --motion $M/<clip>.npz [--audio $M/<clip>.wav]`, `x`, then `r`

### Audio
- **Speaker:** C-Media USB adapter = ALSA card 0, `PCM` 37/37 (100%). `/etc/asound.conf` makes `aplay`'s default the
  Jetson's internal `APE` (no speaker), so `--audio` was silent. `aplay -D plughw:0,0 demo_intro.wav` played,
  **very loud**. Lower it first next time: `amixer -c 0 set PCM 60%`
- **Mic: iFlytek XFM-DP-V0.0.18** (USB, high speed, port `1-2.2.1`, ALSA **card 1**; PulseAudio source mono 16 kHz).
  It **dropped off USB** at 18:42:32 (back after 1 s with `buffer overrun`) and again at **18:44:15 for good**, between the
  dry runs while the robot was being moved: card 1 vanished, PulseAudio recorded pure zeros, `APE` capture hung.
  **A reboot brought it back.** Loose cable or power dip, unknown
- Quiet recording after the reboot (`arecord -D plughw:1,0 -d 15 -f S16_LE -r 16000 -c 1 ~/mic_quiet.wav`, nobody
  near, someone talking ~5 m away): mean −65 dBFS, loudest 0.1 s −48.5, quietest −94, **14% exact-zero samples** (the
  board likely gates silence itself), no clipping. Not tested: voice at 1 m, motors running, echo of its own speaker
- Booster's `booster-audio` logs `perception file parse error: missing or invalid Audio field` (falls back to
  PulseAudio) and `boosteraec_playback not found`. `booster-rtc-speech` (their voice assistant) is running
- Files on the laptop: `logs/robot_session_2026-11-12/` (`mic_quiet.wav`, both dry-run logs)

### Robot facts for the onboard work
- **Network interfaces:** `enP9p1s0` = `192.168.10.102` (the cable port), `enP8p1s0` = `192.168.13.101`,
  `usb_eth0` = `192.168.127.101` (internal; one of these is the DDS interface the Booster SDK's
  `ChannelFactory.Init(0, <net if>)` needs: check which `booster_deploy` / ROS use), `wlP1p1s0` = Wi-Fi.
  Saved Wi-Fi besides IllinoisNet: `SigRobotics_5G` (out of range in the lab)
- **Booster audio stack:** `booster-audio` (`/opt/booster/BoosterAudio/bin/`) publishes mic audio on its own channels
  `/booster/audio/capture/slot_1..8`, ships a wake-word + direction-of-arrival library (`libduerwen_wakeup_DOA*.so`), and
  its script `ensure-booster-alsa-config` **manages `/etc/asound.conf`** (and `/etc/alsa/conf.d/99-booster-audio.conf`):
  pick devices by name in our code, don't hand-edit those files. `/opt/booster/perception_info.yaml` lists only
  `Camera: BoosterMipi`. Other Booster services running: `booster-rtc-speech`, `booster-lui`, `booster-agent-manager`
- **Mic channels:** PulseAudio offers the mic as `mono-fallback` 16 kHz; the SDK docs say its raw stream is 3-channel.
  Only mono was recorded: check `arecord -D hw:1,0 --dump-hw-params` for the real channel count
- **The mic shares an internal USB hub with `/dev/ttyACM0`** (WCH USB serial, `1-2.2.3`, possibly part of the control
  system), so a software USB reset of the mic's port was not tried while the robot was powered
- Robot has Firefox (snap), `xwininfo`, X11 forwarding on; user `booster` is in `sudo` and `audio`

### Videos
- `logs/robot_session_2026-11-12/videos/`: `IMG_6338.MOV` / `IMG_6339.MOV` (iPhone, 4K 60 fps) and **dubbed 1080p**
  `k1_real_ayana_0_11_11_t8-23_dubbed.mp4`, `k1_real_demo_intro_dubbed.mp4` (clip audio in place of room sound)
- Alignment: arm-region frame differences vs the clip's arm joint speed. Ayana: clip start **2.02 s** into the video
  (r 0.62; the phone/robot timestamps said 1.9 s). demo_intro: two peaks (4.80 s r 0.61, 6.26 s r 0.57); the timestamps
  (offset calibrated on Ayana) allow 5.9–7.9 s → **6.26 s**. Run logs now record the clip start time, so next time
  this is exact
- Dubbing command (`D` = clip start in ms):
  `ffmpeg -i IMG.MOV -i <clip>.wav -filter_complex "[0:v]scale=-2:1920,fps=30[v];[1:a]adelay=D:all=1,apad[a]" -map "[v]" -map "[a]" -c:v libx264 -crf 20 -c:a aac -shortest out.mp4`.
  ffmpeg 6.1 ends this with "No space left on device" (exit 228) although the file is complete (`apad` + `-shortest`
  quirk; disk had 88 GB free): check with `ffmpeg -v error -i out.mp4 -f null -`

### Problems & fixes
- **IllinoisNet down:** `EAP-MSCHAPV2: Password expired (error 648)` for the robot's NetID (PEAP; server certificate
  accepted). Fixed by Boston; the robot still logs in with PEAP. Illinois' certificate renewal (JoinNow, SecureW2
  "IllinoisNet-TLS") is due **before 2026-12-18**. Its Linux client (`linux/SecureW2_JoinNow.run`, Python, console UI)
  logs in through Firefox and reads the result from window titles, so it needs `ssh -X` on the robot (has Firefox +
  `xwininfo`, X11 forwarding on). Copied to `~/SecureW2_JoinNow.run` on the robot
- **Ctrl-C went limp** (`exit_mode="damping"`): `k1_gesture_tracking` now exits to **Walking**; a safety stop still damps;
  `--exit-mode damping` on the gantry. Worked on 3 floor runs
- **No run data from real runs** (only dry runs logged): every real run now writes `logs/run_<task>_<time>.npz`
  (`--no-log` to skip): joint state, torques, targets, IMU, wall-clock time, tracked reference frame. Saved in 5 s parts,
  merged at the end; killed runs recoverable. `scripts/check_run.py`: timing, video-sync times, tilt, tracking error
  per body part, torques + ankle chatter, near-limit time. Tested on `fake_robot.py` (50.0 Hz, max step 22 ms; killed
  run recovered; dry run still 0 commands). `booster_deploy` commit `2ed4b62` (local branch), **not yet on the robot**
- Silent `--audio`: device (above); `--audio` doesn't pick card 0 yet
- Wi-Fi SSH timed out once right after a sync, then worked: keep the cable in for floor runs (an SSH drop stops the run)

### Takeaways
- The sim → real path works: same policy, no retraining, stood and gestured on the floor, clean handover to Walking
- Booster's standing pose ≠ the policy's home pose: the dry run's first-target CHECK under Booster's controller is expected
- Mic and speaker exist and work as plain ALSA devices (cards 1 and 0), which the onboard plan needs; the mic's USB link
  is fragile under motion
- Still untested on hardware: arm joint signs (Step 6), ankle gains / chatter (now measurable from run logs), gantry

## 2026-11-13: plan: full conversation onboard the K1 by Thursday 2026-11-19

Plan: **`notes/onboard_plan.md`**.

- **Decision (Boston): deployment goes all in on the robot.** Speech loop, gesture generator and tracker all run on
  the K1, with its own mic array and speaker. The laptop is for SSH, tests and rehearsal only (no frame streaming
  from the laptop, no laptop speaker). My first proposal (generator on the laptop streaming frames over Wi-Fi) was
  dropped
- Layout on the K1: P1 `deploy.py --task k1_gesture_live` (ROS 2, system Python) reads 50 Hz frames from shared
  memory written by P2 `gesture live --robot`; P3 the speech loop posts pieces to P2 over localhost (same clock, as on
  the laptop). Separate processes because of the GIL (planning bursts would stall the 50 Hz loop), Python versions,
  and so a speech crash doesn't stop the body
- **Booster SDK has a full audio service** (`booster_robotics_sdk_python` 1.6.3 on PyPI, aarch64 wheels, example
  `sdk_pybind_audio_example.py`): `AudioCaptureStream` (mic frames by callback: `raw` 16 kHz 3-channel "BoosterAEC" and
  an echo-cancelled `naec` stream, backend-dependent), `AudioPlayer` (PCM stream), `AudioLocalizer.GetDoaAngle()`
  (voice direction), `AiClient.StartAiChat/StopAiChat` (Booster's assistant). Plan: plain ALSA via sounddevice first
  (the loop finds devices by name); the SDK adapter only if the mics aren't in ALSA
- Gesture runtime imports only numpy / scipy / mujoco (portable to the Jetson); the speech venv needs a slim robot
  install (Silero through onnxruntime without torch, no faster-whisper / Kokoro), so **no Kokoro fallback onboard**:
  the cloud TTS must not run out (Groq Dev tier or Cartesia)
- Order: robot runtime + laptop rehearsal with `fake_robot.py` in the robot's exact process layout; in parallel,
  context gestures in sim (emphasis tags, then wave / point_you / point_self); robot time: probe → audio alone →
  canned clip → conversation on the gantry → floor
- K1 manual (Feishu export): wired SSH `booster@192.168.10.102`, Orin NX; datasheets disagree on 8 vs 16 GB

## 2026-11-13: onboard build, part 1: Claude backend + LLM comparison, shared reference, k1_gesture_live, robot install

Plan: `notes/onboard_plan.md` steps 0 and 1.1-1.6.

### LLM (step 0)
- `speech/src/speech/llm.py`: `ClaudeModel` (Anthropic SDK 2.8, streaming) next to `ChatModel` (OpenAI-compatible,
  Groq); `[llm] provider` picks a `[llm.<name>]` table, `fallback` answers when the provider fails before saying
  anything (tested: a broken Claude key falls back to Groq). **Default now `claude-haiku-5-5`, effort low, thinking
  off; Groq gpt-oss-120b is the fallback.** Boston's call: Haiku, upgrade if it isn't good enough
- `speech/bench/llm_compare.py`: all 134 recorded turns (request.json, today's system prompt), candidates
  interleaved; first speakable piece = when the chunker could hand words to TTS:

| Model (effort low) | First piece median / p90 | First token median | Words | $ / 10 turns |
|---|---|---|---|---|
| Groq gpt-oss-120b | **0.38 / 0.51 s** | 0.36 s | 11 | free tier |
| Claude Haiku 5.5, thinking off | 0.85 / 1.20 s | 0.58 s | 16 | 0.0006 |
| Claude Sonnet 5.5, thinking off (`between_tools`) | 1.35 / 1.76 s | 0.92 s | 15 | 0.011 |
| Claude Opus 5.5 (thinking can't be turned off) | 1.74 / 2.15 s | 1.42 s | 18 | 0.030 |

- **Haiku costs ~0.5 s of response time vs Groq** (response was 1.5-1.6 s median live); Sonnet ~1 s, Opus ~1.4 s.
  Claude also sends bigger chunks: first token 0.58 s but first speakable piece 0.85 s. 0 errors, 0 cut-offs
  except 1 Sonnet reply. Blind read: `speech/runs/_bench/llm_compare_pairs.md` (key at the bottom)
- `uv add anthropic`; key in `speech/.env` (`ANTHROPIC_API_KEY`)

### Robot runtime (steps 1.1-1.6)
- `src/booster_mjlab/deploy/shared_reference.py` (numpy only): `ReferenceWriter` / `ReferenceReader` over a ring of
  50 Hz frames in `/dev/shm/k1_gesture_reference` (`np.memmap`; seqlock + per-slot stamps; a restarted writer renames
  a new file into place, so a reader never maps a half-made file: SIGBUS would kill the control loop) and
  `LiveReference` (attach / re-attach, fade-in from the robot's pose, heading aligned to the robot's, stream lost:
  hold 0.5 s then ease to standing over 2 s). `tests/test_shared_reference.py`: 5 tests incl. two processes, writer
  restart, and that booster_deploy's copy is identical
- `gesture live --robot`: no simulation, no mjlab import; every 20 ms rewrites all planned frames from now on
  (`MotionStream.published`). Reader at 50 Hz on a replayed session: 1,345/1,361 reads ok, the 15 stale ones at
  shutdown; largest joint step 0.111 rad = the timeline's own (frame 947), so the path adds nothing
- `booster_deploy` task **`k1_gesture_live`** (`tasks/gesture_tracking/gesture_live.py`, subclass of the clip task:
  same checkpoint checks, gains, 60 deg stop, joint limits; logs `ref_state`). **Fake-robot rehearsal**
  (`fake_robot.py --press x@2 a@6`, planner replaying 3 turns): 0 falls, max tilt 6.5 deg, loop 20.0 ms median
  (max 24.6), arms 3.3 deg mean error (real robot 2026-11-12: 3.0); fade-in 2.0 s -> tracking 15.1 s -> planner
  closed -> hold 0.5 -> ease 2.0 -> standing
- Speech without torch: `SpeechDetector` runs Silero's ONNX file with onnxruntime directly (identical probabilities,
  max difference 0.0 on a recorded turn); `pyproject.toml`: local models (faster-whisper, Kokoro, silero-vad) in a
  `local` dependency group, installed by default on the laptop, skipped on the robot (`uv sync --no-group local`:
  271 MB vs 5.8 GB). `SPEECH_PROFILE=robot` lays `speech/config.robot.toml` over `config.toml` (XFM mic, C-Media
  speaker (name to check), no local STT fallback, TTS fallback a cloud voice); TTS fallback can be any engine
- Planner deps on the robot: numpy scipy mujoco onnxruntime tyro (321 MB venv; checked by running `--robot` in it)
- `tools/robot_install.sh` (copies to `~/gesture_conv`, sets up both environments, `--keys`, `--to-dir` tested
  locally: 768 MB) and `tools/robot_conversation.sh` (tmux `conv`: planner, speech, tracker)

### Open
- TTS for the robot not chosen (Cartesia vs Orpheus paid); `config.robot.toml`'s fallback = main engine for now
- Robot: `libportaudio2` present? device names for mic / speaker; `DEPLOY_PY` (which Python ran deploy.py)
- Step 1.5 with a live mic (only replayed sessions so far); step 2 (context gestures); step 3 (robot access)

## 2026-11-13: context gestures, built in sim (named gestures, emphasis, mood) + robot clip pack

Plan: `notes/context_gesture_plan.md` (written today: research + steps), part A (C0-C4) and M1-M2 built. Onboard
plan step 2.

### Research (details and sources in the plan)
- Others: the anchor paper and Semantic Gesticulator use an LLM + a semantic gesture library on top of audio-driven
  beats; Semantic Gesticulator's LLM writes the gesture name inline at the trigger word (fine-tuned 97.8% valid
  vs zero-shot 56.7%), Torshizi et al.: closed list + examples best, GPT-4 alone over-points at itself on "I".
  Mood on robots (Xu et al., NAO): modulate amplitude, hand height, head, speed. No paper gives rate rules.
- **BEAT2 data:** emotion is fixed by take number (checked against BEAT v1's per-take files: 65-72 happiness,
  73-80 anger, 81-86 sadness, ...); library v0 has 3-8 min per emotion per speaker. Happy takes move hands ~1.4x
  faster than neutral, sad 0.7-0.9x and 2-17 cm lower (all three speakers). BEAT2 `sem/` (gesture type, span,
  trigger word): 5.9 semantic gestures / min, 11.8% of talking time; self-pointing common (262), pointing at a
  listener rare (36)

### Built
- Speech: `speech/src/speech/context.py` (tags `{wave}` `{point:you}` `{point:me}` `{big}` `{nod}` `{shake}`
  `{emph}` `{mood:happy|sad}`; parse, carry across pieces, time to TTS words), stripped before TTS in
  `streaming.py`, sent with `/begin` (mood, early tags) and `/piece` (timed tags); `reply.json` `text` is clean
  (history), `tagged_text` keeps tags. `[context]` in `config.toml` (switch + prompt). Tests: `speech/tests/` (7)
- Generator: `gesture/context.py` (rate rules, moods, head / arm-size modulation applied at publish time),
  `stream.py` (named gesture forced onto its word, stroke 0.1 s before it, snapped to an accent; emphasis = intensity
  +1 sd, stroke-timing x4, big-reach units, calm before/after, arm gain + head dip; nod / shake on the head; mood
  ramps in 1 s, fades 5 s after the reply), `live.py` (tags in, `tags.jsonl`, summary), `named.py`
  (`gesture mine` / `named-pick`), `context_check.py`. `generate.candidates(ctx=...)`; named units excluded from
  beats. Tests: `tests/test_gesture_context.py`
- Named gestures: `gesture mine` -> `logs/gesture/named/*.mp4` review grids; `named_gestures.json` holds the top 3
  per tag (**provisional**). By eye: big and wave clear, point:me mostly, point:you unclear
- Tools: `speech/bench/context_session.py` (scripted 8-turn session through the real streaming path, Kokoro),
  `speech/bench/context_bench.py` (LLM tagging, with vs without the tag prompt)

### Results
- LLM (Haiku 5.5), 182 recorded + written turns: 0 tags spoken, 0 unknown, first piece 0.82 vs 0.86 s without the
  prompt. Happy mood on 40% of replies at first (my greeting example had one); tightened: 16%, and the right ones
  (jokes, good news; sad on loss / failure)
- Sim replays of the scripted session (40 ms delay; one with pushes), sparse and dense: **0 falls**, drift 8-10 cm;
  named strokes 0.10 s before their word, motion peak within 0.02 s of plan (two crossfade outliers 0.18 / 0.36 s);
  emphasis: chosen stroke 0.00-0.06 s from the accent, hands 1.3-4.5x the reply median before it, but **no visible
  hold after** it; mood (same 8 replies, forced): hand speed happy 0.81 (x1.53), neutral 0.53, sad 0.16 m/s (x0.29),
  sad hands 9 cm lower, happy head up 0.09 rad; 0 falls
- Named-gesture mining now skips candidates over 7 rad/s on head / arm joints (the first top two `big` were 10-11
  rad/s mocap spikes); comparison videos re-rendered with the new picks
- Videos to judge (same audio, same seed): `logs/gesture/context_compare/{1_beats_only,2_sparse,3_dense}.mp4`;
  mood (same tag-free replies, forced): `logs/gesture/context_moods/{neutral,happy,sad}.mp4` (silent)

### Robot: the planner could not have started on the K1 (fixed)
- `gesture live --robot` stitches from the library's source clips (absolute laptop paths, 2.3 GB folder) and
  imports `tools/ground_clip.py`, which loads GMR's K1 model for its joint order: none of that was copied by
  `robot_install.sh` (its `--to-dir` test ran on the laptop, where all of it exists)
- Fix: `uv run gesture clip-pack` -> `~/robotics/data/gesture/clips_v0.npz` (all 2,490 source clips, 98 MB),
  used when `$GESTURE_CLIP_PACK` is set (`robot_conversation.sh` sets it); `ground_clip.GMR_K1_JOINTS` when GMR is
  missing; `robot_install.sh` copies the pack (rebuilds it if older than the library / named gestures) and
  `ground_clip.py`
- Tested as the robot would run it: `robot_install.sh --to-dir` (862 MB), then the copied planner with a fake HOME
  (no GMR, no data folders), `$GESTURE_CLIP_PACK`, and a Python audit hook that fails on any read of a laptop-only
  file: the scripted session replayed in `--robot` mode with all frames planned in time, all 9 tags kept, planning
  <= 0.24 s per piece

### Open
- **[you]** grade `speech/runs/_bench/context_bench.md` (C1.5); pick named variants from
  `logs/gesture/named/*.mp4` (`uv run gesture named-pick --tag point:me --ids ...`; point:you may need a phone
  video); watch the 3 comparison videos and pick a rate (C4.3); mood recognition with silent videos (M3); a live
  test with the mic (`notes/live_test_script.md`, context section)
- Emphasis has no hold after the stroke; decide after watching

## 2026-11-14: live test with context gestures; short wave, arms_up, "sorry, what was that?", shorter replies

Boston's live test (speech `2026-11-14_14-39-28`, 21 turns, Cartesia voice; gestures `logs/gesture/live/2026-11-14_14-39-04`).
Liked: the robot can now do what it's asked (wave, point at me). Noticed: the wave was too long for a "hi" while
introducing itself (one wave doesn't fit every context); "hands in the air" only half worked (the LLM used `{big}`);
two misheard turns ("Um, ki tame cag?", "Boona.") got long confused replies; replies too long in general (median
20 words, up to 36 for yes / no questions) and "I don't have hands yet" in 5 replies.

### Changes
- **Two waves:** `{wave}` = quick greeting wave, cut from each AMASS wave (rise + first swing, crossfaded into the
  last swing and the way down: 1.5-2.4 s, `named.short_waves`); `{wave:long}` = the full wave (2.9-3.9 s) when
  asked to wave or for a goodbye. Prompt: no wave on every "nice to meet you"
- **`{arms_up}`**, mined by motion alone (both hands above head height, held >= 0.25 s; 42 candidates, top ones
  clearly both arms up). Review: `logs/gesture/named/arms_up.mp4`
- **Pre-start tags on the first 5 words** (was 2), at estimated word times: voice delay measured per reply
  (`MotionStream.note_voice_delay`: 0.25 s with Cartesia live, 0.51 s with Kokoro replays; median of the last 5)
  + 0.28 s per word. Their real word times are now logged when the piece arrives, so `context-check` measures them
- **Unclear speech:** `stt.py` keeps Whisper's per-segment `avg_logprob`; `transcript.json` `confidence` = the
  lowest. Re-transcribing the session: the 2 garbled turns -1.01 / -0.82, the 19 good ones >= -0.50; 70 older
  turns: 1 below -0.65 (also misheard). Below `[stt] unclear_logprob` (-0.65) the LLM gets `[unclear] <text>`;
  prompt: then (or when it makes no sense) just ask to repeat in a few words
- **Prompt:** most replies under 20 words, yes / no = one sentence; a limit only when it answers the question and
  never repeated; asked for a gesture -> just do it, no caveats

### Results
- The live session replayed through the new prompt (its own replies as history): median 13 words (was 20); garbled
  turns -> "Sorry, what was that? Say that again?" (7 words, was 17-22); "can you wave" -> `{wave:long}` "Sure,
  here's a wave!"; hands in the air -> `{arms_up}` "Hands up!"; "hands" mentioned once (was 5)
- Bench (55 turns): 0 braces spoken, 0 unknown tags, first piece 0.82 s with or without tags
- Sim, commands script (`speech/bench/context_session.py --commands`: hi, wave, hands up, point at me, point at
  yourself, big, bye) with pushes + 40 ms delay: all 7 tags kept, 0 falls; video
  `logs/gesture/context_commands/commands.mp4`. Gestures on word 2+ land near their word (big +0.16 s); on the first
  word 0.3-0.7 s late (their wind-up is longer than the time before the voice; arms rising just after "Hands up!"
  reads fine). Scripted conversation regression: 0 falls, all 9 tags kept. Tests: 44 + 7 pass

### Open
- How it "knows" it can't walk or dance: the system prompt lists what it can't do yet (stays in one spot, no camera,
  no hands). When walking is wired in (Booster SDK), change that line, or better, give it a tool (roadmap step 7)
- Commands beyond gestures (walk, dance, look at me) = tool calls, roadmap step 7
- Review list unchanged (grading sheet, picks: now also `wave`, `wave:long`, `arms_up`; comparison videos; mood videos)

## 2026-11-14: decision: motion vocabulary + learned selector (option C), plan written

Discussion after the live test: Boston found the named-gesture variants hard to pick because different ones fit
different moments, and wants many options with descriptors so the robot chooses. Options weighed (A richer tags +
descriptor matching, B matching by meaning with text embeddings, C a learned "next motion word" selector over real
clips, D a generator of new motion from motion tokens). **Chosen: C**, staged: stage 1 = all-speaker vocabulary
(descriptors, quality gate, clusters as motion words, fast robot-side units file), gate, then stage 2 = the learned
selector, kept only if it wins a blind test. D = next-semester research. **Personality:** all the variety now
(all 19 training speakers), narrow to a persona subset + style input later.

- Plan: `notes/motion_tokens_plan.md` (steps V1-V9, E1-E2, M0-M5, two gates, four parallel tracks). Starts after
  Thursday; V1 (downloads) may start before
- Facts gathered: `train-a` = 19 speakers, 23.1 h, 899 takes (library v0: 3 speakers, 7.8 h); on disk audio for
  391 takes, TextGrids for 17, `sem/` for all; `Units(library_v0)` loads in 5.2 s (-> ~17 s laptop / ~40 s Orin at
  ~66k units unless precomputed: step V6)
- Decisions made for Boston, to confirm: held-out speakers stay out of training; words via a pretrained word-vector
  lookup (no extra model on the robot); Tier B only as optional training sequences; runtime budget on the Orin
  (first frames <= 50 ms, piece planning <= 250 ms, startup <= 20 s, RAM <= 1 GB)

## 2026-11-14: motion vocabulary started: all-speaker data (V1), descriptors (V3), units file (V6), planner bench (V7), eval harness (E1)

Boston confirmed the four open decisions in `motion_tokens_plan.md` (held-out speakers out of training; words via a
pretrained word-vector lookup; Tier B only as optional training sequences; the Orin runtime budget) and started the
plan now instead of after Thursday: V1 downloads, plus tracks R and E developing on library v0. **Nothing the robot
runs changed**: new modules only, with their own entry point `uv run vocab` (to fold into `gesture` after 2026-11-19).

### V1: data for all training speakers
- `uv run python tools/beat2_fetch.py` (sets `train-a`, `val`, `heldout` from `segments.json`; resumable; every file
  checked against the repo's checksum, sha256 for wavs, git blob id for TextGrids): 779 wavs (4.85 GB) + 1,113
  TextGrids (0.13 GB) in ~15 min at ~6 MB/s. Anonymous Hugging Face downloads hit HTTP 429 (rate limit) on the
  per-file requests; the library waits and retries by itself (`hf auth login` would raise the limit). Log
  `logs/gesture/vocab/fetch_2026-11-14.txt`
- **Coverage 100%**: train-a 916/916, val 70/70, held-out 142/142 takes, audio + TextGrid. (916 = train / additional
  takes of training speakers with at least one Tier A clip; the plan said 899. The held-out speakers' 242 `train`
  takes were never segmented and aren't downloaded.)
- Jaw sync gate `uv run python tools/beat2_jaw_gate.py` (cached per take in `~/robotics/data/gesture/jaw_sync.json`,
  table `logs/gesture/vocab/jaw_gate_2026-11-14.txt`): **train-a 873/916 (95%)**, val 65/70, held-out 133/142
  - train-a 100%: Lawrence, Carla, Lu, Carlos, Jorge, Itoi, Luqi, Hailing; Wayne 105/107, Scott 76/77, Solomon
    104/107, Sophie 99/107, Miranda 97/107, Zhao 17/18, Tiffnay 20/22, Goto 18/21, Katya 18/22, Daiki 16/20,
    Kexin 17/22. Held-out: Ayana 20/27, Stewart 24/26, the rest 100%
  - Lags of +-2.00 s are the search limit (no match within +-2 s): Sophie's takes 27-31 in a row look like one
    recording block with a bigger offset (a wider search could recover them; not needed)

### V3: unit descriptors (on v0)
- `gesture/descriptors.py`; `uv run vocab descriptors` -> `~/robotics/data/gesture/library_v0_descriptors.npz` (9 s)
- Shape vector (66 numbers, for clusters and neighbours): each hand's trunk-frame path at 8 points (2 x 24), the 8
  arm joints at start and end (2 x 8), log mean / peak hand speed (2). Normalized per group (shared spread inside a
  group keeps the path's geometry), group weights paths 1.0, arm poses 0.5, energy 0.75
- Readable descriptors: duration, mean / peak hand speed, reach, size, height, left share, symmetry, held fraction,
  strokes, arms (still / left / right / both); `describe()` turns them into "both arms mirrored, wide, fast, chest
  height, 1 stroke". v0 medians: 1.26 s, 0.34 m/s (both hands summed), size 0.155 m, highest hand 0.11 m above the
  trunk origin; arms: both 12,473, right 2,911, left 2,675, still 2,455 of 20,514
- Check `uv run vocab neighbours`: `logs/gesture/vocab/neighbours/library_v0_seed0.mp4` (each row: a random unit, then
  its 5 nearest from other takes). Nearest distances 0.23-0.96 vs 2.34 for random pairs; in stills the rows look
  alike (one hand raised by the head; right arm out to the side; arms down). **Motion not yet judged by eye**

### V6: units file + memory-mapped clip pack (on v0)
- `gesture/units_file.py`; `uv run vocab build-units --clips-from ~/robotics/data/gesture/clips_v0.npz` ->
  `units_v0.npz` (**36.6 MB**, library 220 MB: every `Units` array, the frames of the 12 library clips named gestures
  use, descriptors) and `clips_v0/` (`.npy` folder, float32, 98 MB, opened memory-mapped). `load_units()` returns a
  real `Units`, `use_clip_pack()` installs the pack: `MotionStream` / `generate` unchanged
- Check `uv run vocab units-check`: 27 per-unit arrays equal before and after adding named gestures; session
  `2026-11-14_14-39-28` (8 turns) through `MotionStream` **identical frame for frame** from either source. Kept
  float32 (exact); float16 isn't needed since the memory map keeps the pack out of RAM
- `gesture/stream_replay.py`: a recorded session through `MotionStream` on a virtual clock (no physics, deterministic),
  used by the check and the bench

### V7: planner bench (laptop)
`uv run python tools/planner_bench.py` (each config in a fresh process; whole 21-turn session, persona Miranda; rows
appended to `logs/gesture/vocab/planner_bench.jsonl`):

| config | startup | RAM | piece ms med / p95 / max | first frames ms med / max | pre-start first ms med / max |
|---|---|---|---|---|---|
| library + `.npz` pack (**robot today**) | 21.8 s | 1133 MB | 124 / 300 / 396 | 95 / 199 | 85 / 148 |
| units file + `.npz` pack | 16.5 s | 823 MB | 122 / 301 / 390 | 93 / 191 | 84 / 148 |
| units file + mmap pack | **2.2 s** | 849 MB | 102 / 237 / 281 | **40 / 75** | **29 / 33** |

- **Finding: the `.npz` clip pack reads its whole 98 MB array the first time each clip is used** (`NpzFile[key]` loads
  the full array on every access; 67 ms per new clip on the laptop). Stance calibration touches ~300 clips (the
  startup), and stitching a piece 58 ms median / 155 max (1 ms memory-mapped). Expect worse on the Orin. Not changed
  (robot code before Thursday): Boston's call, see Next
- Peak RAM is the two MuJoCo `Grounder` models (~415 MB each with the K1 meshes), not the units: already over the
  1 GB budget whatever the library size
- With clips fast, foot lock is the largest cost per piece: 105 ms median / 250 max (published in 0.5 s chunks, so
  the first frames don't wait for it all)

### E1: evaluation harness (on v0)
`gesture/evaluate.py` + `gesture/textgrid.py`; `uv run vocab eval [--set heldout-val] [--selectors real v0 random]`.
Queries = held-out speakers' Tier A clips (their audio + TextGrid words, jaw-gated); `v0` / `random` = `gesture
generate`'s selection + stitch (no foot lock) + forward kinematics. Metrics: beat hits (as `gesture check`) also at
each selector's best lag; distinct motion words per minute (pilot k-means K=128 until V5); Fréchet distance of unit
shape vectors vs the real held-out units (real = split half, the floor); hand speed; unit reuse; selection time.

Baselines, held-out-val, 146 clips, 39.5 min (`logs/gesture/vocab/eval/2026-11-14_heldout-val_v0_baselines.json`):

| selector | beat hit (chance) | best (lag) | words / min | FD | hands m/s | unit reuse |
|---|---|---|---|---|---|---|
| real | 20% (20%) | 27% (+0.22 s) | 26.3 | 0.05 (split half) | 0.24 | - |
| v0 | 50% (26%) | 50% (-0.02 s) | 33.1 | 0.47 | 0.34 | 57% |
| random | 15% (18%) | 20% (-0.46 s) | 19.2 | 3.37 | 0.20 | 50% |

- Real people's stroke ends sit at chance on the accent itself and best ~0.2 s after it. v0's timing cost optimizes
  exactly the beat-hit metric, so a selector that moves like people would score lower on it: **read beat hits at the
  best lag, next to FD**, at the gates
- v0 is livelier than held-out people (0.34 vs 0.24 m/s) and reuses units a lot across clips (57% of picks repeat an
  earlier pick): a few "hub" units with cheap transitions win often. Input for V8 (variety)
- Semantic hits need sem labels per unit (V2): not in yet
- Tests: `tests/test_vocab.py` (TextGrid parser, descriptors, normalizer, Fréchet distance), 4 pass

Commits: `53d096a`, `14bc8b7`.

## 2026-11-14 (later): plan revised; library v1 (19 speakers), quality gate, motion words; words probe: no-go for stage 2; E1 through MotionStream

Boston asked how step 1 went and whether the plan needed changes, then: make the changes and keep going, robot
deployment later. **Plan revised** (`motion_tokens_plan.md`, "Revised 2026-11-14 after step 1"): the words probe (M2)
moves up as **stage 2's go / no-go**; V7 targets what was measured (clip loading, foot lock, the foot-lock models'
RAM), the search-within-clusters idea is dropped (search is 2-9 ms); E1 measures through `MotionStream` with frozen
descriptor scaling and pick-based diversity; viewer ratings (E2) decide both gates, numbers are guards.

### V2: library v1
- `uv run gesture build-library --speakers <19 training speakers> --out ~/robotics/data/gesture/library_v1.npz
  --workers 12` (51 s; log `logs/gesture/vocab/build_library_v1.txt`): **58,158 units, 6,938 clips, 22.3 h**; 856 / 899
  takes pass the jaw check. Units per speaker: Sophie 8,408, Miranda 7,846, Lawrence 7,055, Solomon 6,214, Wayne
  5,613, Carla 3,856, then 13 speakers with 99-2,250. v0's three speakers give exactly v0's 20,514 units
- `uv run vocab unit-labels` (`gesture/labels.py`) -> `library_v1_labels.npz` (and v0's): per unit the words in its
  audio window (unit frames + 0.44 s) and the next 1.3 s, the take's emotion, the overlapping `sem` annotation. 92% of
  units have words (median 3); sem kind: beat 50,085, iconic 2,623, metaphoric 2,300, deictic 1,374, other 1,395,
  none 381 (semantic gestures ~11% of units); emotion: neutral 45,454, each other emotion ~1.5-2.3k
- `uv run vocab descriptors --library ~/robotics/data/gesture/library_v1.npz`: v1 descriptors with **v0's frozen
  scaling** (`--normalizer-from`, default v0's file); arms: both 32,680, right 9,270, left 7,477, still 8,731

### Words probe (M2 step 0), `uv run vocab probe`
- `gesture/wordvec.py`: GloVe 6B 300-d from `sentence-transformers/average_word_embeddings_glove.6B.300d` (safetensors
  + JSON vocabulary, no pickles; read with numpy), first 50k words in float16 + the source's stop list ->
  `~/robotics/data/wordvec/glove300_50k.npz` (34 MB). `uv run vocab wordvec`
- `gesture/probe.py`: softmax regression (torch, CPU: the laptop GPU had dropped out again) predicting each unit's
  motion word (k-means on shape vectors) from speaker + emotion, + audio window features, + content-word vectors
  (window and next 1.3 s, PCA 64 each), + the previous unit's motion word; control: word features shuffled across
  units. Takes split 70 / 15 / 15, weight decay picked on val, reported on test
- **v0 pilot (K=128, 3,155 test units)**, log-loss in nats (lower is better), `logs/gesture/vocab/probe_2026-11-14.txt`:

| inputs | log-loss | perplexity | top-5 | semantic units |
|---|---|---|---|---|
| frequency only | 4.581 | 97.6 | 15.0% | 4.818 |
| speaker + emotion | 4.102 | 60.4 | 26.8% | 4.449 |
| + audio | 4.038 | 56.7 | 30.3% | 4.377 |
| + audio + words | 4.173 | 64.9 | 28.8% | 4.501 |
| + audio + shuffled words | 4.209 | 67.3 | 26.2% | 4.547 |
| + audio + prev | 3.078 | 21.7 | 56.6% | 3.327 |

  Words: worse than without them, barely better than shuffled words (also on the semantic units); the semantic kind
  (beat / deictic / iconic / metaphoric) isn't predicted above its base rate by anything. The previous motion word
  helps most, but partly by construction: the shape vector includes the start arm pose = the previous unit's end
  pose, which retrieval's transition cost already uses
- **v1 (K=256, 856 takes, 9,216 test units)**, the go / no-go:

| inputs | linear log-loss | top-5 | semantic units | MLP log-loss | MLP top-5 |
|---|---|---|---|---|---|
| frequency only | 5.356 | 4.6% | 5.619 | | |
| speaker + emotion | 4.471 | 26.6% | 4.946 | 4.412 | 27.3% |
| + audio | 4.410 | 28.5% | 4.905 | 4.341 | 29.2% |
| + audio + words | 4.537 | 27.3% | 5.053 | 4.391 | 28.7% |
| + audio + shuffled words | 4.570 | 26.0% | 5.072 | 4.421 | 27.5% |
| + audio + prev | 3.514 | 50.9% | 3.994 | 3.346 | 51.5% |

  (MLP: one hidden layer of 256, dropout, early stopping on val: `uv run vocab probe --mlp`, the check that a linear
  model isn't hiding it.) Words against shuffled words (same size, same overfitting): **0.033 nats linear, 0.030
  MLP**; audio 0.061 / 0.071; and words still lose to no words with either model. Semantic kind: words 0.459 vs
  shuffled 0.468 (a trace of information, no prediction changes). **By the plan's rule: no clear gain from words, so
  stage 2 shrinks** (M3-M5 wait; decision recorded for Boston in `motion_tokens_plan.md`). Meaning carried by words
  reaches the robot through the LLM's context tags instead (named gestures, emphasis, mood)

### E1 through MotionStream
- `stream` / `stream-random` selectors (`evaluate.StreamRun`): all held-out clips as one session through
  `MotionStream` (each clip a reply, cut into ~3 s pieces at word boundaries, /begin with pre-start 0.8 s before the
  voice, first piece 0.2 s before, later ones ~1 s ahead), the published joint positions measured by forward
  kinematics. `stream_replay.run_events` takes generated events (raw audio) as well as recorded sessions
- Frozen measuring: v0's descriptor scaling for every library; motion-word centroids fit once on v0
  (`eval_centroids_k128.npz`). Diversity from picks: share repeating a pick of the last 60 s; word entropy (bits)
- The 50% reuse of random retrieval in the first baselines was not a bug: **hub units**. No unit repeats within a
  clip, but across clips the transition cost keeps choosing the same few (one v0 unit 27 times, 82 units 5+ times);
  random picks only the candidate list, so it has hubs too. In a long session they come back once the 60 s gap
  expires: V8 needs a usage penalty
- **Held-out-val, 146 clips, 39.5 min, persona all speakers** (`logs/gesture/vocab/eval/2026-11-14_heldout-val_v{0,1}_stream.json`):

| | beat hit (chance) | best (lag) | FD | hands m/s | word bits | session unit reuse |
|---|---|---|---|---|---|---|
| real | 20% (20%) | 27% (+0.22 s) | 0.05 floor | 0.24 | 4.98 | - |
| v0 stream | 39% (23%) | 40% | 0.63 | 0.42 | 5.21 | 56% |
| v0 stream-random | 18% (19%) | 21% | 1.50 | 0.27 | 4.50 | 37% |
| **v1 stream** (gate, 12 cm) | 40% (24%) | 40% | **0.39** | 0.36 | 4.86 | **37%** |
| v1 stream-random | 22% (24%) | 27% | 0.18 | 0.31 | 4.97 | 15% |

  v1 beats v0 on every guard (FD, energy, reuse; beats the same; no repeats within 60 s for either). Through
  `MotionStream` beat hits are 39-40%, not the offline 50%: pieces, pre-start and running loudness normalization cost
  alignment. On v1, random selection is closer to real people's motion distribution than retrieval (FD 0.18 vs 0.39):
  with 19 speakers the pool resembles people, and retrieval's activity target makes it livelier than people (0.36
  vs 0.24 m/s): a V8 tuning target. FD measures typical motion, not fit to the speech: ratings decide. Planning times
  of these runs are not comparable (three CPU jobs at once)

### V4: quality gate, `uv run vocab quality` (`gesture/quality.py`)
- Drops: head / arm joint > 7 rad/s (1,201 units), trunk over one leg (side shift). At retrieval's 8 cm limit only 67%
  survived (Wayne 43%, Lawrence 49%), so **`uv run vocab foot-lock-sweep`** measured foot lock's reach: 40 units per
  side-shift bin, each between two calm Miranda units (their stance), foot-locked: 0-14 cm 199/200 reached (legs
  > 3 rad/s in 3), 14-30 cm 39/40 (5 fast). **Limit 12 cm**: keeps **53,697 of 58,158 (92.3%)**; Lawrence lowest
  (73%: leans over one leg, 412 joint spikes), Katya 78%, Carla 82%. Information only: twist > 20 deg at start / end
  14,394, clip had Gate 1 flags 9,483. Still to do for V4's check: a 10-minute mixed replay in sim with pushes + delay

### V5: motion words, `uv run vocab clusters` (`gesture/clusters.py`), kept v1 units

| K | spread | size min / median / max | words >= 20 units | speakers per word | top speaker share |
|---|---|---|---|---|---|
| 256 | 0.63 | 7 / 160 / 898 | 99% | 12 | 42% |
| 512 | 0.58 | 1 / 80 / 453 | 93% | 9 | 49% |
| 1024 | 0.54 | 1 / 38 / 364 | 75% | 7 | 54% |

  (random unit pairs 2.34 apart.) **K=512 is the candidate** (largest with >= 20 units in most words), pending the look:
  `uv run vocab cluster-grids --k 512` -> `logs/gesture/vocab/k512/grid_{0..4}.mp4` (each row one random word, 6
  members from different takes; `grids.json` names the rows). Stills: rows mostly alike. Auto names repeat ("both
  arms mirrored, wide, fast, waist height" for several words): the readable descriptors don't capture path direction

### V7: foot-lock models' RAM
- Each `Grounder` model is ~200 MB resident (two per planner ~400 MB); buffers 38-49 MB (collision trees over 88k /
  120k mesh vertices), `malloc_trim` returns only 60 MB. **Compiled without mesh geoms (MjSpec), both models take
  ~20 MB together with identical body positions** (16 primitive geoms left, feet included). Not changed: it's
  `tools/ground_clip.py` + `MotionStream` (robot path); first confirm grounding / foot lock read no mesh geometry

Commits: `6d1d493`, `cebc542`, `c6e9275`, and the closing commit.

## 2026-11-15: words follow-ups and the sequence-only test (stage 2 question)

Boston chose (b), the sequence-only test, and asked why words aren't predictive. Added three tools and ran everything
overnight on the laptop CPU (GPU dropped out again; 6 threads, a package-temperature watchdog pausing at 88 C, and
`tools/laptop_build_governor.sh` with the new `GOVERNOR_PATTERN`; chassis stayed < 65 C, 0 governor cycles; the
first try with 14 threads ran the package at 91-100 C and was restarted).

### Setup
- `uv run vocab word-check` (`gesture/word_check.py`): per word group, expected direction written first; effect vs the
  same speaker's other units with length and word count removed; null = 362 other words.
- `uv run vocab probe-regress` (`gesture/probe_regress.py`): no clusters, ridge regression onto the continuous movement
  vector and readable descriptors (kept units only).
- `uv run vocab probe --target movement` (motion words from movement only: paths relative to their start + energy, no
  poses), `--history2` (word two back), and a "+ prev pose" control (previous unit's end arm pose) in every run.
- Bug fixed: the probe's setup took ~15 min because `lab["words"][u]` re-read the whole npz array per unit; now 0.3 s.
- Logs: `logs/gesture/vocab/probe_*_2026-11-15.txt`, `word_check/`, `probe/*_regress.json`, `overnight_2026-11-15.log`.

### Results
Word check (cm, after speaker / length / wordiness): big words +2.1 size (huge +5.3, everything +3.2), up words +1.4
height, down words +1.35 height (wrong way), me / my -0.5 reach, small words -0.8 size (n.s.), you / your 0. None stands
out against other words (z 0.2-1.8; other words shift these by +-0.8-1.3 cm, topic / mood of the take).

No-cluster probe (R^2 on test takes): words vs shuffled +0.001 movement, +0.01 size / reach / held share; previous pose
explains far more (movement 0.016 -> 0.169, reach 0.23 -> 0.47, height 0.19 -> 0.47).

Cluster probe, test log-loss (lower better), gains in nats:

| run | words vs shuffled | prev word on top of prev pose | prev2 on top |
|---|---|---|---|
| movement K256 linear, seeds 0 / 1 / 2 | +0.013 / +0.013 / +0.018 | -0.024 / +0.011 / +0.003 | -0.15 / -0.13 / -0.14 |
| movement K256 MLP | +0.018 | -0.135 | -0.09 |
| movement K128 / K512 linear | +0.013 / +0.007 | +0.062 / -0.217 | |
| shape K256 linear | +0.033 | +0.198 | -0.16 |
| shape K256 MLP | +0.030 | -0.046 | -0.12 |
| shape K128 / K512 linear | +0.027 / +0.032 | +0.164 / +0.148 | |

Words + audio is worse than audio alone in every run (the word inputs cost more than they carry).

### Takeaways
- Words carry a real but small signal, the same sign in every run (+0.01-0.03 nats, ~1% R^2); BEAT2 (people alone,
  answering to a camera, ~90% beat gestures, no listener or task) has little meaning-driven motion to learn from.
- The previous motion word's gain is pose continuity: with the pose given to a nonlinear model it adds nothing, on
  either target; the linear shape gains are pose the linear model can't use. Two back adds nothing anywhere.
- So no rhythm / sequence structure beyond "where the hands are" that a sequence model could add over retrieval's
  transition cost. Stage 2 as a learned selector on BEAT2: no-go. Meaning stays with the LLM's context tags; the
  word check suggests one cheap use: size / height modulation for image words ("huge", "everything", "top").

## 2026-11-15 (later): stage 2 closed; V8 sweeps: joins add the extra speed, a calmer energy target fixes most of it

Boston closed stage 2 (no learned selector this semester) and asked for the next step: V8. Pushed `24ef591`.
Laptop restarted at 07:02 (clean power-off, new kernel 7.0.0-43); sweeps are now detached, restartable scripts in
`logs/gesture/vocab/v8_*.sh` (skip finished runs).

### Setup
- `vocab eval --gen key=value` overrides any `GenCfg` field; stream runs now report hand speed near joins (+-0.24 s)
  vs inside units, joins / min, and the share of joins that are real continuations.
- New `GenCfg` settings, **all off by default** (robot path unchanged; tests 51 pass): `w_usage` (reuse penalty),
  `continuations` + `w_continue` + `continue_stretch` (offer each candidate's real successor from its recording),
  `activity_bias` (shift of the intensity target), `speakers` (persona as a list).

### Results
- Where the extra speed comes from (24 clips, retrieval, speaking): published 0.37 m/s, the same units in the library
  0.29; near joins 0.42 vs 0.35 inside; idle 0.065 vs library 0.019. Foot lock changes nothing. Units are cut where
  hands pause, so joins should be the slowest moments; the crossfade between poses makes them the fastest.
  Also inside units retrieval runs above real people: `activity` is z-scored per take, so nothing calibrates
  absolute energy.
- Sweeps, 48 held-out-val clips (`logs/gesture/vocab/eval/v8_*.json`; FD noise ~0.05 at this size): pose matching x2
  / x4 barely slows joins (0.40 -> 0.38); longer speech segments: 41 -> 28 joins / min, hands 0.32 but FD 0.27 -> 0.39
  and hits 38 -> 32%; reuse penalty 0.5 / 1.0: reuse 17 -> 3 / 1% but FD 0.33 and faster hands; no speaker-switch
  cost: no change; idle segment length: no effect in this eval (little idle); continuations without a bonus: 2% of
  joins, with bonus 1 and 30% stretch: 36%.
- Full held-out-val (146 clips, 39 min; real: hands 0.24, FD floor 0.05, hits 20%):

| setting | hands | near joins | inside | FD | hits | reuse | continuations | variety bits |
|---|---|---|---|---|---|---|---|---|
| baseline | 0.36 | 0.40 | 0.34 | 0.33 | 40% | 41% | 1% | 5.05 |
| `activity_bias=-0.6` | 0.27 | 0.33 | 0.23 | 0.19 | 37% | 38% | 1% | 4.91 |
| + `w_transition=2` | 0.26 | 0.32 | 0.22 | 0.16 | 37% | 38% | 1% | 4.73 |
| + continuations (bonus 1, 30%) | 0.27 | 0.28 | 0.26 | 0.15 | 31% | 35% | 40% | 5.19 |

- Planning time (balanced profile held fixed; the governor leaves power-saver after a job and muddied the sweep
  timings): median 155-160 ms in all; one piece in 155 is slow (463 ms calm, 734 ms with continuations), all of it foot
  lock on one stance (5 ms / frame vs 0.6); first frames still out in 46-137 ms.

### Takeaways
- `activity_bias=-0.6` is the clear single fix: real hand speed, FD 0.33 -> 0.19, hits -3 points, no runtime cost.
- Calm + pose x2 vs calm + continuations can't be told apart on numbers (FD 0.16 / 0.15; continuations: slower joins,
  more variety, fewer accent hits): E2 ratings decide. Both are presets for v1, not defaults: `GenCfg` defaults stay
  as the robot runs them until after Thursday.
- Foot lock needs a guard for the rare slow stance (V4's planned second pass).

## 2026-11-16: E2 ratings: people prefer v0 over the v1 calm presets

### Setup
- Rating page "K1 Gesture Ratings" (claude.ai artifact, private): 12 `heldout-test` clips (2 per speaker: kieks, nidal, li, ayana, yingqing, stewart), each in 4 versions side by side with the real voice, shuffled per clip, opaque codes (`logs/gesture/rating/e2/key.json`). Each version rated 1-5 on "looks natural" and "fits the speech", plus a best pick and notes. Videos from `uv run vocab rating-clips` (commit 4a7724c).
- Versions: `real` (the speaker's own motion retargeted), `v0` (robot today: library v0, persona 9_miranda), `v1_calm` (library v1, 19 speakers, gate, `activity_bias=-0.6 w_transition=2`), `v1_cont` (calm + continuations).
- 3 raters, all 12 clips each: two friends (friend 1 with Boston sometimes giving input; friend 2) and Boston. About 45 min per person.
- Analysis: `uv run python tools/rating_summary.py <ratings.json> logs/gesture/rating/e2/key.json` → `logs/gesture/rating/e2/results_2026-11-16.txt` (ratings backup `ratings_2026-11-16.json`).

### Results (mean over 3 raters × 12 clips)
| | real | v0 | v1_calm | v1_cont |
|---|---|---|---|---|
| Looks natural | **3.53** | 2.78 | 2.69 | 2.92 |
| Fits the speech | 3.36 | **3.56** | 2.94 | 3.00 |
| Best picks (of 36) | **14** | 13 | 3 | 6 |

- Paired differences (95% CI from resampling clips):
  - v1_calm − v0: natural −0.08 [−0.75, +0.56], fit −0.61 [−1.22, +0.06].
  - v1_cont − v0: natural +0.14 [−0.36, +0.64], fit −0.56 [−1.11, −0.06].
  - v1_cont − v1_calm: natural +0.22, fit +0.06 (both inside the noise).
  - real − v1_calm: natural +0.83 [+0.14, +1.47].
- All three raters ranked the versions the same way on fit: v0 ≥ real > v1. Agreement between raters: r 0.37–0.56.
- No screen-position effect: D 3.31 vs A–C 2.8–2.9, with order shuffled.
- Repeats: all three answered "some".

### What people said (letters decoded with the key)
- **Side-to-side torso twitch / leaning / "posturing to fight"**: mostly v1. Examples: v1_cont c01, c05, c10, c11 ("torso moved a lot"); v1_calm c08 ("glitching back and forth"). One real clip also got this note (friend 2, c05).
- **Hand jitter**: in every version, real included (real c09 "hand flicks very often", c12 "slightly more jittery"). So part of it is in the retargeted data, not the generator.
- **Arms locking in place / hands still in an awkward spot**: v1_calm c04; real c01, c11.
- **What Boston liked**: hands at the sides, then a clear gesture on a stressed word ("but" in v0 c04, the swipe in v0 c11, the quiet-then-big contrast in v1_calm c02). Hands held in front without doing much read badly.
- **Stance differs between the 4 robots**: expected, since the generated foot lock and the real stance differ.

### Takeaways
- **Gate 1 fails for both v1 presets: keep v0.** v1 is no more natural, and it fits the speech worse. Continuations helped a little, but not clearly.
- **The calm preset matched the wrong target.** V8 tuned hand speed and FD toward real people's statistics, and that removed contrast: people rate rest-then-gesture higher than steady motion. Lower FD / speed error did not mean better ratings.
- **The torso twitch is the most specific v1 complaint.** Likely cause: joins between units from different speakers with different trunk lean and stance. The persona list (V8 leftover) is the direct test. A trunk roll/sway rate per version would confirm it before the next round.
- **Small study**: 3 raters × 12 clips gives CIs of about ±0.6. Good enough to reject "v1 calm is better"; not good enough to rank v1_cont against v1_calm.

### Plan changes (decided the same day; `motion_tokens_plan.md` "Revised 2026-11-16")
- **v0 stays the robot's generator and becomes the base to improve.** Timing is its strength (fit 3.56, above real); naturalness is its weakness (2.78), and the notes on it are join glitches. First try: v0 + smoother joins, no `activity_bias`. Improvements reach the robot as `GenCfg` settings after Thursday.
- **Stage 1 aims at v0's style with more variety**, not at real-people statistics; presets are tuned on ratings, E1 numbers are guards.
- **v1 gets one more chance with a persona list** (speakers like Miranda) + continuations, no calm. Its case is variety over long sessions.
- **V9 named gestures feed v0** whatever gate 1 says.
- **Thursday first**: nothing here touches the robot; round 2 waits until after 2026-11-19.

## 2026-11-17: robot session made ready: probe, memory-mapped clips, audio devices, replay mode, session plan

Goal: everything that can be done without the robot, so the next robot time is the deployment. Plan for that
session: **`notes/robot_session_plan.md`** (8 stages, each adds one new thing; replaces the planned
`robot_session_2026-11-19.md`).

### Built
- `tools/robot_probe.sh` (from the laptop; `--sound`, `--local`): clock vs laptop, memory, disk, load, tools
  (`tmux`, `libportaudio2`, ROS setup, tracker Python), what is installed, https round trips to Anthropic / Groq /
  Cartesia, sound cards, who holds them, a 4 s mic recording with its level, beeps + mic level, the devices the
  speech loop would take. Problems as `!!` lines; output and WAVs in `logs/robot_probe/<time>/`
- Clip pack memory-mapped on the robot: `gesture clip-pack` also writes `clips_v0/` (.npy files);
  `$GESTURE_CLIP_PACK` may be that folder (`generate._clip_pack`); `robot_install.sh` copies the folder (by
  checksum), `robot_conversation.sh` uses it. `Units(library)` unchanged (units file stays for after the session)
- Audio devices: `find_device` takes a list and picks the first that opens at the loop's rates (mic 16 kHz, voice
  24 kHz, mono); `speech.audio --devices` prints which devices open. `tools/robot_audio.sh` finds the USB mic /
  speaker cards and defines ALSA plug devices `k1_mic` / `k1_speaker` in `~/gesture_conv/asound.k1.conf`, used
  through `$ALSA_CONFIG_PATH` by our processes only (Booster's `/etc/asound.conf` untouched).
  `config.robot.toml`: `input_device = ["k1_mic", "XFM", "pulse", "default"]`, `output_device = ["k1_speaker",
  "pulse", "default"]`
- `robot_conversation.sh`: speaker to `VOLUME` (60%), sources the ROS setup for the tracker, `--no-tracker`
  (speech only), `--replay <name>` (recorded replies with voice + gestures, no mic; `replay/ctx_commands`,
  `ctx_script` copied by the installer), `TRACKER_ARGS` (`--dry-run`, `--exit-mode damping`), waits 120 s for the
  planner. `gesture live`: `--replay-delay-s`, `--replay-player`
- `booster_deploy` commit `67a812b` (local, not pushed): `k1_gesture_live` + `shared_reference.py` committed,
  guide section 4

### Found and fixed
- **A bare sound card refuses the loop's sample rates** (laptop `hw:0,0`: "Invalid sample rate" at 24 kHz and
  16 kHz; PortAudio doesn't convert). The robot config named the C-Media card directly: the speech loop would
  likely have failed at start. Hence the plug devices + fallback list
- **`httpx` missing in the robot's slim speech environment** (Cartesia and ElevenLabs import it; on the laptop it
  comes with the local models; the SDKs use `httpx2`). Now a direct dependency. Found by running
  `speech.testset run` from the installed copy with `SPEECH_PROFILE=robot`
- **One unreadable frame cost a 2 s fade-in.** The planner rewrites ~20 s of frames every 20 ms; a read that lands
  in a write (longer when the planning thread takes the interpreter mid-write) gave "torn" → hold → fade-in from
  scratch: 4 times in a 7-minute rehearsal. Reader now waits up to ~4 ms for the write; `LiveReference` treats a
  gap ≤ 0.1 s while tracking as a blip (holds that step, then tracking). 2 new tests
- `robot_conversation.sh` never sourced the ROS setup (on 2026-11-12 it was typed by hand)

### Rehearsals (installed copy via `robot_install.sh --to-dir`, `fake_robot.py` running `k1_gesture_live`)
| Run | Result |
|---|---|
| 21-turn session `2026-11-14_14-39-28`, before the reader fix | no fall, 404 s; 4 torn frames → 4 fade-ins; tilt max 18.3° |
| same, after | no fall; 2 torn → 2 one-step blips; tilt max 8.8°; loop 20.0 ms median (p99 24.1); arms 3.4° mean error; frames not planned in time 0; planner ready in 6.7 s, 1.08 GB peak |
| `--replay ctx_commands` with 25 s delay | no fall, 7 tags kept, tilt 8° |
| `--dry-run` | 0 commands sent, `check_dry_run.py`: no problems |
| slim speech install, 2 test-set turns | first audio 1.22 / 1.46 s, 0% words wrong |

- The 18.3° tilt was the robot following the reference: idle unit 19410 (`miranda_1_10_10_t160-180`) bows 22.6°
  forward with the trunk staying over the feet (0.4 cm). Timeline tilt p99 10.6°. Not changed; watch bows on the
  gantry (plan stage 6)

### Open
- Not testable here: real mic / speaker through Python, three programs on the Orin, a live mic against
  `gesture live --robot`, echo (list at the end of the plan)
- `tmux` is not on the laptop, so `robot_conversation.sh` itself only passed `bash -n`; its planner, speech and
  tracker commands were each run by hand from the installed copy
- [you] Cartesia credit; optional `speech/.env.robot` with spend-limited keys (`--keys` copies `.env` otherwise)

## 2026-11-17 (later): before round 2: trunk glitch traced to Sophie's takes, hand jitter is in the recordings, round-2 clips + page

Everything in `motion_tokens_plan.md` E1–E2 item 4 that needs no review, plus V8's persona list and V9's mining. Nothing here touches what the robot runs (`generate.py`, `stream.py`, `live.py`, `named_gestures.json` unchanged).

### Setup
- `vocab rating-clips` now takes `--versions` (presets in `rating.PRESETS`), one `--out` folder per round, `--skip N` (new clips from other takes), `--no-render`, and saves `poses.npz` (the rendered frames as qpos). Round 1's motions regenerated: frame-identical to the videos people rated (PSNR inf on 8 checked).
- New `vocab rating-metrics`: trunk sway, hand jitter and rest / gesture contrast per clip × version, and their correlation with the ratings (`logs/gesture/rating/e2/metrics_2026-11-17.txt`, `metrics.json`).

### Results
**1. Trunk (round-1 clips, mean of 12).** Sideways trunk speed: real 2.7 cm/s, v0 1.6, v1 calm 3.0, v1 calm + continuations 3.2; fast sideways movements per 10 s: 1.4 / 0.5 / 2.4 / 2.3. So v1 swayed about twice as much as v0, at the level of real people.
- **The "glitching side to side" notes were something else: a data fault.** v1_calm c08, v1_cont c05 and c10 have one-frame trunk jumps (0.5–1 cm in a frame, 5–17 m/s² against ≤ 3 elsewhere). All three are units from **Sophie's `_1_` takes**, and the jump is in the source clip (`raw_pos`), not from foot lock or joins. In library v1, 62% of units from Sophie's `_1_` takes have a jump above 4 m/s²; her `_0_` takes 0.9%; Miranda 2.4%.
- **Quality gate: new drop rule `trunk_jump`** (trunk over feet accelerates > 4 m/s² in one frame). Gate keeps 83.8% (was 92.3%); Sophie 66%. Old gate file kept as `library_v1_quality_2026-11-14.npz`. With it, v1's worst clip is 2.9–3.6 m/s².

**2. What tracks the ratings (48 clip × version pairs, within clips).** "Fits the speech": hand speed p90 **+0.64**, share of time hands held −0.57, **hands raised but held still −0.51**. "Looks natural": nothing above 0.38 (p90 +0.38, trunk turn rate +0.37). Trunk sway and jitter: no relation to either score. The p90 / median "contrast" ratio: +0.01 with fit.
- So the number that matches "fits" is how big the big moments are and how little time the hands are parked in front. v0: hands held in front 7% of the time, low 36%; v1 calm 35% / 9%; real 44% / 3%.

**3. Hand jitter is in the human recordings** (`tools/jitter_source_check.py`, 1,463 library clips): K1 arm shaking above 5 Hz follows the human's shoulder + elbow shaking from clip to clip (r 0.90, K1 / human 0.91); only 0.4% of clips shake > 2× their human. Shakiest speakers: Daiki, Lawrence, Katya, Hailing, **Miranda** (v0's persona). On the rating clips v0 had the most hand jitter (4.0 cm/s vs real 3.4).
- Test fix: `tools/clip_pack_lowpass.py` → `clips_v0_lp6/` (head + arm joints low-passed at 6 Hz, zero phase; median largest change 0.9°). As version `v0_lp`: jitter 3.8 → 2.6 cm/s, p90 hand speed 0.79 → 0.78 (gestures keep their size).

**4. Persona list** (`vocab persona`: a stance as steady as Miranda's, hands not parked in front): **Solomon, Miranda, Hailing**, 5.7 h of the gated 18.5. On the round-1 clips `v1_persona` (smoother joins, no calm): trunk 2.0 cm/s and 0.4 fast movements per 10 s (v0 1.6 / 0.5; all 19 speakers with the same settings 3.0 / 1.9); hands held in front 23%; p90 0.74 m/s (v0 0.82).

**5. Round 2 is ready to rate**: `logs/gesture/rating/e2r2/` (12 new `heldout-test` clips, `--skip 2`; real · v0 · v0_smooth · v0_lp · v1_persona; 60 videos, `key.json`). Page "K1 Gesture Ratings 2": https://claude.ai/artifact/B5qhZUheSjttyP25XRgYxi (private; ratings store checked empty and readable). `tools/rating_summary.py` now takes any version set (round-1 output unchanged).

**6. V9 mining over 19 speakers** (`vocab named-mine` → `logs/gesture/named/v1/`, review grids + `candidates.json`; writes nothing the robot loads): point:me 268 candidates from 18 speakers, point:you 38 from 10 (was 13 from 3), big 123 from 15, arms_up 53 from 9; 47 dropped for trunk jumps.

### Takeaways
- **v1's torso complaint had two causes, both now handled offline**: noisy trunk data in one speaker's takes (gate rule) and mixing speakers with different stances (persona list).
- **"Contrast" as a ratio didn't hold up; "big clear moments, hands not parked in front" did.** Use p90 hand speed and the held-in-front share as the E1 guards for presets.
- **Jitter can't be fixed by better retargeting; smoothing the clips can.** Whether people see the difference is round 2's `v0` / `v0_smooth` / `v0_lp` comparison.
- **Sophie's `_1_` takes are also in the tracker's training set** (`train-ab:v0`): the tracker is asked to follow that trunk noise. Added to the data follow-ups.
- Motion words (`_clusters_k512`) were built with the old gate; units the new rule drops are still in them (retrieval skips them by the gate file). Rebuild after the k512 review.

## 2026-11-24: industry scan (humanoid companies) → listening plan; barge-in plan gets the early duck + body duck

Research and planning only; no code, runs or robot time. (Barge-in B1 code from the same day is in commit `6d300b1`; B2 is in progress separately.)

### Setup
- Web scan of ~15 humanoid / social-robot companies for design patterns (code is rarely public): Pollen (Reachy Mini), Engineered Arts (Ameca), Disney (BDX, Olaf), Furhat / KTH, Fourier GR-3, AgiBot X2, 1X NEO, Tesla Optimus, Figure (Helix, Helix 02), NVIDIA (SONIC), Google DeepMind (Gemini Robotics-ER), Boston Dynamics + TRI, Booster, Unitree; plus full-duplex speech models and dyadic listener datasets. Written up in `notes/industry.md` with sources.

### Results
- **Most useful open code: Pollen's Reachy Mini conversation app** (Apache 2.0). LLM tools (`play_emotion`, `move_head`, `head_tracking`, `idle_do_nothing`, `remember` / `forget`...): a template for roadmap step 7. Its barge-in ducks to 25 % on the first VAD candidate, stops only on confirmation, restores after 64 ms; its body goes still while it decides.
- **`barge_in_plan.md` already ducked then stopped**; added from Reachy: duck earlier (B3 tries `min_speech_ms` 100 / 200 / 300, ≤ 1 false duck per reply), `unduck_ms`, and a **body duck** (`body_duck_gain` 0.4: arm gain + head hold through `Modulation`, new `/duck` endpoint, replayed in the sim).
- **BEAT2 conversation takes = real listening data** (partner was remote, only the actor recorded). Counted over the 154 `additional` takes: 26 h, **3.3 h of silences ≥ 1 s**, **speech onsets after ≥ 1 / 2 / 4 s of silence: 4,071 / 1,468 / 739**; most after ≥ 2 s: Miranda 223 (our idle persona), Ayana 172 (held out), Scott 172, Lawrence 171, Carla 171. No partner audio, so they show *how* people listen and start talking, not *what* they react to.
- **Corrections to the first scan:** a "thinking" look before every reply (Ameca's look-away) rejected: the same look each turn reads as robotic. Learned turn-taking (Furhat's VAP vs a silence rule) is mostly in place already: Smart Turn since 2026-11-08 (endpoint 0.32 s median); what VAP adds is predicting the turn end before the silence and backchannel (nod) timing.
- New **`notes/listening_plan.md`** (roadmap step 7b; replaces `gesture_plan.md` step 8's listening item): L0 measure listening vs talking and the −2 … +1 s window around onsets → L1 listening idle from real listening segments → L2 the first second of a real onset in the thinking gap (varied by construction, chosen by fit) → L3 nods (rule, then VAP) → L4 head turned to the speaker via the SDK's DOA → L5 listener motion from the other person's speech with dyadic data (Seamless Interaction, 4,000+ h; next semester). Each piece kept only if preferred in a blind A/B.

### Takeaways
- Companies that sell conversational robots invest most in **always-on idle, listening and the switches between turns**, not in speaker gestures. That's our biggest gap, and BEAT2 already has the data for its first steps.
- Industry splits slow language models from fast motion control (Figure: 7–9 Hz / 200 Hz / 1 kHz), as our LLM → 50 Hz reference → tracker does; our explicit joint-reference contract is the inspectable version of their latent interfaces.
- Listener behavior on humanoids is less studied than speaker gestures: a possible paper angle (check the literature first, from SynerGest, arXiv 2610.24031).

## 2026-12-08: observation-history tracker (History10) loses to `y1r48dhc` at 6k and 10k iterations: experiment closed

Training runs from 2026-11-24 on the club GPU (over SSH from off campus); the 10k eval ran today. Roadmap exit criterion 8.

### Setup
- Club PC before starting: GPU idle (835 MiB display only), 138 GB free (93%); the two big leftovers in the cleanup list (`logs/motions/beat2-full-torso-train-ab.npz`, `artifacts/beat2-full-torso-train-b:v1`) were already gone. Repo `~/bmcox2/booster_mjlab` fast-forwarded 56 commits (`c454ee7` → `f2da302`), no local changes. Jobs in tmux sessions named `bmcox2-*` (shared account), closed afterwards
- Same settings as `y1r48dhc` except the task:
  ```
  source ~/bmcox2/.wandb_env; E=bmcox2-university-of-illinois-urbana-champaign
  uv run train Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation-History10 \
    --registry-name $E/motion_upload/beat2-full-torso-train-ab:v0 \
    --env.scene.num-envs 4096 --agent.max-iterations 6000 --agent.seed 42 \
    --agent.run-name history10-nse-train-ab 2>&1 | tee logs/train_history10.txt
  ```
- Resume (+4000), `tee logs/train_history10_resume.txt`: same command with `--agent.max-iterations 4000 --agent.run-name history10-nse-train-ab-resume --agent.resume True --wandb-run-path $E/mjlab/goldj8jt --wandb-checkpoint-name model_5999.pt`

### Runs
| Run | Iterations | Time | Note |
|---|---|---|---|
| **`goldj8jt`** | 0 → 5999 | 1 h 18 min (0.77–0.87 s/it, ~12 GB VRAM, 43–45 °C) | Input 1220 didn't slow it vs 122 |
| **`1wejgf1h`** | 5999 → 9998 | ~1 h | Resumed correctly: reward 62.9 by it 6100 (first iteration 4.6 while episodes reset). Checkpoints to `model_9998.pt` + `policy.onnx` |

### Results
**Training curves vs `y1r48dhc`** (W&B; body error / quarantined clips):
| it | `y1r48dhc` | `goldj8jt` → `1wejgf1h` |
|---|---|---|
| 2000 | 1.83 cm / 32 | 2.12 cm / 79 |
| 4000 | 1.56 cm / 39 | 1.84 cm / 98 |
| 5999 | **1.49 cm** / 43 | 1.68 cm / 107 |
| 9998 | — | 1.57 cm / 67 (quarantine restarts at 0 on resume) |

**Evals** (club GPU, `tools/eval_summary.py`; files `logs/eval/{goldj8jt_model_5999,1wejgf1h_model_9998}_*.json` and `logs/eval_1wejgf1h.txt` on the club PC):
```
T=Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation-History10
for S in heldout-val:v0 val:v1; do uv run eval-tracking --task $T --wandb-run-path $E/mjlab/1wejgf1h \
  --checkpoint-name model_9998.pt --registry-name $E/motion_upload/beat2-full-torso-$S; done
```
| | `y1r48dhc` (no history, 6k) | `goldj8jt` (history, 6k) | `1wejgf1h` (history, 10k) |
|---|---|---|---|
| heldout-val:v0 clips all-pass | 193/194 | **194/194** | 193/194 |
| heldout-val:v0 hands | **3.82 cm** | 4.21 cm | 4.60 cm |
| heldout-val:v0 hands, Tier B | **4.55 cm** | 6.33 cm | 5.65 cm |
| val:v1 clips all-pass | **468/472** | 464/472 | 466/472 |
| val:v1 hands | **4.57 cm** | 5.75 cm | 5.36 cm |
| val:v1 hands, Tier B | **5.40 cm** | 7.08 cm | 6.40 cm |

- Rollouts that finished: 99.3% on val for all three. Speakers better than `y1r48dhc` on val: `goldj8jt` 2 of 17, `1wejgf1h` 1 of 17. On heldout-val `goldj8jt` won only Stewart (3.38 vs 4.51), `1wejgf1h` none
- The extra 4k iterations helped on val (5.75 → 5.36) and hurt on held-out speakers (4.21 → 4.60)
- W&B: both runs tagged `history10`, `superseded`, with a one-line result note

### Problems & fixes
- A watch loop using `pgrep -f "<train cmd>"` inside `ssh '...'` matched its own remote shell, so "is training alive?" never went false. Check for marker lines in the log (`echo TRAIN_EXIT >> log` after the command) or use `pgrep -f "[b]in/train ..."`

### Takeaways
- **History 10 is worse at 6k and still worse at 10k** (hands +20% on held-out speakers, +17% on val at 10k), even with 4k extra iterations, so no fair 10k no-history run is needed. It learns more slowly and the safety harness quarantined 2.5× more clips at 6k, so part of the gap may be clips it never practised
- **Experiment closed: keep `y1r48dhc`, no frame stacking in `deploy/` / `booster_deploy`.** Unlike the mjlab study (arXiv 2607.19903), history doesn't help here, maybe because our task observes the reference and joint state directly. If drift or pushes on the robot need it later, try a short history (2–3 frames) rather than 10

## 2026-12-08: barge-in B1–B3 (talk over the robot to stop it): built, tuned and live-tested on the laptop

Speech step 5, plan `notes/barge_in_plan.md` (details, numbers and design there). B1 and B2 were built on 2026-11-24,
B3 today. Laptop only. **No robot session has happened since 2026-11-12:** the one planned for 2026-11-19 never took
place, and there will be no robot access for a while; plans updated to "next robot time" (roadmap, `onboard_plan.md`,
`robot_session_plan.md`).

### Setup
- Commits: `6d300b1` (B1: cancel a reply, Enter key), `50e96e5` (B2: always-on mic, shadow detector, recordings),
  `5a4f328` (laptop-speaker analysis), `84fc4bf` (B3, pushed)
- Run: `uv run gesture live` (repo) + `cd speech && uv run python -m speech.loop --hands-free`; test script
  `notes/barge_in_test_script.md` (28 lines: A quiet, B talk over it, C backchannels, D pauses)
- Bench (`speech/`): `uv run python bench/bargein_bench.py runs/<session> --labels vad --words [--sim-echo-db 10]`,
  `uv run python bench/bargein_sweep.py runs/<session>`, `uv run python bench/echo_probe.py` (robot acoustics probe)

### Runs (sessions in `speech/runs/`)
| Session | What | Result |
|---|---|---|
| (2026-11-24, headset) | B1: Enter interrupts | passed: voice stops at once, history right, sim arms to idle |
| `2026-11-24_01-40-07` | B2, laptop speakers, shadow, 11 turns | your voice only ~5 dB over the robot's echo; 2/4 caught, 0 false stops |
| `_echo_probe/2026-12-08_12-30-35_sounddevice` | probe rehearsal, laptop | speaker → mic 47.6 ms (B2: 32–71); room noisy (−20 dBFS) |
| `2026-12-08_12-52-42` | B3 tuning: headset, script, shadow, 30 turns | tuning data (below) |
| `2026-12-08_17-08-19` | switched on, script, 39 turns | A, B, D good; C rough (LLM, below); volume dip disliked |
| `2026-12-08_17-29-58` | switched on, free-form, 25 turns | barge-in fine; "[unclear]" spoken as a reply |

### Results
- **Echo:** PipeWire's echo canceller did ~nothing on this laptop (3–5 dB over a control; config removed again).
  **WebRTC AEC3 in-process** (`livekit`, fed the exact Player output): 17–27 dB of the robot's voice removed on the B2
  turns; a voice ~5 dB over the echo ends ~21–28 dB over it, losing ~1 dB. 1.2% of one laptop core; aarch64 wheel.
- **Echo limit** (headset session + simulated echo): the canceller erases a voice quieter than the echo. Long
  interruptions caught: you 11.5 dB over the echo 7/7, 6.5 dB 6/7, 1.5 dB 5/7, 3.5 dB *under* 1/7 → **on the K1 a
  person at 1 m must be ≥ ~5 dB over the robot's voice at the mic**
- **Settings** (sweep, 24 × 5 echo levels): `threshold` 0.5, duck 200 ms, stop 500 ms, gap 100 ms + **word check**
  for short bursts. Headset session: **9/9 interruptions** (incl. "Stop.", quiet "Wait…"), 0 false stops on quiet
  replies, 1/5 backchannels ("Oh, nice"); stop ~0.5 s after you start
- **Live (switched on):** Parts A, B, D went well (all 11 cuts real; both pauses merged). Part C's "stops for no
  reason" were the **LLM copying the history**: interrupted replies were stored as heard words + "...", and after 7 of
  them it wrote stories ending "One night, she..." Replayed on that history with the real model: old format 4/4 end in
  "...", heard words alone 4/4 end mid-sentence, **whole sentences + the cut noted on your next message 0/4** (42–56
  words, with endings)
- **Free-form:** long cut-in answered cleanly, "Wait, hold up" + follow-up merged; the model replied the bare marker
  `[unclear]` once (spoken as "unclear")

### Problems & fixes
- History format → `llm.whole_sentences` + `[interrupted: they heard only up to "..."]` on the next message; prompt line
- Volume dip (quieter, then louder on a backchannel) felt unnatural → `duck_gain = 1.0` (full volume until it stops)
- `[unclear]` / `[interrupted]` spoken → stripped before the voice like `{tags}` (`context.MARKER`; other brackets kept for
  Orpheus), chunker never cuts inside `[...]`, a marker-only reply says "Sorry, what was that?"
- "Listen." over the robot didn't stop it → added to `STOP_WORDS`
- Bench: re-aligns each turn's speaker channel before cancelling (per-turn timing error caused false stops at turn starts)

### Takeaways
- **The laptop's built-in mic is a poor stand-in for the robot** (voice ~5 dB over echo, fan noise close behind); a
  headset + the echo simulator tests everything except the K1's real acoustics, which B4's probe measures
- **The LLM copies patterns from its own history**: never store a broken or marked-up reply as its message
- Robot reactions should feel like a person's: no mechanical aids like volume dips by default
- B4 (on the K1) is a settings-only recipe: probe each mic option (sound card, Booster `naec`, `raw` channels), pick,
  shadow, switch on. The robot stays half-duplex until then (`config.robot.toml`)

## 2026-12-08: next big goal: vision, walking, personality → presenter first, companion long-term (research + plan)

End of semester, planning only; no code, runs or robot time. The first big goal (a spoken, gesturing conversation) runs
end to end in sim; no robot access until spring 2027.

### Setup
- Ideas laid out first (what each needs, how hard, what works without the robot): sight (where the person is → body cues
  → look on request → depth → who it is → mapping), walking (turn in place → short walks → gesture while walking →
  navigate a room), commands (tool calls, a motion sequencer, more motions, a broader tracker), personality (character,
  body persona, memory, mood), and four uses compared (presenter, tutor, teaching a class, companion)
- Chosen: **vision, walking, personality**; uses: tutor first, companion long-term → corrected the same day to
  **presenter first** (the first talk: how Talos was made, from a PowerPoint deck), companion long-term; no study for now
- Research: five web researchers (K1 platform, perception on the Orin NX, vision-language models + speech-to-speech,
  walking while gesturing, personality / tutors / companion robots) + one report:
  `notes/research/vision_walking_personality_2026-12.md` (raw notes `notes/research/raw_2026-12/`), plus a lookup of
  SAI Lab's ∇Mimic (addendum in the same report)

### Results
- **The K1's head camera is not a RealSense**: our 11-12 probe says `Camera: BoosterMipi`, matching the D-Robotics
  passive stereo module on 2026 units (544×488, 105°×94°, ~5 px/degree; RoboCup team spec sheets). Fine for faces at
  1–3 m, can't read print. The `head_realsense_rgb_link` in the MuJoCo model is a stale name. ROS 2 topic names unknown
- **Orin NX 8 or 16 GB**: sources conflict (`free -h` at the next session). At 8 GB no on-robot VLM; YOLO-pose with
  TensorRT is fine (RoboCup teams run YOLO on the K1's GPU)
- **Booster's K1 walk policy drives 20 joints incl. both arms** (`booster_deploy` `tasks/locomotion/robots/k1`), so
  gesturing on top of it means sharing joints. Unconfirmed shortcuts: SDK per-joint `weight` blending (the manual
  contradicts itself) and an undocumented `UpperBodyCustomControl` (seen only in a third-party Rust port). Documented:
  Walking mode + `Move(vx, vy, vyaw)` + `RotateHead` (yaw ±0.785 rad)
- No public walk-while-gesturing policy for the K1 or in mjlab; recipes to borrow: HugWBC (random arm targets, eased in),
  ULC (center-of-mass reward), Mobile-TeleVision (legs see upcoming arm motion), AMP on legs only. The K1 has no waist,
  so the legs absorb all arm motion. **∇Mimic** (SAI Lab, UC Davis, Apache-2.0): differentiable-sim tracking in minutes
  (authors' claim), G1 only; ∇PO has a joystick + tracking task
- Vision: gaze = deadband + quick head moves + smooth following, stamped with the head angles at capture; glance away at
  turn start. Who's talking = DOA matched to a face (Light-ASD for groups later). Skip emotion classifiers (confusion
  AUC 0.65 in classrooms). Keep the cascaded speech loop: speech-to-speech models give no word timing for gesture tags
- Personality: personas drift in emotional chat, hold in task-like talk (a talk is task-like); memory as plain per-person
  files via Claude's memory tool beats frameworks at this size; bigger, faster gestures read extraverted (and jerky reads
  nervous). Companion robots died from cloud dependence + novelty fading without memory or follow-ups; ElliQ lasted by
  starting conversations. **Illinois BIPA**: no face or voice ID without a signed release first → key memory on a spoken name

### Takeaways
- **Plan: `notes/presenter_plan.md`**, tracks P (presentation mode: `.pptx` → text / notes / slide PNGs, a slide viewer
  the robot drives, a talk controller with slide tools, Q&A, a self-knowledge file), C (character card incl. body persona
  + voice, presenter preset, probe suite, memory v1), V (webcam now: people, gaze in audience mode, screen position,
  hand raise → Q&A), W (Walking-mode handover for the showcase; ∇Mimic spike, then a walk + gesture policy on the club
  PC). Roadmap steps 9–12
- The robot debt comes first in spring: the whole conversation has never run on the K1 (`robot_session_plan.md`), then
  the probe list in the report (camera topics, RAM, SDK shortcuts, DOA, head limits)

## Next
Current step: **next big goal = the presenter** (`notes/presenter_plan.md`; chosen 2026-12-08), laptop + club PC over winter break. Suggested order: track C1–C3 (character, quick) → P1–P5 (presentation mode) → V1–V6 (vision on the webcam), with W2 → W3 (∇Mimic spike, walk + gesture policy) running on the club PC from the start; [you] the "How I was made" deck whenever it suits. Smaller open items: E2 round 2 analysis once rated, the listening plan (L4 merges with gaze), the motion-vocabulary items below. At the next robot time: `notes/robot_session_plan.md`, barge-in B4, then the probe list in `notes/research/vision_walking_personality_2026-12.md` ("Check on the robot").

**0. Presenter (`presenter_plan.md`)**
- [me] C1 character card (incl. body persona + Cartesia voice / speed; start from `system_prompt` in `speech/config.toml`), C2 presenter style preset over `[context]`, C3 persona probe suite in `speech/bench/`, C4 memory v1 (per-person files via Claude's memory tool, spoken name)
- [me] P1 deck pipeline (`python-pptx` + LibreOffice headless → `deck.json` + PNGs), P2 slide viewer (browser + HTTP / WebSocket), P3 talk controller (notes as outline, slide tools, time budget), P4 Q&A mode, P5 self-knowledge file from `CLAUDE.md` / log / roadmap; [you] P6 the deck (I draft an outline + notes from the log)
- [me] V1 frame source (webcam, 544×488 test frames), V2 YOLO-pose + ByteTrack, V3 gaze controller → head offsets (audience mode), V4 screen position, V5 hand raise + questioner, V6 `sim2sim` with held gaze offsets
- [me] W2 ∇Mimic spike on the club PC (reproduce G1 LAFAN1 → K1 model in NablaEngine → BEAT2 tracking vs `y1r48dhc` through our `eval-tracking` / `sim2sim` → joystick + upper-body tracking); gate: matches `y1r48dhc` → training engine for W3, else mjlab PPO from `2wagxxko`. W1 Walking-mode handover rehearsed on `scripts/fake_robot.py`

**1. Robot**
- **Next robot access = the session plan** (`robot_session_plan.md`), stages 1-8: probe, install (re-run `tools/robot_install.sh`: the speech loop changed since 11-17), speech only, canned clip, dry run, gantry replay, gantry conversation, floor 5 + 10 min. Before leaving: Cartesia credit
- Then **barge-in B4** (`barge_in_plan.md`): `bench/echo_probe.py` for each mic option (sound card, Booster `naec`, `naec` + Booster speaker, `raw` channels; PASS = you ≥ +5 dB over the robot's voice at 1 m), pick by settings in `config.robot.toml`, shadow conversation with the motors on, then switch on. Copy `runs/_echo_probe/` back and rehearse its `ir.wav` / `noise.wav` on the laptop
- Follow-ups from 2026-11-12: Step 6 arm sign check (gantry, `--dry-run`); film `ayana_0_9_9_t52-69` (the energetic clip) with a run log → `scripts/check_run.py` (ankle chatter, tracking, real vs reference size); mic at 1 m, motors on, own-speaker echo; `--audio` → card 0 by name (`plughw:CARD=Device,DEV=0`); SDK arms + head while Booster holds the legs; compute module (`free -h`)
- Ask the lead (details in `deploy_audit.md`): mic cable (dropped out under motion); how the firmware applies ankle `kp`/`kd`, firmware version, real joint limits, Ctrl-C exit mode; milestone 1 change + the speech/LLM extension (then update `proposal.md`); battery, Booster's Doubao assistant
- **IllinoisNet certificate renewal (JoinNow) before 2026-12-18** for the robot (`~/SecureW2_JoinNow.run`, run over `ssh -X` as `booster`, not root); credentials in `secrets/k1_access.md`

**2. Laptop + sim (now)**
- **Motion vocabulary: `motion_tokens_plan.md`**. Done 2026-11-14: V1, V2 (library v1 + labels), V3, V4 (gate, 92%), V5 (K=512 candidate), V6, V7 (laptop), E1 through `MotionStream`, words probe; **stage 2 closed 2026-11-15** (no rhythm beyond pose, words small). Next:
  - [you] Watch `logs/gesture/vocab/k512/grid_{0..4}.mp4` (each row one motion word: same kind of motion? count yes / no over the 30 rows) and `logs/gesture/vocab/neighbours/library_v0_seed0.mp4`
  - V8: presets rated worse than v0 on fit (E2); `activity_bias` dropped. Left: persona lists (now the main v1 test), foot-lock guard for slow stances (V4 second pass), reuse (38% over 39 min) only if ratings flag repeats
  - V4 check: 10-minute mixed-speaker replay in sim with pushes + 40 ms delay on v1 + gate (needs `live` to take the units file / gate)
  - **E2 round 1 done 2026-11-16: gate 1 not passed, v0 stays; plan revised** (`motion_tokens_plan.md` top). Pre-round-2 measurements done 2026-11-17 (log that day, later): trunk-jump gate rule, persona Solomon + Miranda + Hailing, jitter is in the recordings, low-pass test version
  - [you] **E2 round 2: rate over Thanksgiving** https://claude.ai/artifact/B5qhZUheSjttyP25XRgYxi. Cut 2026-11-24 to **6 clips, one per speaker (c01, c03, c05, c07, c09, c11)** × real · v0 · v0 + smoother joins · the same + 6 Hz low-pass · v1 persona, about 20 min (the 12-clip page is kept as `logs/gesture/rating/e2r2/index_12clips.html`; all 60 videos stay published). Relatives rate one after another on the laptop, signed in as you, with "Next person" between them (each person = one named set in your ratings doc)
  - [me] **Analyze round 2** when you say so: (1) `ArtifactData` list collection `ratings` on that URL with `out_dir` → one doc per account, copy it to `logs/gesture/rating/e2r2/ratings_<date>.json`; (2) `uv run python tools/rating_summary.py logs/gesture/rating/e2r2/ratings_<date>.json logs/gesture/rating/e2r2/key.json`; (3) `uv run vocab rating-metrics --round logs/gesture/rating/e2r2 --ratings logs/gesture/rating/e2r2/ratings_<date>.json` (overwrites `metrics.json` there, adding the ratings). Both tools handle empty / half-done sets and 5 versions (tested 2026-11-24 on a synthetic file); only rated clips count. If another account also rated, run each doc separately or merge their `sessions`
  - [you] V9 veto pass: watch `logs/gesture/named/v1/{point_me,point_you,big,arms_up}.mp4` (numbered as `candidates.json`) and list the numbers to drop. Then [me]: variants into `named_gestures.json` for **v0** (their source clips must go into the robot's clip pack), styles by cluster
  - If round 2 prefers `v0_lp`: low-pass the robot's clip pack (`tools/clip_pack_lowpass.py`) and set `w_transition=2` + continuations in the live `GenCfg`; rebuild `_clusters_k512` with the new gate after the grid review
  - V7: foot-lock models without meshes (~20 MB instead of ~400) after checking grounding needs no mesh; the bench on the K1
  - Fold `uv run vocab` into `uv run gesture`; `live` loads the units file + mmap clip pack
- **Listening (`listening_plan.md`), can start now (barge-in B3 done):** [me] L0 on the BEAT2 conversation takes (listening vs talking stats, onset window, 20 onset videos for you) → L1 → L2. [robot] L4 probe at the next session: DOA vs where you stand at 5 positions, motors on. [me] check Seamless Interaction's body format + license before L5
- From `industry.md`: log K1 motor temperatures in the 10-minute runs (Disney's Olaf overheated); ask the lead whether head pitch / yaw could bypass the tracker; look for B-Human's RoboCup 2026 K1 code / team report; later: Gemini Robotics-ER for grounded `point_at` (step 7), SONIC's planner-over-tracker for mobility
- Barge-in: [you] watch the **body duck** in the MuJoCo window at the next test (arms go still while it might be interrupted): keep it, or off like the volume dip (`body_duck_gain = 1.0`). Optional: calm the model's "call 911" repeats when told something is "life or death" (prompt)
- Gesture: `gesture_plan.md` step 5 (blind viewer test vs random + real mocap); EMAGE comparison optional (step 0, deferred)

**3. Tracker (criteria 1–7)**
- Data: watch the 3 Solomon val clips that fail in every run (`solomon_0_13_13_t29-40_shift` 10.2 s, `solomon_0_16_16_t19-23_shift` 3.1 s, `solomon_0_12_12_t58-77_shift` ~13.5 s) and `lawrence_0_12_12_t26-38` in `visualize-motions`; drop or fix them in val. Bad clips found later go into `[qc] exclude_clips` in `tools/datasets/beat2_full.toml`, then rerun `beat2_batch.py` (cached up to QC, ~50 min with uploads)
- Arm-joint speed: confirm the shoulder-singularity guess (angle between upper arm and shoulder-pitch axis vs arm-joint speed, failing windows vs controls). If confirmed: a QC flag on arm-joint speed > ~10 rad/s, and a fix in the GMR IK config (penalize shoulder-pitch / elbow-yaw velocity)
- Optional: trim ~0.5 s off Tier A clip ends that stop at a step onset (`beat2_segments.py`)
- After each run: eval the flagged clips (`eval-tracking --clips ...`, 20 rollouts) and review only the ones still failing (harness calibration done 2026-10-21)
- Criterion 2: `eval-tracking --push` on heldout-val; ranges beyond training; observation latency/noise if missing
- Criterion 6: action-rate / jerk metric in `eval-tracking`
- Criterion 5: design transitions (idle hold, clip-to-clip, return to idle); likely stitched training clips with idle stretches
- Milestone checks with `1de2pner`: no regression on the 3 waves + Scott 34–44 s (within 20% of each specialist, 50/50); 5 held-out clips in `play` dubbed with audio
- Final run (after hands-on K1 + ankle model): A+B data **`beat2-full-torso-train-ab:v0`** (`--registry-name`; replaces the hand-combined `logs/motions/beat2-full-torso-train-ab.npz` on the club PC), longer, pick the checkpoint by heldout-val, score `test` / `heldout-test` / `heldout-conv` once

**4. Speech loop on the laptop** (no robot; `speech_plan.md`, numbers in `speech_bench.md`). Steps 1–4 done (2026-11-08 → 2026-11-11): hands-free, streaming, response 1.8 s median. Step 5 (barge-in) done through B3 on the laptop (2026-12-08; B4 is on the robot). Left:
- Voice: less robotic (Groq Orpheus is fast but 100 req/day free; ElevenLabs / Cartesia free tiers; GPU Kokoro when the dGPU is back). < 1 s needs first audio ≤ ~0.15 s
- Watch: empty replies (retry logs `retried_empty` in reply.json; seen with qwen; the LLM is Claude Haiku 5.5 since 2026-11-13), short replies waiting 0.8 s under the strict end-of-turn rule
- Orpheus free tier (10/min, 100/day) runs out in fast chats; when it matters: Groq Dev tier or Cartesia, and keep one voice per reply (no mid-reply switch to Kokoro)
- Personality / system prompt; step 6 tool calls; Pipecat spike (optional)

**5. Cleanup**
- Club PC: **cleaned 2026-12-08** (disk 192 → 266 GB free; project 39 → 15 GB). Kept: code + `.venv`, artifacts `train-ab:v0`, `heldout-val:v0`, `val:v1` and the wave / Scott clips, run folders + `wandb/` dirs of `y1r48dhc` and `1de2pner` only, `logs/eval/`, `logs/*.txt`. Deleted (all on W&B): every other `logs/rsl_rl` run and cached checkpoint, `wandb/run-*`, artifacts `train-a:v1`, `val:v0`, `beat2-10s-*`; `~/.cache/wandb` cut to 325 MB (`wandb artifact cache cleanup 1GB`). Old runs come back with `--wandb-run-path`, datasets with `--registry-name`
- Laptop: `wandb artifact cache cleanup 1GB` (`~/.cache/wandb` ~21 GB). Keep `~/robotics/data/beat2_full_torso` (per-clip cache) until the next rebuild; `~/robotics/data/beat2_full/` can go
- W&B: tag `1de2pner` `keep`, `wbitlbqw` `superseded`; tag the dead runs (`2h7ih3ij`, `kxzph3yx`, `vbsmv80n`, `rm0fhes8`, `jf0opr8t`, `aorrbkep`, `y3k07rwu`, `4vldt40m`) `superseded`; move dataset `current` aliases to the versions in use
- Unexplained: run `y3k07rwu` died at it 244 (log cut at `Exception in thread Thread-1`). Train output is `tee`d to `logs/train_*.txt` now

**6. Data follow-ups (before the v3 rebuild)**
- **Sophie's `_1_` takes have one-frame trunk jumps** (62% of their gesture units above 4 m/s², 0.5–1 cm kinks; found 2026-11-17). They are in `train-ab:v0`. Find where it enters (BEAT2 `trans`, `beat2_to_gmr.py`'s up-axis fix, or `ground_clip`), then fix or exclude; a Gate 1 flag on root acceleration would catch other takes
- Gate 2 (not done): histograms per split + watch 20 random + worst clips in `visualize-motions` (step-lift arcs, conversation takes, Tier B). Gate 1 missed the trunk lean; it can miss other things
- ground_clip IK failures: 672 clips (mostly Tier B / conversations) excluded; find why leg IK fails there
- 84 clips with the left arm > 10 cm behind the trunk (GMR IK-start bug signature) despite the HOME-arms seed
- 5–10 cm "arm behind" clips (mostly Sophie's low clasped hands) are now in training as info only: the K1 loses that pose
- v3 GMR config → new `out_dir` + `name` in the spec, rerun. Prefer the club PC (needs GMR + its venv at `~/projects/GMR`); on the laptop use `OMP_NUM_THREADS=1` workers and `tools/laptop_build_governor.sh`
- Build order: training sets first (`--sets train-a train-b`) so runs can start while eval sets build

**7. Older items**
- QC "arms K1" column measures the elbow: switch it to the forearm tip (`*_hand_end_ball`)
- Foot tilt (> 10° on many Lawrence / Solomon clips): check references' foot orientation vs robot; consider a foot-flatness reward
- Clips that fail at t = 0.1–0.2 s in eval (old: `lawrence_0_12_12_t26-36`, `lawrence_0_13_13_t21-31`, `solomon_0_15_15_t43-53`; full BEAT2: `lawrence_0_12_12_t26-38`, `ayana_0_13_13_*`): look at their first frames vs the ±0.1 rad start jitter
- If hands stay well above single-clip: future reference frames in the obs (GMT uses ~2 s) and/or a bigger network
- Why GMR's IK flips the upper-arm twist (`*_Elbow_Pitch`); fixing it would recover the joint-jump clips
- `play` + record videos of me9exatd and pqh0whw0 for the lead
