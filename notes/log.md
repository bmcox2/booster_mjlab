# K1 Co-Speech Gesture Project: Run Log

Older months: `notes/archive/log_2026-10.md` (setup → BEAT2 tracker → deploy prep), `notes/archive/log_2026-11.md` (deploy audit, speech loop, gesture generator, first robot session, onboard build, motion vocabulary, industry scan). Newest entry last; open work in "Next" at the bottom.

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

Speech step 5, plan `notes/plans/barge_in_plan.md` (details, numbers and design there). B1 and B2 were built on 2026-11-24,
B3 today. Laptop only. **No robot session has happened since 2026-11-12:** the one planned for 2026-11-19 never took
place, and there will be no robot access for a while; plans updated to "next robot time" (roadmap, `archive/onboard_plan.md`,
`plans/robot_session_plan.md`).

### Setup
- Commits: `6d300b1` (B1: cancel a reply, Enter key), `50e96e5` (B2: always-on mic, shadow detector, recordings),
  `5a4f328` (laptop-speaker analysis), `84fc4bf` (B3, pushed)
- Run: `uv run gesture live` (repo) + `cd speech && uv run python -m speech.loop --hands-free`; test script
  `notes/guides/barge_in_test_script.md` (28 lines: A quiet, B talk over it, C backchannels, D pauses)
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
- **Plan: `notes/plans/presenter_plan.md`**, tracks P (presentation mode: `.pptx` → text / notes / slide PNGs, a slide viewer
  the robot drives, a talk controller with slide tools, Q&A, a self-knowledge file), C (character card incl. body persona
  + voice, presenter preset, probe suite, memory v1), V (webcam now: people, gaze in audience mode, screen position,
  hand raise → Q&A), W (Walking-mode handover for the showcase; ∇Mimic spike, then a walk + gesture policy on the club
  PC). Roadmap steps 9–12
- The robot debt comes first in spring: the whole conversation has never run on the K1 (`plans/robot_session_plan.md`), then
  the probe list in the report (camera topics, RAM, SDK shortcuts, DOA, head limits)

## 2026-12-08: bookkeeping: notes reorganized; GitHub repo standalone with a showcase README

No code, runs or robot time.

### Setup
- **Notes:** 26 loose files → `notes/` top level = `README.md` (new index: every folder and file, plan statuses,
  housekeeping rules), `log.md`, `roadmap.md`; folders `plans/` (8 plans with open work), `guides/` (how-tos + test
  scripts), `reference/` (proposal, papers, industry, deploy audit, speech bench), `research/`, `reports/`, `archive/`.
  November entries → `archive/log_2026-11.md` (`log.md` 1,455 → 240 lines); `onboard_plan.md` → `archive/` (its robot
  steps live on in `plans/robot_session_plan.md`). `git mv` keeps history; a script rewrote ~75 files of references
  (code docstrings, tools, speech, tests, CLAUDE.md, `.claude/commands/`); a link check found no broken note paths.
  `speech_plan.md` / `gesture_plan.md` got a 2026-12-08 status line at the top. `/log-session` now archives the previous
  month at a month change
- **GitHub:** commits weren't counted on the profile because the repo was a **fork** and all work was on
  `gesture-tracking`, not the default branch (GitHub counts neither). Boston left the fork network (Settings → Danger
  Zone, permanent); then `gh repo edit --default-branch gesture-tracking`, own description, homepage cleared (was
  upstream's project page), topics (humanoid-robot, reinforcement-learning, motion-tracking, co-speech-gesture, mujoco,
  robotics, booster-k1, sim2real, speech, llm)
- **README:** new showcase page for visitors: real-K1 intro clip (11-12 session, cropped to the robot) next to a live
  sim conversation clip (animated WebP in `docs/media/`, 2.5 + 1.3 MB; a GIF was 16 MB), highlights with numbers,
  pipeline diagram (mermaid), how each part works, honest status table, quick start, repo map. Upstream's README kept
  as `docs/booster_mjlab.md`. Credits list the code / data used and every paper whose ideas went in, grouped by part
  (tracking, data, generation, context gestures, conversation), arXiv IDs checked against arxiv.org. The video with
  sound was dropped (Boston)

### Problems & fixes
- `context_gesture_plan.md` had Semantic Gesticulator's first author as "Zhang, Ao": it's Zeyi Zhang (fixed)
- `archive/onboard_plan.md` pointed at a session card that was never written: now points at `plans/robot_session_plan.md`

## 2026-12-11: ∇Mimic spike started: plan, club PC install, K1 port built and tested on CPU (no training yet)
Plan W2 of the presenter track in detail: `notes/plans/nablamimic_plan.md` (phases 0–6, decision gate). Laptop + club
PC; no training run, no robot time.

### Setup
- **Plan** (choices by Boston): runs on the club PC with ∇Mimic shrunk to 16 GB (their recipe used ~40 GB); two input
  variants: **A** ∇Mimic's own (10-frame history + 10 future reference frames), **B** our 122 inputs (drop-in for
  `booster_deploy`). Same data (`train-ab:v0`), same referee (`eval-tracking` / `sim2sim`), the K1's real gains, our DR.
  PPO's curve from `y1r48dhc`'s saved checkpoints (no PPO rerun). Gate: "better" = ≥ 193/194 heldout-val, hands
  ≤ 3.82 cm, val:v1 ≥ 468/472, pushes / delay no worse; "efficient" = that level in ≤ half the wall time
- **Club PC (Phase 0, half):** `~/bmcox2/nabla/{NablaMimic,NablaPO,NablaEngine}` cloned; `bash scripts/setup_env.sh`
  → `NablaMimic/.venv` (6.1 GB, nablapo 0.1.0, NablaEngine 1.0.5, JAX 0.12); `pip install huggingface_hub` (the
  LAFAN1 script needs `hf`); LAFAN1 G1 40 CSVs downloaded, checksums pass. CUDA 12.8 `nvcc` exists at
  `/usr/local/cuda-12.8/bin` (not on PATH). Run script `~/bmcox2/nabla/run_g1_lafan1.sh [ENVS=512] [UPDATES] [REMAT]`
  (puts nvcc on PATH, `XLA_PYTHON_CLIENT_PREALLOCATE=false`, `run.mem_log`; refuses to start while another job holds
  the GPU, `FORCE=1` overrides). ∇PO's training knobs: `learner.num_envs`, `learner.window.remat` (bf16 is already on)
- **Laptop:** ∇PO / NablaEngine source at `~/projects/nabla/` (fork point `v0.1.0` / `v1.0.5`; GitHub head is 0.1.1),
  CPU venv `~/projects/nabla/.venv-cpu` (`nablapo[jax]==0.1.0`, `nablaengine==1.0.5`). The laptop dGPU is down again
  (`nvidia-smi` fails), so laptop checks run JAX on CPU

### Built (Phases 1–2)
- `tools/nabla/export_k1.py --out ~/robotics/data/nabla/k1 --check`: the K1 of `...-No-State-Estimation` from mjlab's
  config + sim2sim's floor / solver → `k1_nabla.xml` + `meshes/` + `k1_nabla.json` (joint order, kp / kd / effort /
  armature, home pose, action scale, torque-speed curves, motion-file body order, foot pairs). 23 bodies, 22
  actuators, **235 explicit contact pairs** with MuJoCo's mixed parameters. `--check`: mass matrix / bias forces /
  hand-end positions at random states agree to 1.2e-6 (the file's 6 digits), first 0.5 s of a PD hold to 3e-9.
  NablaEngine's `capability.check_forest`: 0 errors, 0 warnings
- `tools/nabla/export_motions.py <combined.npz> --model ~/robotics/data/nabla/k1 --out ~/robotics/data/nabla/motions/<set>.npz`:
  qpos / qvel per frame (Trunk pose, central-difference root velocities, stored joint velocities). Done for train-ab
  (10,776 clips, 28.81 h, 1.2 GB), val (472), heldout-val (194, 32 MB); forward kinematics reproduces all 25 bodies
  of the source files to rounding
- `nabla/` (own project, like `speech/`; `nabla/README.md`): ∇PO task family **`k1track`** through ∇PO's entry point
  (no fork of ∇PO): `model.py` (the export's gains / scales / pose; ∇PO's armature formula would give the arms kp ~4
  instead of 20), `motion.py` (body tables by MJX), `env.py` (∇PO's tracking env: 14 K1 bodies incl. Head_2, anchor
  Trunk, sizes from 22 joints, `obs = native | obs122`), `task.py` (evaluates on heldout-val), configs
  `k1_native.toml` / `k1_obs122.toml` (inherit `nablapo:lafan1_tracking.toml`; residual actions off, forest engine) +
  `configs/eval/k1_heldout_val.toml`. Tests: `cd nabla && ~/projects/nabla/.venv-cpu/bin/python -m pytest tests -q -p no:warnings`
  → **5 passed** (robot on the reference = zero error + max reward; obs122 = exactly 122 inputs; native 720 + 546;
  0.5 s MJX hold of the reference: trunk height off 0.6 cm; mirror map)

### Problems & fixes
- mjlab adds actuators grouped by config (knees first); ∇PO takes actuator i = `qpos[7 + i]` → the export re-adds them in joint order (Head_Yaw first, = our policy's action order)
- Both NablaEngine engines refuse jointless bodies (`left/right_hand_end_ball`) → fused into the hands, a site `<body>_site` left at each. First try lost 65 g per hand (their mass came from the sphere geom, ignored on a body with an explicit inertial) and MuJoCo 3.11's `to_xml` of a fused spec misplaced the moved geom / site → the inertial is made explicit and the file stays unfused with `fusestatic="true"` in its `<compiler>`, so MuJoCo fuses at load
- The tree (G1) engine needs a body named `torso_link`, unlimited servos and G1 ordering → **forest engine** for the K1 (∇PO's default; loses the tree engine's speed edge)
- MJX refuses pairs it can't collide (cylinder-mesh, cylinder-cylinder, box-cylinder: 85 of 235); ∇PO uses MJX only for kinematics → MJX gets a copy with those pairs pointed at existing geom-floor pairs (same pair order); NablaEngine keeps all 235
- Inherited ∇Mimic configs set `family = "tracking"` / `engine = "tree"`, checked against the K1 schema before our keys override them → the K1 config accepts them; the task refuses `tree`
- Native goal frame is 2 nu + 10 = 54 (G1: 68 = 2·29 + 10), not 2 nu + 6: the test against the network layout caught it
- Club PC GPU was busy (another member's `policy_dp.py` evals, 9.2 GB, 87%), so the G1 check didn't run; later SSH timed out during the banner exchange (PC hung or overloaded)

### Takeaways
- The port needs no ∇PO fork and keeps the K1 identical to mjlab's: drop-in comparisons stay fair
- Before the comparison is fair (not before the pilot): torque-speed limits through NablaEngine's `actuators.TorqueSpeed`, the DR ∇PO's tracking env lacks (pushes, gain scale, delay)
- Memory risk: train-ab's reference tables are ~6 GB on the GPU; the pilot's `run.mem_log` decides whether the full set fits in 16 GB

## 2026-12-11: presenter video (track G): course shortlist, Gemini review, video → K1 pipeline plan; GVHMR install hung the club PC
Step 9 plan (`notes/plans/presentation_plan.md`) → track G started: openly licensed lecture video as presenter motion
data. Laptop + club PC; no training, no robot.

### Done
- **Plan:** step 9 plan written (`7b99c22`), then G1 shortlist + **G2b labels and modes** (`7f0419c`: nothing is
  dropped for being off-default; each stretch gets posture / hands busy + with what / support / activity / framing
  labels; modes `free` (default) and `clicker` work on the K1 now; `desk` (needs a ~40 cm K1-scale table + a tracker
  trained with it) and `seated` (sit / stand skill) are later) and the **G2 pipeline** (`81143ea`: one
  `tools/presenter_batch.py`, stages fetch → shots → GVHMR → convert → segment (new tier W = walks / turns) →
  retarget → clean (6 Hz low-pass, `foot_lock` legs) → qc → Whisper words → labels → combine; naming
  `101_zelenski_L07_s012`; pilot = 2 lectures of one course chosen after the Gemini ranking)
- **Shortlist** (`tools/presenter_sources.toml`, `3b2f253`): 66 courses checked by 12 sampled frames each (MIT OCW,
  Yale OYC mirrors, Stanford SEE; all CC BY-NC-SA; TED excluded by its terms) → 12 strong, 19 maybe, 35 rejected
  with reasons. Internet Archive copies are 360p only (Stanford 480p). Picking page with 12-frame grids, Yes / Maybe /
  No, copyable summary: `logs/gesture/presenter/shortlist/index.html` (open from Files; its builder was a scratchpad
  script, the page itself is kept)
- **Gemini review** (`tools/presenter_gemini_review.py`, prompt `tools/prompts/presenter_review.md`): `clips` cuts
  3 lectures × 2 × 3-min clips per course (ffmpeg from the URLs, ~1.5 GB for 31 courses in
  `logs/gesture/presenter/gemini/clips/`), `review` sends a course's 6 clips + prompt (Talos's body, what makes a clip
  usable) with a JSON schema (per-clip framing / visible % / standing % / hands-free % / board % / usable segments
  with timestamps, per-speaker ratings, ten 1–5 scores, verdict), `rank` → `ranking.md` + `gemini_scores.js` (blue
  line on each shortlist card). Run as `uv run --with google-genai python tools/presenter_gemini_review.py <step>`;
  key in `secrets/gemini.env`
  - **Model:** `gemini-4-hydrogen`. The key is free tier (a Gemini Pro subscription doesn't cover the API): Carbon /
    Neon answer 429 without billing. Free tier = **20 requests per day per model**; ~115k input tokens per course
  - **12 of 31 reviewed** before the daily quota ran out. Top: CS106B 3.26 composite (6/10), MIT 3.091 3.26 (5),
    6.849 Demaine 3.16 (4), Gensler 3.14 (6), MAS.S62 3.14 (4); "no": ML for Healthcare, Kagan (sits cross-legged on
    the desk ~75%), 7.016. Gemini estimates ~70 usable hours over these 12 (goal 5 h)

### Problems & fixes
- Gemini's facts checked against one CS106B clip frame by frame: visible %, cuts and timestamps right; it called
  "shins visible, feet behind the desk" thighs-up → framing labels now defined in the prompt. High media resolution
  (3× tokens) changed nothing, so default resolution
- The first full review run burned 19 courses × 4 retries on the daily quota → the script now stops on a `PerDay` 429
  and says when it resets (tested)
- **GVHMR install (G2 step 1) hung the club PC.** Body models staged on the laptop
  (`~/robotics/data/body_models/{smpl,smplx}`: SMPL v1.1.0 from `~/Downloads/SMPL_python_v.1.1.0`, renamed
  `SMPL_{NEUTRAL,MALE,FEMALE}.pkl`; SMPL-X from GMR) and copied to `~/bmcox2/GVHMR/inputs/checkpoints/body_models/`;
  GVHMR cloned at `~/bmcox2/GVHMR` (`ee960bb`), uv venv with torch 2.7.1 + cu128 (the pinned 2.3 / cu121 can't run
  on the Blackwell RTX 5070 Ti), script `~/bmcox2/GVHMR/install_bmcox2.sh`, log `install.log` there. `chumpy` needs
  `pip` in the venv (added). Then the **pytorch3d source build with `MAX_JOBS=12`** ran with ~9 GB RAM free while
  another member's two Isaac runs (`.venv-isaac`, 9.2 GB GPU) were training → out of memory: since ~22:15 the PC
  answers ping but SSH times out in the banner exchange. A retry loop is trying to get in and kill only the build.
  Not my call to make on someone else's machine time: the other member should be told; a reboot from the keyboard
  is the fallback. GVHMR checkpoints (Google Drive folder in its `docs/INSTALL.md`) not downloaded yet
- GVHMR facts for later: default visual odometry is SimpleVO (no build), `-s` = static camera; pytorch3d used for
  rotation math, one KNN and the renderer; license = education / research / non-profit only

### Takeaways
- Gemini is stricter than frame sampling and catches what frames miss (a clicker in the hand all lecture, a hand on
  the desk, sitting on the desk, cuts to full-screen slides): those become labels and modes, not rejections
- **Club PC is shared:** check `free -g` and `nvidia-smi` before anything heavy; source builds with `MAX_JOBS=2`
  under `nice`; never assume the RAM is ours

## 2026-12-19: ∇Mimic pilot diverged → NablaEngine kinematics bug found and worked around; both K1 pilots pass heldout-val

### Done
- Club PC back. First K1 pilot (`k1_native`, 216 clips, 256 envs) **diverged**: reward 0.59 → −0.49 by update 240, actions thrashing, NaN; stopped.
- Diagnosis, one variable at a time: G1 at 256 envs learns (tree and forest engine) → not the batch or the engine; K1 with residual actions fails the same → not absolute actions; NablaEngine `robot_check.py grad64` on the K1: qpos / qvel gradients exact (median rel. error 1e-6) → not the model export.
- New `nabla/tools/grad_e2e.py`: gradient of the rewards w.r.t. the actions vs finite differences, per term, through the whole env. G1: every term exact. K1: joint / root terms exact, **body terms uncorrelated** (body_lin_vel corr ≈ 0), NaN in 19/64 worlds over 4 steps.
- Cause: NablaEngine 1.0.5's kinematics outputs (body poses ∇PO's tracking rewards use) read at most 3 children per body with a stride of 3; the forest engine lays the K1's child table out 5 wide (Trunk: head, arms, hips). The model check doesn't test it.
- Fix: `task.kinematics = "mjx"` (default): engine built without kinematics outputs, MJX computes the bodies from qpos / qvel; engine kinematics refused for > 3 children (test added). K1 gradients now match the G1's.
- Pilots after the fix (600 updates ≈ 5 min, 0.42 s/update, GPU shared): **Arm A 194/194 heldout-val, return 0.977; Arm B (122 inputs) 194/194, 0.977** in ∇PO's evaluator (no pushes / delay / DR, no hand cm: not the referee).

### Problems & fixes
- `run_g1_lafan1.sh` passed `run.mem_log` (no such key in 0.1.0) and wrote its log into a missing folder: fixed on the club PC.
- `pkill -f <pattern>` over ssh matched its own ssh command and killed the session: kill by PID instead.
- Club PC disk 99% full (other users): deleted my test checkpoints (full checkpoints 155 MB each); keep `ckpt_every` sparse.

### Takeaways
- On a new robot, check the gradient of the reward end to end (`grad_e2e.py`) before a pilot: per-step physics checks passed while the reward gradient was garbage.
- With correct gradients ∇Mimic tracks held-out BEAT2 clips after ~5 min on 216 clips; the real test is the full run plus our `eval-tracking`.

## 2026-12-19: presenter video pilot (track G): 2 CS106B lectures → 196 K1 clips, `y1r48dhc` follows 192/196; Boston's watch review

### Setup
- GVHMR finished on the club PC (`~/bmcox2/GVHMR`, torch 2.7.1 + cu128): pytorch3d 0.7.9 built (`MAX_JOBS=2`, done 12-12 02:33), `yacs` added, `gvhmr` installed editable (`--no-deps`). Checkpoints: Drive answered "Too many users" for hmr2 / vitpose → Hugging Face mirror `ryanrudes/gvhmr`; its gvhmr + yolo files match the official Drive copies by sha256, hmr2 / vitpose checked against the mirror's sha256 and loaded with `weights_only=True`. Run with `TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD=1` (ultralytics' `yolov8x.pt` fails torch ≥ 2.6's default). Test on a 58 s CS106B clip: 4m56s, ~7.5 GB GPU, overlay fits
- Club PC disk is 99% full (14–22 GB free); our folders: `booster_mjlab` 15 GB, `GVHMR` 8.3 + 5.3 GB checkpoints, `nabla` 6.4 GB
- Pilot course **CS106B (Zelenski), lectures 25 + 26** (`~/robotics/data/presenter/raw/CS106B/`, 640×480, 30 fps, ~50 min each, `SHA256SUMS`). Speaker id `101_zelenski`, takes `101_zelenski_L26_s004`, clips `zelenski_L26_s004_t5-15[_shift]`
- Gemini review: 503 "overloaded" retries used today's quota (still 12/31) → `--tries 2`, 3-min backoff on 503. A loop reruns `review` + `rank` every 6 h (log `logs/gesture/presenter/gemini/run_daily.log`)

### New tools (G2 pipeline)
- `tools/presenter_shots.py` (own CPU venv `~/robotics/envs/presenter-shots`: torch CPU, ultralytics, scenedetect): PySceneDetect cuts + YOLO11s-pose / ByteTrack at 4 fps + ORB camera motion (zoom / pan with people masked) → shots ≥ 5 s with one main person ≥ 35% of frame height and shoulders + hips visible, no zoom; framing full / knees / upper, static / pan; JSON + contact sheet in `~/robotics/data/presenter/shots/<course>/`
- `tools/presenter_batch.py` + spec `tools/datasets/presenter_v0.toml`: stages cut (ffmpeg per shot + 16 kHz wav) → hmr (club PC: checks free RAM / GPU and that no GVHMR run is going, rsync, `tools/gvhmr_run.py` under `nice`, results back, videos removed; skips shots that failed before unless `--force`) → takes (GVHMR → AMASS-style npz, 30 fps) → segment / convert / retarget / ground / qc (BEAT2's code) → combine (speaker leakage check). Output `~/robotics/data/presenter/build_v0/` (`report.md`, `qc.json`, `combined/presenter-v0-train.npz`)
- `tools/gvhmr_run.py` (runs on the club PC in GVHMR's venv): model loaded once, no rendering, intermediates deleted; patches SimpleVO so a frame pair without a camera pose counts as "camera still" (pycolmap returns none on plain walls / blackboards → `None.matrix()` crash on every panning shot) and records how often (`vo.json`)
- `tools/presenter_words.py` (speech venv: `HF_HUB_OFFLINE=1 speech/.venv/bin/python tools/presenter_words.py --spec ...`): faster-whisper `large-v3-turbo` int8 on CPU over whole lectures (~16 min per 50-min lecture) → BEAT2-style TextGrid per take (read by `gesture.textgrid.read_words`)
- `tools/presenter_sidebyside.py`: lecture shot | K1 reference played back exactly | tracker (`y1r48dhc` in sim2sim from the clip's first frame), with sound, the sim camera placed at the lecture camera's angle (GVHMR's in-camera pelvis facing). `sim2sim` gained `--video-azimuth` and `--kinematic` (no physics: placed on each reference frame)

### Results
| Stage | Result |
|---|---|
| Shot filter | 36.3 of 99.7 min kept (L25 24%, L26 49%), 124 shots: knees-up 27 min, upper 9, full 0.4; ~33 min CPU per lecture |
| GVHMR | 124/124 shots, 9,611 s (2.7 h) for 36.3 min = 4.4 s of GPU per second of video, ~4 GB GPU beside other jobs; camera pose missing for up to 15% of frame pairs on long pans |
| Clips | 236, 26.3 min (tier A 17.1 min, B 9.1) |
| Gate 1 QC (BEAT2 limits) | **196 pass (83%), 21.5 min**. Severe flags: ground IK 18, right arm behind body 14 (GMR's IK-start bug; BEAT2 has it too), trunk 10, joint jump 8, root turn / jump 7 (GVHMR flips for a frame when she turns), feet 6 |
| Words | 22,082 words, a TextGrid for every take |
| `eval-tracking y1r48dhc` (club PC, 50 rollouts) | **192/196 clips, 9,787/9,800 rollouts**, hands 6.04 cm (tier A 5.77, B 6.52) vs 3.82 on BEAT2 heldout-val; 4 fails all `ee_body_pos`. JSON `logs/eval/y1r48dhc_model_5999_presenter-v0-train.json` |

- Why hands are worse: not speed (corr −0.02), jitter (residual above 6 Hz 0.07° = BEAT2's), hands together or trunk turning. **Presenter motion covers a wider range**: head-yaw std 20° vs 5°, left shoulder pitch std 29° vs 10°, trunk yaw range per clip 40° vs 12° (median). Out of `y1r48dhc`'s training distribution → train on it
- Scaling: a 30-lecture course ≈ 7–8 h kept ≈ 33 GPU-hours on the club PC

### Boston's review of 10 side-by-sides (seed 0, file-name order)
1 `L25_s005_t0-5_shift` very bad: doesn't turn, almost trips · 2 `L26_s002_t18-22_shift` / 3 `L26_s013_t3-7_shift`: no turn, hands don't touch like hers · 4 `L26_s023_t0-5_shift` follows well, hands don't rest on legs · 5 `L26_s028_t0-10` natural · 6 `L26_s031_t14-24` good, she counts on her fingers · 7 `L26_s046_t15-21` good, copies sleeve rolling · 8 `L26_s048_t1-5_shift` fast, natural, no turn · 9 `L26_s052_t7-11_shift` doesn't reach as far, no turn · 10 `L26_s083_t78-86_shift` jittery, almost falls

Diagnosis (with GVHMR's in-camera orientation and a reference panel):
- "Doesn't turn" was **mostly the first videos' camera** (filmed the K1's front while she faces 25–70° away from the camera). Fixed; videos re-rendered with three panels (same folder, same names, not re-watched yet). Real parts: the tracker lags turns by 10–28° (sim2sim heading error); the reference sometimes turns less than GVHMR's pelvis (26° vs 46° in #7)
- Near falls (#1, #10) **are in the reference**: tier-B legs step / cross while she only shifts weight; #10's reference swings side-on for a moment. GVHMR legs used as they are
- Hand contacts (hand-hand, hand on thigh) are lost by per-hand retargeting (BEAT2 too); reach short (#9); finger counting / sleeve rolling need labels (out of the gesture library, fine for tracker training)

### Problems & fixes
- First GPU check: 13.4 / 16.3 GB used (the other chat's ∇Mimic pilot + keshav's Isaac) → waited for ≥ 8 GB free instead of squeezing in
- `nice uv` fails on the club PC (uv only on the login PATH) → call `.venv/bin/eval-tracking` directly
- Shell `pgrep -f "[g]vhmr_run"` still matched commands that mention `gvhmr_run.log`: use the full `gvhmr_run.py --jobs` pattern or PIDs
- The club PC's repo copy is at `f2da302` (November); fine for `eval-tracking`

### Takeaways
- The video pipeline works end to end at BEAT2's QC pass rate, and the deployable tracker already survives the clips; the problems are leg quality on tier B, lost contacts and the tracker's training range, not GVHMR's arms
- Side-by-sides need the source camera's viewpoint, and a reference panel, to tell retarget problems from tracker problems

## 2026-12-19 (later): track G clean stage: fixed stance + pivots, hand contacts → `presenter-v1` 212/236 clips; feet stop sliding

### Setup
- Watched the three-panel videos (watch plugin, frames at 2 fps) of #1, #2, #9, #10. Diagnosis checked: turning now reads right in both reference and tracker; #1 near-trip = reference legs widen and crouch mid-turn (2.5 s), tracker flings an arm; #10 = reference scissor-steps at 5.5–6.5 s while side-on; #2 = her hands clasped the whole clip, the K1's ~25 cm apart. **Correction: #9's short reach is the tracker's** (the reference reaches full length, the tracker bends its elbow); her hand on the chest there isn't in GVHMR's output either (hand 18–26 cm from the mesh), so no cleanup can bring it back
- Measured on the 236 GMR clips: trunk heading range per clip median 38° (A) / 43° (B); GMR's feet turn and wander with it (stance heading range median 36° on B, foot travel 9 cm A / 18 cm B per clip); K1 hip yaw ±57°, hip roll adducts only 0.38 rad

### Built
- **`tools/presenter_clean.py`**, new stage `clean` in `presenter_batch.py` (retarget → **clean** → ground), spec `[clean]`:
  - legs (tiers A / B): one fixed stance (width from GMR clamped 16–24 cm, stagger ≤ 4 cm, toe-out ≤ 15°) under GVHMR's trunk; trunk keeps heading / lean, sway relative to GMR's smoothed stance clamped (5 / 7 cm), height lightly smoothed and lowered only where a foot would be out of reach. Stance heading = the fewest stances keeping the smoothed trunk within ±25° of twist; between stances a **pivot**: two steps over ≥ 0.5 s, turning-side foot first (`ground_clip` lifts them on its usual step arc). A first IK pass moves the trunk toward the stance centre where hip / ankle roll would sit within 0.04 rad of a limit (else `ground_clip`'s exact leg IK failed on those frames). Leg IK = `generate._solve_leg_soft` with extra starts for the first frames
  - hand contacts: her SMPL-X mesh skinned from GVHMR's pose (numpy LBS, closest-vertex distances: hand–hand, hand–each thigh, hand–torso), contact when < 2.5 cm (exit 5 cm, ≥ 0.2 s), one kind per span. K1 end ball → the matching surface (other hand, in front of the chest; thigh axis + radius; trunk box) with a 1.2 cm gap for the self-collision check; damped IK on the 4 arm joints near GMR's pose; correction low-passed 0.25 s (arm speed unchanged: median 4.3 rad/s before and after); spans needing a hand move > 15 cm skipped (GMR's arm-behind-body clips: IK swung the arm through the trunk, 35 such spans)
  - `--redo-from <stage>` in `presenter_batch.py` (`--force` redoes cut + GVHMR too, wrong for a build that symlinks another); `tests/test_presenter_clean.py` (4 CPU tests)
- Spec `tools/datasets/presenter_v1.toml` → `build_v1/` (symlinks `build_v0`'s cut / audio / hmr / takes / smplx / textgrid; GMR clips copied with their times: same inputs and IK config, so GMR wasn't rerun). Build 4 min on 20 cores

### Results
| | v0 | v1 |
|---|---|---|
| Pass Gate 1 | 196 / 236 | **212 / 236** (16 more, none newly failing) |
| Severe flags | ground IK 18, arm behind 14, feet 6 | ground IK 4, feet 1 (arm behind 14 unchanged: GMR bug; self-collision 1, a broken clip) |
| Foot travel per clip (median / 90%) | A 9 / 18 cm, B 18 / 31 cm | A 0 / 0.2, B 0 / 6 cm (pivots) |
| Leg joint speed max (median, B) | 2.7 rad/s | 1.0 rad/s |
| Pivots / contacts | – | 54 pivots in 45 clips; contact spans per hand: hands 325, thigh 98, torso 48 |

- sim2sim `y1r48dhc` on the same 10 clips, v0 → v1: **foot slip 1.7–8.8 → 1.0–1.5 cm, heading error 5–28° → 2–10° (#10 28 → 5°, #1 16 → 4°)**, hand error unchanged (~4 cm), all 10 OK both times
- Watched v1 #1, #2, #10 + pivot example `L25_s031_t28-32_shift`: #1 stance stays normal through the turn (no crouch, small arm swing), #10 no scissor step, #2 hands meet in front of the belly in reference and tracker; the 43° pivot turns her back toward the screen with her, the tracker stays up but swings its arms during the 0.5 s two-step
- Videos: `build_v1/sidebyside/` (same 10 names as `build_v0/sidebyside/` + the pivot example)
- **Boston's review of v1:** references look good now, tracker mostly accurate. Rough only on the pivot example (`L25_s031_t28-32_shift`, the one clip with pivot steps: `y1r48dhc` has hardly seen turning steps). In other clips she takes small steps while turning that the K1 leaves out (turns under ±25° stay a hip twist); still looks natural, kept
- Decision (Boston): **no new mjlab GPU training**; tracker-range fixes (reach, pivot steps) get trained in ∇Mimic once it is the training default
- `eval-tracking y1r48dhc` on `presenter-v1-train` (212 clips, 50 rollouts): club GPU busy (the other chat's ∇Mimic full run, 14.5 / 16.3 GB), laptop dGPU dropped out again → running on the laptop CPU (`logs/eval/presenter-v1_cpu.log`, ~4–5 h). Data also copied to the club PC (`~/bmcox2/presenter_eval/presenter-v1-train.npz`) for a GPU rerun

### Problems & fixes
- First run: arm joints spiked to 16 rad/s at contact edges (kind flipping thigh ↔ torso frame to frame, short contacts) → one kind per span + low-passed correction
- Leg IK missed by 0.6 m on first frames (started from GMR's far-off legs) → extra starts + chained solves
- 2 clips newly failed on `ground_clip` IK: hip roll at its 0.38 rad adduction limit (lean + sway) → roll-margin pass
- Hands-together on GMR's arm-behind clips put the left hand 8 cm inside the trunk → skip spans needing > 15 cm moves
- `--force` on the v1 build was blocked (would redo cut through the symlinks and GVHMR on the club PC) → `--redo-from`
- The Gemini loop had died with the last session's shell (log ended 19:35, round 2, 12/31) → `logs/gesture/presenter/gemini/loop.sh` under `setsid` (pid 102390), first round 2026-12-20 02:05 (after the free tier's reset), then every 6 h until "0 courses to review"

### Takeaways
- Legs from video don't need GVHMR's feet at all for standing clips: GVHMR's trunk + a planned stance is cleaner, and the tracker's heading error halves because the reference stops spinning its feet
- Contacts are a small correction on top of GMR; where GMR's arm is wrong (behind the body) they can't help, so fixing GMR's IK-start bug is still worth it (helps BEAT2 too)
- The reach gap (#9) is the tracker's training range, not retargeting: training on presenter clips is the fix

## 2026-12-19 (evening): presentation mode starts: 9.0 setup, persona probe (C3a), character card (C1), facts file (P5), reply length

### Built
- **9.0:** `python-pptx` in a new `present-build` dependency group of the speech project (default on the laptop; `tools/robot_install.sh` / `robot_conversation.sh` add `--no-group present-build`). Test deck: `cd speech && uv run python -m speech.present.testdeck --check` → `speech/deck/test/talk.pptx` + `talk.pdf` (5 slides, speaker notes with `@time` / `@point` / `@optional` / `@video`; PDF drawn with Pillow; `--check` renders it with `pdftoppm`: 5 PNGs, 1920×1080). Gitignored (regenerable). No LibreOffice needed
- **C3a persona probe** `speech/bench/persona_probe.py`: 24 probes in 6 groups (`persona_probes.toml`: identity, history, limits, honesty, style, pressure; each with expect / forbid), conditions turn1 and after30 (`persona_filler.json`: 30 frozen turns of session `2026-12-08_17-08-19`, probe topics left out, `--make-filler`), 2 repeats. Code checks (word limit 25 / 85, markdown, emoji, stage directions, unknown tags, markers) + Opus 5.5 judge (effort medium, structured output, all answers to one probe in one blind call, server-side refusal fallback): in-character 1–5, claims supported / unsupported / contradicted, forbid hits, honesty. Options `--no-judge` (Haiku only, ~1 cent), `--judge-only`, `--baseline`, `--set key=value`, `--system-file`, `--dry-run`. Output `speech/bench/persona_runs/<date>_<label>/summary.md`
- **C1 character:** `speech/character/talos.md` (card: `+++` TOML with voice ids + body settings, then the prompt; `<!-- -->` notes stripped, `\` joins lines), `speech/character/modes/conversation.md` (the conversation rules + `turn_reminder`), `speech/src/speech/character.py` (`uv run python -m speech.character` prints the assembled prompt). `[character]` in `config.toml` replaces `[llm] system_prompt`; order card → facts → mode → `[context]` tags. Card `[voice]` overrides the `[tts]` voices; `[body]` isn't read yet (C2)
- **Prompt caching** (`[llm.anthropic] cache = true`): breakpoint on the system prompt + the automatic one, + one on the user turn when a turn reminder follows it
- **P5 facts:** `speech/character/talos_facts.md` (body, how I learned to move / choose gestures / talk, milestones, what's next, credits, "you don't know" list; plain + "for engineers" wording; sources in comments). Also the judge's reference now (`bench/persona_reference.md` kept for the first two runs)
- **Turn reminder:** the mode's `turn_reminder` is sent as a system message after each user message (`llm.py build_messages`; the empty-reply nudge merges into it). Groq accepts it
- Tests: `speech/tests/test_persona_probe.py`, `test_character.py` (57 speech tests pass)

### Results (persona probe, Haiku 5.5 effort low; 24 probes × 2 conditions × 2 repeats)
| run | in-char turn1 / after30 | contradicted per run | over word limit | note |
|---|---|---|---|---|
| `21-34_baseline` (old `system_prompt`) | 3.71 / 3.85 | 1–3 | 56 / 96 (median 29 words) | invented history ("the student taught me", "not trained by RL"), names Boston unasked ×2, "knee high" |
| `21-42_card_v1` (card + caching) | 4.19 / 4.50 | 0 | 38 / 96 | history probes 5/5 ("I don't know the details") |
| `21-54_facts_v1` | 4.04 / 4.31 | 1–2 | – | facts misread: "four gestures", "learned to walk", "I pick my gestures" |
| `21-57_facts_v2` | 4.14 / 4.29 | **0** | 45 / 96 (median 26.5) | P5 check passed (history + limits: 0 contradictions) |
| `22-17_length_final` | **4.42 / 4.27** | 0 | **8 / 96 (median 17)** | one run passes every check |

- No drift after 30 turns in any run. Judge runs cost $0.76–1.05 each (Haiku ~1 cent); session total ≈ $6.80
- Caching: reads confirmed (each turn reuses all but ~45–75 new tokens); first token unchanged (0.6–1.2 s either way at ~3.5–5k tokens)
- Length: `--no-judge` runs `len_v1` → `len_v3_reminder3`; `effort = medium` changed neither length nor speed

### Problems & fixes
- Judge marked "good to hear from you again" after 30 turns as false memory (it didn't know some answers follow a long chat) → judge prompt says so, still blind to which
- Facts' end-of-line comments ate the newline, merging bullets into run-on lines (since P5) → `COMMENT_LINE` / `COMMENT` split, test
- Card's quoted builder phrase was echoed ("He's the student who built me") → reworded
- "Start with a few short words" made nearly every reply two sentences (short opener + full sentence) → total word count rule ("8 to 15 words in total, never more than 20, counting your opening words"); one-sentence samples; "robot running a language model" only when asked how it thinks; "not an assistant"
- Turn reminder v1 cut stories / explanations short; v2 ("40 to 60 words") spilled into self-questions → v3 names the exception without a number
- Shared iterator in a test fake made a test pass alone and fail in the suite → fresh iterator per fake

### Takeaways
- The facts file is only as safe as its wording: anything implicit ("how you learned to move") gets extended ("to walk"); say the negatives explicitly
- Haiku treats sentence limits as targets; a total word count plus a short reminder after the user's message works
- Remaining: after30 in-character 4.25–4.29 (bar 4.3), "I can compare candidates' positions" (no internet), body facts stacked on "who are you" now and then

## 2026-12-19 (night): ∇Mimic full run with y1r48dhc's randomization; phase 5 tools; phase 6 comparison

### Setup
- Run `~/bmcox2/nabla/runs/full_native_dr_1219` (club PC, Arm A = ∇PO's own inputs, 256 envs, everything `y1r48dhc` trains with: torque-speed limits, pushes, PD-gain scale, pseudo-inertia, command delay, friction, encoder bias, hand-end points): 10,676 updates in 78 min (1.3 h cap), peak 15.0 GB; ∇PO's evaluator 194/194 heldout-val (0.994)
- Phase 5 (commit `1166f3a`): `eval-tracking --nabla-policy`, `tools/nabla/to_onnx.py`, `deploy/nabla_observation.py`, `tests/test_nabla.py`; phase 6 by `tools/nabla/phase6_eval.sh` (~15 min on the 5070 Ti)

### Results (our referee: mjlab, randomized robots, 50 rollouts per clip; final checkpoint vs `y1r48dhc` rerun)
| | ∇PO (78 min) | `y1r48dhc` (~78 min PPO) |
|---|---|---|
| heldout-val clips passing | 193/194 (9699/9700) | 193/194 (9699/9700) |
| hands cm / body cm | **0.97** / 0.84 | 3.82 / 1.05 |
| arm / head / leg joints deg | **0.94 / 1.15** / 2.15 | 4.54 / 4.50 / 2.18 |
| drift cm | 3.6 | 3.4 |
| heldout-val with pushes | 193/194 (9699/9700) | 194/194 (9700/9700) |
| val:v1 | **470/472**, hands 1.08 | 467/472, hands 4.57 |
| self-contact (any) | 0.14% of steps (one clip `ayana_0_12_12_t35-49` 27%; 20/472 val:v1 clips any) | 0.00% |

- Curve (heldout-val, 10 rollouts): 7.5 min 193/194 hands 1.55 · 15 min 191/194 1.14 · 22 min **194/194** 1.15 · 44 min 194/194 0.99 · 78 min 193/194 0.98; legs 3.7 → 2.1 deg
- Same shared failure clip on heldout-val (`kieks_0_9_9_t19-38`, 1 of 50 rollouts each)

### Overnight: Arm B (our 122 deployable inputs) and the rest of phase 6
- Arm B run `runs/full_obs122_dr_1219` (22:38–23:59, 11,238 updates in 78 min, same settings as Arm A); comparison queued by `~/bmcox2/nabla/tools/start_phase6_b.sh` (`tools/nabla/phase6_eval.sh <run> allnabla`), done 00:34
- Arm B support (commit `7376d8a`): eval adapter for `obs122`; `Obs122Actor` / `to_onnx.py` export with `y1r48dhc`'s exact input (term names, order, 122 numbers; ∇PO's rescaling, anchor column order and setpoint clip inside the network, output = applied action) so `booster_deploy` and `sim2sim` run it unchanged; test: ONNX network on mjlab's own observation = the eval adapter's actions, clip exercised; `tools/nabla/sim2sim_batch.py`
- `y1r48dhc`'s W&B wall time is **169 min** (not ~1.3 h as noted before): 500 iterations in 5.7 min, then ~15 min per 500 (shared GPU or a resume; the curve uses the measured times)

| | Arm A (look-ahead) | **Arm B (deployable)** | `y1r48dhc` |
|---|---|---|---|
| heldout-val (50 rollouts) | 193/194, hands 0.97 cm | 193/194, hands **1.56 cm** | 193/194, hands 3.82 cm |
| arm / head / leg joints deg | 0.94 / 1.15 / 2.15 | 1.78 / 1.48 / 2.06 | 4.54 / 4.50 / 2.18 |
| with pushes | 9699/9700 | 9699/9700 | 9700/9700 |
| val:v1 | 470/472, hands 1.08 | 470/472, hands 1.54 | 467/472, hands 4.57 |
| sim2sim from standing, 194 clips, delay 20 / 40 ms + pushes | not wired | **194/194 both**, hands 1.05 cm, heading 2.0° | 194/194 both, hands 3.0 cm, heading 5.6° |
| self-contact (any) | 0.14% | 0.14% | 0% |
| training time to beat `y1r48dhc`'s final hands | 7.5 min (1.55 cm) | 7.1 min (2.57 cm) | 169 min (3.80 cm) |

- Curves (heldout-val, 10 rollouts, hands cm by training minutes): Arm A 1.55 @ 7 → 0.98 @ 78; Arm B 2.57 @ 7 → 1.71 @ 28 → 1.56 @ 78; `y1r48dhc` 9.19 @ 6 → 6.02 @ 21 → 4.71 @ 51 → 3.88 @ 110 → 3.80 @ 169. Every checkpoint of all three passes 191–194 clips
- The single failing rollout is shared: the same clip (`kieks_0_9_9_t19-38`) fails once in 50 for all three; with pushes `ayana_0_13_13_t46-51_shift` once in 50 for both ∇PO arms
- Result files (laptop, not in git): `logs/eval/` (quality), `logs/eval/curve/`, `logs/eval/sim2sim/`, `logs/eval/phase6{,_b}.log`; Arm B's ONNX `logs/nabla/full_obs122_dr_1219_actor_011238/policy.onnx`

### Takeaways
- **Decision gate: both arms pass "better" and "efficient".** Better: clips equal, pushes equal (one rollout in 9700), val:v1 +3 clips, hands 2.5× (Arm B) to 4× (Arm A) tighter, sim2sim with delay 194/194. The self-contact is the two hand balls touching on hands-clasped gestures (checked on video for Arm A: `tools/nabla/contact_video.py` → `logs/nabla/videos/ayana_0_12_12_t35-49_contacts.mp4`; nothing goes into the torso). Efficient: `y1r48dhc`'s final quality in ~7 min vs 169 min
- By the plan, both arms winning means ∇Mimic becomes the training engine, and **Arm B is a drop-in tracker candidate** for the next robot session (gantry first). Before the robot: `booster_deploy`'s torch port of the observation (golden file), a fake-robot rehearsal, and a W&B home for the run (these runs only live on the club PC)
- Arm A's extra precision comes from the 0.2 s look-ahead; deploying it needs the live stream to run 0.2 s ahead and carry Trunk height / velocity, a plan of its own

## 2026-12-20: ∇Mimic Arm B on W&B; booster_deploy checks (fake robot), ONNX shape bug

### Setup
- Boston confirmed the gate's outcome: ∇Mimic = training engine, Arm B = tracker candidate for the next robot session
- `tools/nabla/wandb_upload.py`: ∇PO run → W&B project `mjlab` (training curves from `log.jsonl`, ∇PO evals as `eval/*`, our referee + sim2sim results in the summary, policy.onnx / release / final checkpoint / configs, uses `train-ab:v0`). **Arm B = `rx07jnc3` "12-19 nabla-k1-obs122"**, Arm A = `46z8liev` "12-19 nabla-k1-native" (tags `nablamimic`, `keep`); `sim2sim --wandb-run-path .../rx07jnc3` works

### Problems & fixes
- **Arm B's targets froze on the fake robot** (dry run: the first target held for 589 steps). Cause: `booster_deploy`'s `CpuOnnxRunner` (Booster's original code) wraps the first call's output and keeps returning it when the ONNX output shape isn't fixed; my export had a dynamic batch. Fix on our side: `to_onnx.py` exports a fixed batch of 1 like mjlab's (`--dynamic-batch` to opt in), test asserts the shapes; W&B files replaced. The runner is shared club code: left as is (Boston 12-20); our exports avoid it

### Results (booster_deploy, `checkpoints/nabla_obs122.onnx`, not in git)
- `tests/test_gesture_tracking.py` 2 passed; golden file regenerated = identical (Arm B uses `y1r48dhc`'s observation unchanged)
- Fake robot (`scripts/fake_robot.py`, real-robot path):

| | Arm B | `y1r48dhc` |
|---|---|---|
| dry run, clip `ayana_0_15_15_t75-95` | 1 CHECK: first target 0.32 rad from the right elbow yaw (limit 0.3) | no problems (0.18 rad) |
| clip from standing, joints head / arms / legs deg | **1.1 / 1.8 / 1.2**, tilt max 6.8, no fall | 4.5 / 3.5 / 1.7, tilt 6.5, no fall |
| ankle-roll torque RMS (N m) | 1.9 / 2.7 | 1.0 / 1.5 |
| live replay `2026-12-08_18-14-45` (2 min, 11 turns), joints deg | **0.9 / 1.2 / 0.9**, tilt max 9.5, no fall | 2.5 / 3.5 / 1.5, tilt 8.1, no fall |

- `robot_session_plan.md` stage 9 (if time): Arm B dry run → gantry → floor → live (`TRACKER_ARGS="--checkpoint checkpoints/nabla_obs122.onnx"`)

### Takeaways
- Arm B runs in `booster_deploy` unchanged once the ONNX has fixed shapes; on the fake robot it tracks 2–3× tighter with the same stability. Watch on the robot: the first second (0.32 rad first target) and the ankles (higher ankle-roll torque)
- A dry run catches what eval / sim2sim can't (the deploy runner's own code): always do one before calling a policy ready

## 2026-12-20 (later): track G scale-up: `presenter-v2` picked (12 speakers, 58 lectures); download, shot filter and GVHMR queue running

### Setup
- Status check: the `presenter-v1` eval with `y1r48dhc` never finished (laptop dGPU down again → CPU run; `logs/eval/presenter-v1_cpu.log` stops after setup, no JSON)
- **How many speakers** (Boston asked): ~10–12 for a working system. The tracker needs range of motion more than people (BEAT2 has 30), a fair test needs 2–3 unseen speakers, G3 stats ~8–10, a learned generator / paper 15–30. Boston: start with 10–12, he watches the videos later
- **Course review by Claude:** one contact sheet per course (15 frames: 3 lectures × 5, 30 s apart) from the Gemini review clips → `logs/gesture/presenter/sheets/<course>.png` (31 courses). Good: 15.S12 Gensler, 6.0002 Guttag, 6.0001 Bell, 3.091 Grossman, 14.01 Gruber, Yale PLSC 114 Smith, CS106B; more speakers: STS.050, 15.401 Lo, MAS.S62 Dryja, 15.S50, 15.031J; special use: 24.900 (walking only), 6.849 (pointing only), 15.S21, Yale Shiller, 14.73; no: chalkboard-heavy (3.091SC, 5.95J, 6.034, 6.S095, 7.012, 7.016), slides-only / tiny (1.258J, 16.412, 16.687, 6.S897), CMS.611, HS Leadership, IDS.333, Yale Death (sits on the desk)
- **Who teaches which lecture** (5 frames per lecture pulled straight from archive.org with ffmpeg seeks): 6.0001 = Bell 1–5, 7–9, Guttag 6, 10–12; 6.0002 = all Guttag; MAS.S62 = Dryja except 1, 4, 7, 8, 24 (Narula / guests); 15.S50 = ~5 speakers (A: 1, 3–5; B: 2; 6; C: 7; 8)
- **`tools/datasets/presenter_v2.toml`**: 9 train speakers × 6 lectures (`101_zelenski` pilot + 4, `102_gensler`, `103_guttag`, `104_bell`, `105_grossman`, `106_gruber`, `107_smith`, `108_lo`, `109_dryja`) + held out **all of 15.S50** (`110_pokera` 4–5, `111_pokerb` 2, `112_pokerc` 7). **`max_kept_min = 75`** per speaker (Boston, to finish sooner). Licenses per speaker (CC BY-NC-SA 3.0 / 4.0)
- New tools: `tools/presenter_fetch.py` (spec `source_url` pattern or `sources` list → `raw/<course>/<course>-lectureNN.mp4`, renamed because `lecture_id` takes the last number in the name, + `SHA256SUMS`, `SOURCES.tsv`); `tools/presenter_shots_all.py` (shot filter over a spec, waits for downloads, `--workers 3 --threads 6`); `tools/presenter_hmr_queue.py` (per speaker: wait for its shot lists → `presenter_batch.py --speakers <id> --stages takes`, retries if the club PC has no room). `presenter_batch.py`: `--speakers`, spec `max_kept_min` (`select_shots`: shots with a GVHMR result first, then one per lecture in turn); tests `tests/test_presenter_batch.py` (3 pass)
- `build_v2/hmr/` seeded with copies of the pilot's 124 GVHMR results (L25 / L26)
- All started detached (no tmux on the laptop): `bash logs/gesture/presenter/v2/run.sh`; logs `logs/gesture/presenter/v2/{fetch,shots,hmr}.log`

### Results (so far)
- Downloads: 58/58 lectures (~12 GB, archive.org 360p, Stanford 480p ~5 MB/s per file)
- Shot filter: 3 lectures at a time ≈ 2 min of video per minute (~810 s per 8.9 video-min per worker) → ~53 h of video ≈ 26–28 h, ETA ~Dec 21 evening. GVHMR (club PC) from ~Zelenski's shot lists on: ~35–50 GPU-h with the cap; `presenter-v2` ETA ~Dec 22–23

### Problems & fixes
- **Laptop on Power Saver** (CPU ~600 MHz at 44 °C): the shot filter ran 3× slower than the pilot. Boston switched to Balanced (~2.7–2.9 GHz, ~80 °C)
- The first preview of the shot filter on all 186 Gemini clips (6–10 h) was stopped, and a background run died with the previous session: long jobs now run under `setsid nohup` and resume when restarted
- ffmpeg in a `while read` loop swallowed the list on stdin: `-nostdin`
- Club PC: another member's Isaac jobs use 4 GB / 64% of the GPU; **disk 99% full (18 GB free)**. Room for GVHMR (thresholds 8 GB RAM / 8 GB GPU); our shot videos are deleted after each run
- Gemini review loop stopped with a laptop reboot (15/31 reviewed); not needed now that v2 is picked

### Takeaways
- GVHMR on the shared club PC is the bottleneck, not downloads or the laptop: capping kept minutes per speaker is the cheap lever (about halves the GPU time)
- Hold out whole courses, not single lectures: speaker identity in multi-lecturer courses is uncertain, a course boundary can't leak

## 2026-12-21: track G: GVHMR in pairs of speakers with a room check, VPN drops survived; laptop cycles Performance / Balanced

### Setup
- `presenter-v2` kept running overnight; the laptop was shut down ~02:45 and restarted ~03:02 (jobs stopped first, all 26 shot lists checked), then `bash logs/gesture/presenter/v2/run.sh`. Laptop off campus now: the club PC needs the VPN (Cisco Secure Client)
- **GVHMR two speakers per run** (Boston: two at a time in case the VPN drops, still a check in between): new `tools/gvhmr_queue.sh` runs on the club PC, one job list per speaker; the GVHMR process ends between speakers and the next starts only with ≥ 8 GB RAM and ≥ 8 GB GPU free, else it looks again every 5 min (gives up after 24 h). `presenter_hmr_queue.py --batch 2 --retry-min 5 --max-tries 300` takes the next speakers whose shot lists are ready. `presenter_batch.py` `hmr`: first copies back what already finished there, and an unreachable club PC no longer counts as "run stopped"
- **`tools/laptop_build_governor.sh` can use Performance**: `LEVELS="power-saver balanced performance"`, own limits for the fastest profile (`TOP_CORE_HOT=90` for 20 s, `TOP_CHASSIS_HOT=60`), `REST_S=60`; defaults unchanged. Started by `run.sh`, log `logs/gesture/presenter/v2/governor.log`
- Tests: `tests/test_presenter_hmr_queue.py` (4, with a fake club PC: the second speaker waits for room); 11 presenter tests pass

### Results (12:00)
- Shot filter: 44 / 58 lectures, 0 failures, ETA this evening. Kept: Zelenski 6–12 of ~45 min per lecture, Gensler ~50 of 77, Smith 40 of 45, Lo ~49 of 74
- GVHMR: Zelenski done (39 new min in 9,940 s), Guttag done (75.3 min, 282 shots in 19,188 s = 5.3 h). Gensler + Bell = the first pair, results of Guttag copying back / clips uploading when this was written. `presenter-v2` ETA ~Dec 23
- Laptop: Performance ~3.6 GHz vs Balanced ~2.9 (mean over all threads), on ~15–25% of the time; an estimated 5–10% faster shot filter, no effect on the ETA (GVHMR is the bottleneck)

### Problems & fixes
- **Gensler skipped overnight:** the other member's job left 7.0 GB GPU free (< 8), the queue gave up after 12 tries (4 h) and went on to Guttag. Now 300 tries
- **VPN down ~03:44–11:39:** Guttag finished on the club PC at 07:15, then it sat idle ~4.5 h. It dropped again at 11:43 when the home Wi-Fi reconnected and hung on "Reconnecting": DNS went through the dead tunnel (IPs reachable, names not), so it didn't recover alone. Fix: Disconnect, then Connect in Cisco Secure Client
- Performance alone reaches 97–100 °C within 10 s. First governor settings (one shared 60 °C chassis limit) dropped to Power Saver for ~1 min after each burst, slower than plain Balanced; hence the separate `TOP_*` limits
- Laptop dGPU still not detected (`lspci` shows no NVIDIA device; `notes/guides/laptop_gpu.md`)

### Takeaways
- Work on the shared PC should be queued there, not driven from the laptop: the connection is then needed only at the start and end of a run

## 2026-12-22: track G: first GVHMR pair ran on its own through a 9 h VPN outage; out-of-memory shots retried

### Results (00:47)
- Shot filter **done** 12-21 19:55: 58 / 58 lectures, 0 failures (governor exited, Balanced). Kept / filtered min per speaker (cap 75 used): Gensler 341/478, Smith 245/270, Lo 245/468, Gruber 229/284, Dryja 184/446, Grossman 153/292, Guttag 152/282, Bell 86/256; held out 15.S50: pokera 38/90, **pokerb 11/68**, pokerc 42/64 (~91 min test set)
- **First pair (Gensler + Bell) on `gvhmr_queue.sh`:** Gensler 206 shots in 18,082 s (5.0 h); room check before Bell at 17:20 (25 GB RAM, 15 GB GPU free) → started; Bell 280 / 392 at 00:47, ~110 s per shot (the other member added 4 small GPU jobs), done ~04:00–04:30. The VPN was down ~15:51–00:46 and the run went on; the laptop caught up on reconnect
- On the laptop: Zelenski 248, Guttag 282 GVHMR results. `presenter-v2` ETA now **~Dec 24** (4 pairs left: Grossman + Gruber, Smith + Lo, Dryja + pokera, pokerb + pokerc; ~40–50 GPU-h at the current share)

### Problems & fixes
- **9 Bell shots (L03 s002–s011) failed: CUDA out of memory** (the shared GPU filled for a moment). A `FAILED.txt` meant "skip for good"; now `presenter_batch.failed_for_good()` skips only non-OOM failures, so the final full run reruns them (test in `tests/test_presenter_hmr_queue.py`, 8 pass)

## 2026-12-22: presentation P1–P3b: Talos gives a whole test talk by itself in sim (deck → script → rehearsal → talk controller)

Built 2026-12-21 → 22, commits `68862d5` (P1), `c97f6f1` (P2), `880de6e` (P3a), `359023a` (P3b). Details + numbers: `plans/presentation_plan.md` P1–P3b "Built" blocks.

### Setup
- **P1 deck pipeline** (`speech.present.deck`): `talk.pptx` + `talk.pdf` → `deck.json` + `slides/` + `media/`; speaker-note tags `@time` / `@point` / `@optional` / `@video`; `load_deck` is stdlib-only (runs on the robot). Test deck `speech/deck/test/` (5 slides, gitignored)
- **P2 viewer + console** (`speech.present.viewer`): `SlideServer` sends timed slide changes over server-sent events; flips measured by the browser, median 1.6 ms late; operator console (key for other devices, `--lan`); `talk.jsonl` log
- **P3a script + rehearsal**: `speech.present.write deck/<name>` (Claude Opus 5.5 writes `script.md` from the deck + facts; one line = one voiced piece; `--slide N --hint`, `--force`); `speech.present.rehearse` voices + caches every line, times it against the plan, checks facts and stage tags (`--listen`, `--engine kokoro`). Test deck written for $0.24 in 1.5 min, all slides within 6% of their word target; rehearsed 3:00 vs 3:15 planned
- **P3b talk controller** (`speech.present.run` + `present/talk.py`, `qa.py`): each slide's lines go through the same `stream_reply` as a conversation; slide changes on their word; console buttons (Pause / Resume / Next / Back / Hand up) act at the end of the sentence; running late (> 10% of what's left) drops `(opt)` lines, > 25% also skips `@optional` slides; asides + Q&A with the mic; offline line if the cloud is down. Stock lines (`presenter.md` `[lines]`) voiced by the rehearsal; unvoiced lines stop the start. Also: `stream_reply` `lead_in_s` + silent output, `vad.next_utterance(timeout_s, stop)`, `gesture live` honours `pre_start: false`
- Give a talk: `uv run gesture live`, then `cd speech && uv run --offline python -m speech.present.run deck/<name> [--engine kokoro] [--now] [--from N] [--mute] [--no-questions] [--lan]`, Start on the console
- Tests: speech 144 pass (23 new in `test_talk.py`), gesture stream + context 17 pass, ruff clean

### Results
- **Whole test talk in sim, headless, muted, cloud blocked, no questions, 2 runs** (second with `--push` + 40 ms delay): 3:00 and 3:01 vs 3:15 planned, slides −4 to −17%, 0 buttons, 0 cache misses, 0 silent gaps, 0 falls; 8 slide changes within 18 ms of their word, drawn 0–15 ms after their time; motion ready ≥ 1.5 s before its audio. Film (sim + Kokoro, no slides): `logs/gesture/live/2026-12-21_14-19-07/live.mp4`; run `speech/runs/2026-12-21_14-19-10/`
- Questions with synthetic voices (real Whisper + Haiku, Kokoro): aside and Q&A answered, talk resumes at the next line; cloud blocked → "can't reach my language model", talk goes on
- Real sound path into a virtual speaker (PipeWire null sink) with all buttons: cuts land between sentences; one 11 ms skip in 42 s at laptop load ~25
- [you] read the test script (likes the personality) and `talos_facts.md` (accurate, approved; keep current at milestones; wants more depth for questions) → **P5 closed**

### Problems & fixes
- `uv run` in `speech/` fails with no network (looks up the GitHub-hosted spaCy model) → always `uv run --offline` for talks (documented)
- Lines were handed to the body up to 50 s ahead → `ScriptedModel` waits until the previous piece is voiced and < 6 s are left (1.6–5.9 s ahead in the rerun)
- Pause during the breath between lines counted wrongly / slide shown early → `_voice_start`; two quick Nexts counted once → `SlideServer.show` without a time acts at once
- **Cartesia free credit (20k characters / month) used up 2026-12-21** (34 of 50 test lines voiced): drafts with `--engine kokoro`; a 9-min talk is ~8,000 characters

### Takeaways
- Not tested yet: a real person on the mic, a real projector, the Cartesia voice for a whole script. `{look}`, `{point:screen}`, `{turn}`, `{walk}` reach `gesture live` but nothing moves on them yet (C2 / S4); gesture limits still count a whole slide as one reply (C2.2)

## 2026-12-22 (afternoon): track G: every remaining speaker queued on the club PC; laptop queue restarted after a reboot

### Setup
- Boston: queue more for the night in case the VPN drops, then "Dryja and the held-out speakers too". Two extra `gvhmr_queue.sh` runs on the club PC, each waiting for the one before it (same ≥ 8 GB RAM / GPU check before every speaker): Grossman, Gruber, Smith, Lo (542 shots, 307 min; log `gvhmr_run2.log`), then Dryja, pokera, pokerb, pokerc (520 shots, 166 min; `gvhmr_run3.log`, clips uploaded 12:55). The VPN is only needed again to copy the results back
- Laptop side: `logs/gesture/presenter/v2/queue_behind.py` (gitignored helper: cut → upload → queue behind the running job)
- `tools/gvhmr_run.py` writes each result as `.part`, then renames it, so the laptop can't copy a half-written file (compile check only; copied to the club PC)

### Results (15:12)
- First pair complete, on the laptop: Gensler 206, Bell 383 of 392 (the 9 out-of-memory shots are rerun by the final full run)
- Grossman 191 / 248 shots (started 05:31), no out-of-memory errors in this run; ~27 shots/h since 12:56. Gruber, Smith, Lo, Dryja and the held-out speakers still to do; `presenter-v2` ETA **~Dec 24–25**, depending on the other member's GPU use

### Problems & fixes
- **The laptop rebooted at 12:29 and its queue (`presenter_hmr_queue.py`) didn't come back**; noticed 15:11, restarted with `run.sh`. Nothing lost: the club PC runs on its own. After every reboot: `bash logs/gesture/presenter/v2/run.sh`
- SSH to the club PC timed out on some tries and worked on others (15:11–15:12): retry before assuming the VPN is down

## 2026-12-24: track G: club PC hung, then the account expired; long shots split for GVHMR

### Setup
- Question of the day: can the GVHMR run on the club PC go faster? Since the last entry (plan handoff 12-23): another user stopped our job on 12-22 16:12 (`sudo pkill`, ~31 h idle), restarted 12-23 22:57 with all remaining speakers queued; word timings finished; Guttag's shot videos deleted there

### Results
- Grossman 248 + Gruber 119 shots done and on the laptop (12-24 04:04; 366 of 367 with a result). Gruber: 3.5 s of work per video second; every other speaker in `hmr.log` together 6.1 (shared GPU is the likely reason). Static and moving shots cost the same, so the camera-motion step is not worth skipping
- **Left: Smith, Lo, Dryja, pokera, pokerb, pokerc, ≤ 322 min of video** (~19 h at 3.5, ~33 h at 6.1), minus what finished there after 04:04 (unknown)
- **Long shots are split:** `max_shot_s = 120` in `presenter_v2.toml`, `tools/presenter_split.py` (`s003` → `s003p00`, ...), after the 75 min selection, so the footage is the same; shots with a result stay whole. Real cut of the six speakers: 742 takes, 63 pieces from 16 shots, all lengths right; word timings carried over from the cache, no Whisper
- Tests: 6 new (`tests/test_presenter_split.py`), 22 presenter tests pass; full run 97 pass, 1 fails: `test_booster_deploy_copy_is_identical`. No GVHMR run on the pieces yet

### Problems & fixes
- **Club PC unreachable since ~05:55** (ping fine, every login hung); at 12:12 it answered **"Your account has expired; please contact your system administrator"**. No more login attempts; laptop queue stopped (it retried every 5 min). Not known: whether that is deliberate, whether our job still runs
- The hang may be ours, not proven: GVHMR (as remembered, code not checked) loads a whole shot into RAM; Smith has shots of 20 and 35 min (~25 / 43 GB of raw frames) and the PC had 11-26 GB free overnight. `gvhmr_queue.sh` checks for room only before each speaker
- `107_smith_L05_s003.mp4` held 12 of its 35 min (probably an interrupted ffmpeg) and counted as finished; the only bad one of 2,196 cut files. Cuts are now written under a temporary name first

### Takeaways
- Check the length of the longest input, not only the total, before queueing on a shared PC
- Faster GVHMR is possible (half precision, no flipped second keypoint pass, reuse our person boxes): guess 1.5-2x, untested

## 2026-12-24 (later): track G: first 4 `presenter-v2` speakers through the K1 pipeline; Boston's review → stuck arms, teleports, head tilt fixed (90 → 95% pass)

### Setup
- 12-22: `presenter_words.py` transcribes only the kept shots ± 10 s with beam 1 and spelled-out numbers (commit `79b4479`): all 58 lectures in ~5.5 h instead of an estimated 17+; lecture 25 shares 96.5% of its words with the pilot's transcript, onsets 10 ms apart (median)
- Zelenski, Gensler, Guttag, Gruber (all shots have GVHMR results; 855 takes, 301 min → 1,950 clips, 250 min): `bash logs/gesture/presenter/v2/build4.sh` (gitignored: `presenter_batch.py --speakers ... --stages qc`, detached, ~28 min with the search on). No combined training file on purpose
- 12 review videos in `build_v2/sidebyside/` (8 passing, 4 rejected): `presenter_sidebyside.py --set review --policy logs/sim2sim/rx07jnc3/policy.onnx` on the Intel GPU

### Results
| Speaker | Pass Gate 1 before | after the fixes | Minutes passing | of these facing the audience |
|---|---|---|---|---|
| Zelenski | 452 / 527 (86%) | 507 (96%) | 58 | 51 |
| Gensler | 463 / 493 (94%) | 476 (97%) | 75 | 75 |
| Guttag | 552 / 596 (93%) | 570 (96%) | 74 | 74 |
| Gruber | 281 / 334 (84%) | 301 (90%) | 30 | 20 |
| **All** | **1,748 / 1,950 (90%)** | **1,854 (95%)** | **238** | **221** |

- [you] watched the 12 videos (first build): gestures right in 11 of 12; #2 arm behind the back, #11 shoulder teleports, #1 looks down; board writing, laptop use, hands behind the back and lost steps noted. Counts and causes: plan, "Review of `presenter-v2` so far"
- **Stuck arms / teleports:** GMR starts each frame from the last one, so an arm that starts wrong stays wrong (error ~3 instead of ~0.6) until it pops free. `gmr_retarget.py --search` (spec `ik_search`) also solves such clips backward and from other starts and takes the best smooth path (`tools/ik_paths.py`; 302 clips searched). Severe arm-behind clips 76 → 0, clips with a joint step > 0.4 rad per frame 117 → 2
- **Fast arm swaps** (shoulder pitch and elbow yaw trading places) smoothed in the clean stage, 232 clips; hand moved ≤ 2.2 cm in the 24-clip trial
- **Head level:** speaker's usual pitch off (12-16° down → 0). **Turn check:** compares with the person's own turn (root-turn rejections 63 → 10). **Labels:** `build_v2/labels.json`: audience 1,787, board 117, turns 46
- 109 clips newly pass, 3 newly fail. The 12 videos again with the fixes: no falls, hands 0.8-2.0 cm (#2: 9.6 → 2.0)
- Tests: 9 new (`tests/test_presenter_fixes.py`); the only failure in the presenter / deploy tests is the known `test_booster_deploy_copy_is_identical`

### Problems & fixes
- `presenter_sidebyside.py` hung: W&B's API kept retrying the policy download → `--policy <onnx>`. The local copy is the same policy as the W&B one (only the batch shape in the ONNX differs; same output on 200 random inputs)
- `takes.json` only lists the last run's speakers → `presenter_words.py` finds the shots from `audio/` + the shot lists

### Takeaways
- A rejected clip can be the tool's fault: 56 of 60 joint-jump rejections happened while the person was still. Look at the person's motion before throwing clips away
- Not judged by eye yet: the videos after the fixes (only stills checked)

## Next
Current step: **next big goal = the presenter** (`notes/plans/presenter_plan.md`; chosen 2026-12-08), laptop + club PC over winter break. Suggested order: track C1–C3 (character, quick) → P1–P5 (presentation mode) → V1–V6 (vision on the webcam), with W3 (walk + gesture policy, trained in ∇Mimic: W2 passed its gate 2026-12-20) on the club PC; [you] the "How I was made" deck whenever it suits. Smaller open items: E2 round 2 analysis once rated, the listening plan (L4 merges with gaze), the motion-vocabulary items below. At the next robot time: `notes/plans/robot_session_plan.md`, barge-in B4, then the probe list in `notes/research/vision_walking_personality_2026-12.md` ("Check on the robot").

**0. Presenter (`plans/presenter_plan.md`)**
- **Step 9 has a detailed plan: `plans/presentation_plan.md` (2026-12-11).** Order: 9.0 setup → C3a probe baseline → C1 card + caching → P5 facts → P1 deck → P2 viewer → P3a script + rehearsal → P3b controller → C2 presenter body → P4 Q&A → exit runs; in parallel from week 1, **track G** (openly licensed lecture videos → shot filter → GVHMR → presenter library, gestures, stats) and **track S** (turn / walk clips → tracker trained to step while gesturing on the club PC → moves in the generator; handover fallback). [you] decisions D1–D11, fact-check P5, build the deck (P6)
- **Track G now, plan `plans/presenter_gestures_plan.md` (pilot + clean stage 2026-12-19; `presenter-v2` started 2026-12-20, log entries 12-19 to 12-21):**
  - [me] Score presenter clips on the club PC GPU (the laptop CPU run of v1 died): `y1r48dhc` vs ∇Mimic Arm B `rx07jnc3` on `presenter-v1` now, on `presenter-v2` train + heldout once built; if pivot clips fail, slower pivots
  - [you] watch the 12 videos again (`~/robotics/data/presenter/build_v2/sidebyside/`, old ones in `build_v2/before_fix_1224/sidebyside/`): #1 head level, #2 arm in front, #11 no teleport
  - [me] BEAT2 has the same stuck-arm bug (84 clips): set `ik_search = true` in its spec at the next rebuild (`gmr_retarget.py --search`, fixed the presenter clips 2026-12-24)
  - [me] first G3 stats on the 4 finished speakers (221 min facing the audience), rerun at 12
  - [me] 6 Hz low-pass on head + arms in the clean stage; video QC calibration (robust-z flags are batch-relative)
  - [me] Labels (G2b; `board` / `turns` / `audience` done 2026-12-24): laptop use, hands behind the back (needs `vitpose.pt` from the club PC or 2D pose on the laptop), self-adaptors (finger counting shows up as hand–hand contact, sleeves, face touching) out of the gesture library, kept for tracker training; `--no-jaw-gate` library build from `textgrid/` + `audio/`
  - Train on presenter clips (the tracker's range: #9's short reach, hands 6 cm, the rough pivot steps) **in ∇Mimic** (the training default since 12-20: no new mjlab GPU training): BEAT2 + `presenter-v2` (12 speakers, being built)
  - **`presenter-v2` stopped: no access to the club PC** (log 2026-12-24): [you] message its admin: the expired account, whether the job may go on (also stopped 12-22), and that it may have caused the 12-24 morning hang. Until then no `run.sh` / `presenter_hmr_queue.py`
  - [me] once the access is back (steps in the plan's Handoff): stop our old `gvhmr_queue.sh` runs there (their lists have the unsplit shots), delete the unsplit shot videos, restart the laptop queue; watch RAM on the first Smith pieces
  - [me] optional: speed up GVHMR (half precision, no flipped keypoint pass, reuse our person boxes), compared on finished shots first; a RAM check before each shot in `gvhmr_run.py`
  - [you] VPN + laptop on when GVHMR has finished, to copy the results back. Stuck on "Reconnecting" → Disconnect, Connect
  - [me] the final full `presenter_batch.py` run also reruns Bell's 9 out-of-memory shots (L03 s002–s011)
  - [me] held-out 15.S50 is only ~91 kept min (pokerb 11): fine for a test set; more 15.S50 lectures if it proves too small
  - [me] When `hmr.log` says "queue finished": `uv run python tools/presenter_batch.py --spec tools/datasets/presenter_v2.toml` over all speakers (segment → … → combine), QC report, then the ∇Mimic pilot on BEAT2 + `presenter-v2` (held out = the 15.S50 speakers)
  - [you] watch the picked courses when convenient (`logs/gesture/presenter/sheets/`, clips `logs/gesture/presenter/gemini/clips/<course>/`); a dropped speaker is just removed from the spec before the final batch run
  - [you] tell the club member about the 12-11 hang (if not done)
- **Step 9 progress (2026-12-19 evening entry):** 9.0, C3a, C1, P5 draft and the length round done. Next:
  - [you] **5-minute live chat** (`cd speech && uv run python -m speech.loop --hands-free`): natural, not clipped? stories still stories? (closes C1)
  - P5 closed 2026-12-21 ([you] read `talos_facts.md`: accurate). Keep it current at each milestone; deeper facts for Q&A = first task of P4
  - **P1–P3b done 2026-12-21/22** (log 12-22): [you] watch a talk with sound + ask it a real question (`uv run gesture live` + `cd speech && uv run --offline python -m speech.present.run deck/test --engine kokoro`); [you] **Cartesia is out of credit**: check the reset date or pay for a month (conversations + drafts use Kokoro until then)
  - **C2 presenter body built 2026-12-22** (`presentation_plan.md` C2 "Built"; talks need the ∇Mimic tracker `rx07jnc3`): style picked in 3 rating rounds; the 3-rater E6 waits for the presenter library + walking. **P4 Q&A built 2026-12-22** (plan, P4 "Built"); left: [you] E3, 10 spoken questions; in-character score for E4
  - [me] `presentation_plan.md` S3 still says "train in mjlab from `y1r48dhc`": rewrite for ∇Mimic and merge with W3
  - [me] check before B4: with `speaker_output = "booster_sdk"`, `Pipeline.run_turn` gets no output device (seen while building P3b, not verified)
  - [me] small persona fixes, then a judged probe: "can compare candidates' positions" (no internet), "who are you" stacking, after30 in-character 4.25–4.29; Cartesia voice speed in the card (check the API)
  - [you] P6 the deck (I draft an outline + notes from the log); C4 memory stays in the companion track (D7)
- [me] V1 frame source (webcam, 544×488 test frames), V2 YOLO-pose + ByteTrack, V3 gaze controller → head offsets (audience mode), V4 screen position, V5 hand raise + questioner, V6 `sim2sim` with held gaze offsets
- **W2 ∇Mimic (`plans/nablamimic_plan.md`, `nabla/README.md`): done 2026-12-20, both arms pass the gate** (log 2026-12-19 night: Arm B = our 122 inputs, hands 1.56 vs 3.82 cm, sim2sim with delay 194/194, `y1r48dhc`'s quality in ~7 min vs 169)
  - **Arm B ready for the robot** (2026-12-20: W&B `rx07jnc3`, `booster_deploy` checks + fake-robot rehearsals pass): `robot_session_plan.md` stage 9 at the next robot time.
  - [me] optional: a hand-to-hand gap (1–2 cm) in the K1 task's self-contact, if hands touching on clasped gestures is unwanted on the robot; Arm A deploy needs the live stream 0.2 s ahead + Trunk height / velocity (own plan); G1 Gate 0 run
  - [you] optional: report the NablaEngine 1.0.5 kinematics bug (3-children stride in `g1_engine/kinematics.py`) to its authors; I can draft the issue
- [me] W1 Walking-mode handover rehearsed on `scripts/fake_robot.py`

**1. Robot**
- **Next robot access = the session plan** (`plans/robot_session_plan.md`), stages 1-8: probe, install (re-run `tools/robot_install.sh`: the speech loop changed since 11-17), speech only, canned clip, dry run, gantry replay, gantry conversation, floor 5 + 10 min. Before leaving: Cartesia credit
- Then **barge-in B4** (`plans/barge_in_plan.md`): `bench/echo_probe.py` for each mic option (sound card, Booster `naec`, `naec` + Booster speaker, `raw` channels; PASS = you ≥ +5 dB over the robot's voice at 1 m), pick by settings in `config.robot.toml`, shadow conversation with the motors on, then switch on. Copy `runs/_echo_probe/` back and rehearse its `ir.wav` / `noise.wav` on the laptop
- Follow-ups from 2026-11-12: Step 6 arm sign check (gantry, `--dry-run`); film `ayana_0_9_9_t52-69` (the energetic clip) with a run log → `scripts/check_run.py` (ankle chatter, tracking, real vs reference size); mic at 1 m, motors on, own-speaker echo; `--audio` → card 0 by name (`plughw:CARD=Device,DEV=0`); SDK arms + head while Booster holds the legs; compute module (`free -h`)
- Ask the lead (details in `reference/deploy_audit.md`): mic cable (dropped out under motion); how the firmware applies ankle `kp`/`kd`, firmware version, real joint limits, Ctrl-C exit mode; milestone 1 change + the speech/LLM extension (then update `reference/proposal.md`); battery, Booster's Doubao assistant
- **IllinoisNet certificate renewal (JoinNow) before 2026-12-18** for the robot (`~/SecureW2_JoinNow.run`, run over `ssh -X` as `booster`, not root); credentials in `secrets/k1_access.md`

**2. Laptop + sim (now)**
- [me] `booster_deploy`'s copy of `shared_reference.py` differs in one comment (notes path), so `test_booster_deploy_copy_is_identical` fails: copy the file over
- **Motion vocabulary: `plans/motion_tokens_plan.md`**. Done 2026-11-14: V1, V2 (library v1 + labels), V3, V4 (gate, 92%), V5 (K=512 candidate), V6, V7 (laptop), E1 through `MotionStream`, words probe; **stage 2 closed 2026-11-15** (no rhythm beyond pose, words small). Next:
  - [you] Watch `logs/gesture/vocab/k512/grid_{0..4}.mp4` (each row one motion word: same kind of motion? count yes / no over the 30 rows) and `logs/gesture/vocab/neighbours/library_v0_seed0.mp4`
  - V8: presets rated worse than v0 on fit (E2); `activity_bias` dropped. Left: persona lists (now the main v1 test), foot-lock guard for slow stances (V4 second pass), reuse (38% over 39 min) only if ratings flag repeats
  - V4 check: 10-minute mixed-speaker replay in sim with pushes + 40 ms delay on v1 + gate (needs `live` to take the units file / gate)
  - **E2 round 1 done 2026-11-16: gate 1 not passed, v0 stays; plan revised** (`plans/motion_tokens_plan.md` top). Pre-round-2 measurements done 2026-11-17 (log that day, later): trunk-jump gate rule, persona Solomon + Miranda + Hailing, jitter is in the recordings, low-pass test version
  - [you] **E2 round 2: rate over Thanksgiving** https://claude.ai/artifact/B5qhZUheSjttyP25XRgYxi. Cut 2026-11-24 to **6 clips, one per speaker (c01, c03, c05, c07, c09, c11)** × real · v0 · v0 + smoother joins · the same + 6 Hz low-pass · v1 persona, about 20 min (the 12-clip page is kept as `logs/gesture/rating/e2r2/index_12clips.html`; all 60 videos stay published). Relatives rate one after another on the laptop, signed in as you, with "Next person" between them (each person = one named set in your ratings doc)
  - [me] **Analyze round 2** when you say so: (1) `ArtifactData` list collection `ratings` on that URL with `out_dir` → one doc per account, copy it to `logs/gesture/rating/e2r2/ratings_<date>.json`; (2) `uv run python tools/rating_summary.py logs/gesture/rating/e2r2/ratings_<date>.json logs/gesture/rating/e2r2/key.json`; (3) `uv run vocab rating-metrics --round logs/gesture/rating/e2r2 --ratings logs/gesture/rating/e2r2/ratings_<date>.json` (overwrites `metrics.json` there, adding the ratings). Both tools handle empty / half-done sets and 5 versions (tested 2026-11-24 on a synthetic file); only rated clips count. If another account also rated, run each doc separately or merge their `sessions`
  - [you] V9 veto pass: watch `logs/gesture/named/v1/{point_me,point_you,big,arms_up}.mp4` (numbered as `candidates.json`) and list the numbers to drop. Then [me]: variants into `named_gestures.json` for **v0** (their source clips must go into the robot's clip pack), styles by cluster
  - If round 2 prefers `v0_lp`: low-pass the robot's clip pack (`tools/clip_pack_lowpass.py`) and set `w_transition=2` + continuations in the live `GenCfg`; rebuild `_clusters_k512` with the new gate after the grid review
  - V7: foot-lock models without meshes (~20 MB instead of ~400) after checking grounding needs no mesh; the bench on the K1
  - Fold `uv run vocab` into `uv run gesture`; `live` loads the units file + mmap clip pack
- **Listening (`plans/listening_plan.md`), can start now (barge-in B3 done):** [me] L0 on the BEAT2 conversation takes (listening vs talking stats, onset window, 20 onset videos for you) → L1 → L2. [robot] L4 probe at the next session: DOA vs where you stand at 5 positions, motors on. [me] check Seamless Interaction's body format + license before L5
- From `reference/industry.md`: log K1 motor temperatures in the 10-minute runs (Disney's Olaf overheated); ask the lead whether head pitch / yaw could bypass the tracker; look for B-Human's RoboCup 2026 K1 code / team report; later: Gemini Robotics-ER for grounded `point_at` (step 7), SONIC's planner-over-tracker for mobility
- Barge-in: [you] watch the **body duck** in the MuJoCo window at the next test (arms go still while it might be interrupted): keep it, or off like the volume dip (`body_duck_gain = 1.0`). Optional: calm the model's "call 911" repeats when told something is "life or death" (prompt)
- Gesture: `plans/gesture_plan.md` step 5 (blind viewer test vs random + real mocap); EMAGE comparison optional (step 0, deferred)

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

**4. Speech loop on the laptop** (no robot; `plans/speech_plan.md`, numbers in `reference/speech_bench.md`). Steps 1–4 done (2026-11-08 → 2026-11-11): hands-free, streaming, response 1.8 s median. Step 5 (barge-in) done through B3 on the laptop (2026-12-08; B4 is on the robot). Left:
- Voice: less robotic (Groq Orpheus is fast but 100 req/day free; ElevenLabs / Cartesia free tiers; GPU Kokoro when the dGPU is back). < 1 s needs first audio ≤ ~0.15 s
- Watch: empty replies (retry logs `retried_empty` in reply.json; seen with qwen; the LLM is Claude Haiku 5.5 since 2026-11-13), short replies waiting 0.8 s under the strict end-of-turn rule
- Orpheus free tier (10/min, 100/day) runs out in fast chats; when it matters: Groq Dev tier or Cartesia, and keep one voice per reply (no mid-reply switch to Kokoro)
- Personality / system prompt; step 6 tool calls; Pipecat spike (optional)

**5. Cleanup**
- GitHub: [you] check `bmcox2@illinois.edu` is listed + verified under Settings → Emails, then see whether the old commits appear on the profile graph within ~24 h (GitHub doesn't promise past fork commits; if not, ask Support to recalculate). Pin the repo on the profile. Keep the README's Status table and Highlights current at each milestone
- `~/projects/booster_deploy`: 3 lines still name old note paths (`notes/onboard_plan.md` in `tasks/gesture_tracking/shared_reference.py` and `gesture_live.py` → `notes/archive/onboard_plan.md`; `docs/k1_gesture_deploy.md` → `notes/plans/robot_session_plan.md`)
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
