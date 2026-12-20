# ∇Mimic on the K1: train on our BEAT2 data, compare against `y1r48dhc`

Written 2026-12-11. **Status (2026-12-19):**
- **Phase 3 pilots work** (club PC, 216 clips = `clip_every=50`, 256 envs, remat, 600 updates ≈ 5 min at 0.42 s/update, GPU shared with another user's 4 GB job): Arm A `runs/pilot_native_mjx` passes **194/194 heldout-val clips in ∇PO's evaluator** (normalized return 0.968 at update 300, 0.977 at 600; that evaluator has no pushes / delay / DR and no hand cm, so it doesn't decide anything). Arm B `runs/pilot_obs122_mjx`: see the log.
- **Why the first pilot diverged:** NablaEngine 1.0.5's kinematics outputs (what ∇PO's tracking env takes body poses from) read at most 3 children per body with a stride of 3; the forest engine stores the K1's child table 5 wide (Trunk: head, 2 arms, 2 hips), so every body term's gradient was wrong. Found with `nabla/tools/grad_e2e.py` (rewards' gradient vs finite differences: G1 exact, K1 body terms uncorrelated, NaN over 4 steps); the engine's qpos / qvel gradients were exact (`robot_check.py grad64`). Fix: `task.kinematics = "mjx"` (default; engine kinematics refused for > 3 children). Not the cause (tested): absolute vs residual actions, 256 envs (G1 learns at 256 on both engines).
- **Phase 0:** G1 LAFAN1 at 256 envs learns (0.36 → 0.56 in 300 updates, 0.24 s/update); the full Gate 0 run (≥ 0.85) is still to do.
- **First full train-ab run of Arm A (no randomization beyond friction / encoder bias)**, `runs/full_native_1219`: 194/194 heldout-val in ∇PO's evaluator at update 1000 (~7 min), return 0.991; stopped at update 2250 once it had shown the full set fits and learns. Fitting 16 GB needed JAX's platform allocator, float16 body tables and goal features computed on the fly (`nabla/README.md`, "Full train-ab run").
- **Everything `y1r48dhc` trains with is now in the K1 task** (torque-speed limits, pushes, PD-gain scale, pseudo-inertia, command delay, hand-end points; `nabla/README.md` table), gradient check healthy with all of it on. **Full run with all of it running** (`runs/full_native_dr_1219`, started 20:50, 1.3 h cap): reward 0.94 by update 1150, ∇PO eval 194/194 (0.988) at update 1000 = 7.4 min.
- **Phase 5 built (laptop):** `eval-tracking --nabla-policy` (∇PO actor + observation rebuilt from mjlab state; self-contact share added for every policy), `tools/nabla/to_onnx.py` (ONNX for `TrackingPolicy`, checked against the torch actor and nablapo's NumPy loader), `deploy/nabla_observation.py` + `tests/test_nabla.py`. Smoke test on the laptop CPU, 2 short heldout-val clips × 2 rollouts, update-1000 actor vs `y1r48dhc`: both no falls; hands 1.0–1.7 vs 2.8–2.9 cm, arm joints 1.2 vs 3.3°, but legs 3.3–4.6 vs 2.2–3.0° and floor drift 8.5–10.7 vs 3.6–5.6 cm (two clips decide nothing).
- **Phase 6 done (2026-12-20, log 2026-12-19 night): both arms pass the gate.** heldout-val 193/194 for all three; hands Arm A 0.97 / **Arm B 1.56** / `y1r48dhc` 3.82 cm; val:v1 470 / 470 / 467; pushes equal; sim2sim from standing with 20 / 40 ms delay + pushes: Arm B 194/194 (hands 1.05 cm) vs `y1r48dhc` 194/194 (3.0 cm); self-contact = hand balls touching on hands-clasped clips (video). `y1r48dhc`'s final quality reached in ~7 min vs its 169 min. Boston confirmed (2026-12-20): ∇Mimic = training engine, Arm B = tracker candidate. **Arm B on W&B (`rx07jnc3`, Arm A `46z8liev`); `booster_deploy` checks and fake-robot rehearsals pass** (clip + live replay, 2–3× tighter joints, no falls; ONNX exported with fixed shapes because of a `booster_deploy` runner bug); robot: `robot_session_plan.md` stage 9

**Status (2026-12-11, end of day):**
- **Phase 0 half done:** on the club PC, `~/bmcox2/nabla/{NablaMimic,NablaPO,NablaEngine}` cloned, environment installed (`NablaMimic/.venv`, 6.1 GB, nablapo 0.1.0, + `huggingface_hub`), LAFAN1 G1 downloaded and checksummed, run script `~/bmcox2/nabla/run_g1_lafan1.sh [ENVS] [UPDATES] [REMAT]` (CUDA 12.8 nvcc on PATH; refuses to start while another job holds the GPU). Not run yet: another club member's jobs held 9.2 GB of the GPU, then the PC stopped answering SSH.
- **Phases 1–2 built on the laptop (no fork of ∇PO needed):** `tools/nabla/export_k1.py` (the K1 from mjlab's config: actuators in joint order, 235 explicit contact pairs with MuJoCo's mixed parameters, hand-end balls fused with their mass; `--check`: dynamics agree with mjlab's model to ~1e-6; NablaEngine's forest engine accepts it, the tree engine is G1-only), `tools/nabla/export_motions.py` (train-ab / val / heldout-val → `~/robotics/data/nabla/motions/`, exact to rounding), and the task package `nabla/` (∇PO entry point `k1track`, configs `k1_native` / `k1_obs122`, CPU tests pass: reference = env kinematics, obs122 = 122 inputs, 0.5 s hold). **Next:** copy to the club PC and run the pilot (`nabla/README.md`), then the G1 check when the GPU is free.
- Laptop copies: `~/projects/nabla/` (∇PO / NablaEngine source at v0.1.0 / v1.0.5, CPU venv `.venv-cpu`).

## Context
Our deployable tracker `y1r48dhc` (mjlab PPO, task `Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation`, 122 inputs) was trained on `beat2-full-torso-train-ab:v0` (10,776 clips, 28.8 h). It took 6,000 iterations at 4,096 envs on the club PC's RTX 5070 Ti, about 1.3 h. It passes 193/194 heldout-val clips with 3.82 cm hand error, and it ran 4 times on the real K1 without a fall.

∇Mimic (SAI Lab, arXiv 2610.41654) learns tracking from exact simulator gradients. Its authors report matching 6 h of PPO in about 1.5 min on the G1. If it holds up on the K1 it becomes the training engine for the walk-and-gesture policy (presenter plan, track W, step W2), where fast iterations matter for reward design.

This plan answers two questions with numbers:
1. **Better?** Is the tracking at least as good when judged by our own tests?
2. **More efficient?** Does it reach `y1r48dhc`'s quality in much less time on the same GPU?

Choices made: runs happen on the club PC with ∇Mimic shrunk to fit 16 GB. There are two input variants:
- **Arm A:** ∇Mimic's own inputs (10 past frames plus 10 future reference frames). This is done first.
- **Arm B:** our exact 122 inputs, so a winner drops straight into `booster_deploy`.

## Rules that make the comparison fair
- **Same data:** `train-ab:v0` for training; `heldout-val:v0` (main) and `val:v1` for scoring; the test sets stay untouched.
- **Same referee:** our `eval-tracking` (mjlab, randomized physics, 50 rollouts per clip) and `sim2sim` (plain MuJoCo, robot-style loop). ∇Mimic's own score is logged too, but it doesn't decide anything.
- **Same robot model:**
  - the real K1 PD gains from `k1_constants.py`, not ∇Mimic's gains-from-armature formula. That formula would give the arms kp ≈ 4 where the real robot uses 20, and `sim2sim` refuses a policy whose gains don't match;
  - the same default pose and action scales;
  - the same torque-speed limits.
- **Same randomization as `y1r48dhc`** (`src/booster_mjlab/tasks/tracking/tracking_env_cfg.py:39-87`):
  - friction;
  - PD gain scale 0.8–1.2;
  - pushes;
  - encoder bias;
  - center-of-mass / mass offsets;
  - command delay of 10–40 ms;
  - observation noise.

  ∇Mimic's LAFAN1 recipe leaves pushes, gain scaling and delay off. Our robot needs them, so they go on. Its G1 randomization code and the joystick demo already implement them.
- **Same GPU:** RTX 5070 Ti. PPO's training curve comes from `y1r48dhc`'s own saved checkpoints, so PPO is not retrained.

## Phase 0: install and reproduce on the club PC (about 1 day)
1. On the club PC, check the basics: `df -h` (the disk is nearly full), `nvidia-smi`, and `nvcc --version`. The Blackwell card needs nvcc ≥ 12.8; install a user-local CUDA toolkit if the system one is older.
2. Clone NablaMimic, NablaPO and NablaEngine to `~/bmcox2/nabla/`. Run `bash scripts/setup_env.sh` (Python 3.12, its own venv, separate from mjlab).
3. Reproduce G1 LAFAN1 with the memory knobs:
   - `learner.num_envs` 2048 → 512 (try 1024);
   - `remat = true`, `bf16_matmuls`;
   - `XLA_PYTHON_CLIENT_PREALLOCATE=false`, `run.mem_log = true`.

   Run it in tmux and log return against wall-clock minutes.
- **Gate 0:** return ≥ 0.85 within about 1 h on the 5070 Ti. The paper got 0.866 in 4–5 min on a 96 GB card. If we can't get close even with long runs, stop and record why; a shrunk ∇Mimic isn't worth porting.

## Phase 1: the K1 in NablaEngine (1–2 days)
1. Export the robot with NablaEngine's `scripts/robots/export_robot.py --mjcf src/booster_mjlab/robots/booster_k1/xmls/k1.xml`:
   - foot geoms `left/right_foot_collision` (convex meshes on a plane, which is supported);
   - COM body `Trunk`;
   - 4 substeps of 5 ms;
   - the K1 has 25 bodies and 22 hinges, well under the limit of 63.

   Then run `scripts/robots/robot_check.py` (gradient checks).
2. Engine choice: the K1 needs torque-speed limits and clamped controls, which only the **forest** engine supports. If its speed is poor, fall back to the tree engine without torque-speed limits and note the gap.
3. **Fidelity check:**
   - Drive the same open-loop control sequence in NablaEngine and in plain MuJoCo, and compare joint and trunk trajectories over 2 s.
   - Run `y1r48dhc` (its 122 inputs built from NablaEngine state) on about 20 heldout-val clips. It should still track; if it falls there, the engine disagrees with MuJoCo and every later result is suspect.
- **Self-collision:** `--feet-only` drops contacts between the arms and the body, but `y1r48dhc` was trained with a −10 self-collision penalty. Add a self-collision count to our eval (step 5.2) so an arm-through-torso policy is caught.

## Phase 2: a K1 task in a NablaPO fork (2–4 days)
Fork NablaPO into a local branch `k1`, pinned to the version NablaMimic locks (0.1.0). Push it only if you want it public later; Apache-2.0 allows that. The G1 is hard-coded in a few places, so a new package `src/nablapo/tasks/k1/` mirrors `tasks/g1/` and `tasks/tracking/`:
- **`model.py`:**
  - K1 MJCF path;
  - `Q0` = `k1_constants.py:43-58`;
  - kp / kd / effort / armature tables from `k1_constants.py:195-308`, with the arm override from `env_cfgs.py:37`;
  - action scale `0.25·effort/kp`, arms 0.35 (`env_cfgs.py:37-41`);
  - mirror maps on `Left_` / `Right_`.
- **`robot.py`:** foot geoms, contact pairs, torque-speed limits from `torque_speed.py`.
- **Tracking env:**
  - derive `PROPRIO_DIM` / `GOAL_FRAME_DIM` from `nu` instead of the G1 literals (93 / 68);
  - `ANCHOR = "Trunk"`;
  - `BODIES` = Trunk, L/R Hip_Roll, Shank, Ankle_Cross, foot_link, Arm_1, Arm_3, hand_end_ball. These are the K1 counterparts of the G1's 14 bodies; the K1 has no waist, so the Trunk stands in for both pelvis and torso.
- **Loader for our `.npz`** (no CSV round trip): read `joint_pos`, `joint_vel`, the Trunk pose from `body_pos_w` / `body_quat_w` (wxyz → their convention), plus the needed bodies. The data is already 50 Hz and already grounded by `ground_clip.py`, so skip their resample and floor-align. Clip boundaries come from `clip_lengths`.
  - **Memory:** the full file is 7.7 GB. Keep only those ~12 bodies, in float16, so the library fits alongside training (about 2 GB). If it still doesn't fit, keep the library in host memory and copy batches over.
- **Randomization config** matching the fairness rules (their `tasks/g1/dr.py` terms plus action delay). Reward terms and weights are ∇Mimic's defaults, which are already close to ours (body pos / ori / vel σ match). Add `foot_pos` (w 2.0, σ 0.1) and self-collision only if the pilot shows foot drift or arm penetration.
- **Arm A (native inputs):**
  - history of 10 frames of joints, joint velocities, gyro, gravity and last action;
  - goal of 10 future reference frames plus the anchor orientation;
  - their encoder-decoder network, residual actions off. Residual actions use the next reference frame as the origin, which the live stream can't guarantee; absolute actions around `Q0` match `y1r48dhc`.
- **Arm B (our 122 inputs):** exactly `src/booster_mjlab/deploy/observation.py:59-106`.
  - goal = reference joints + joint velocities (44) + anchor orientation (6);
  - proprioception = gyro, joints, joint velocities, last action, gravity (72);
  - history 1, no look-ahead.

## Phase 3: pilot (about 1 day)
Train both arms on a small set (about 200 train clips across speakers) to shake out bugs: falls at reset, sign or quaternion mistakes, memory. Watch return and alive fraction. Use `run.mem_log` to settle `num_envs` for the full run.

## Phase 4: full training on `train-ab:v0`
1. Arm A, then Arm B, in tmux on the club PC, with a wall-clock cap of 2 h each (`y1r48dhc` took about 1.3 h).
2. Save a checkpoint every 10 minutes, with wall time in its name or metadata.
3. Log to W&B in the team entity as `MM-DD nabla-k1-native` / `nabla-k1-obs122`, tagged `nablamimic`, `tracking`, `beat2`.

## Phase 5: bring the policies into our tools ([me], in this repo)
1. **`tools/nabla_to_onnx.py`:**
   - converts ∇Mimic's `actor.npz` + `policy_spec.json` into a torch module, then into `policy.onnx`;
   - bakes their input scalings in, so the input is our raw vector;
   - attaches our metadata with `rl/exporter_utils.attach_metadata_to_onnx`, or copies it from `y1r48dhc`'s ONNX for Arm B. Required fields are listed in `deploy/policy.py:33-59`.
   - Arm A sets `observation_history_length` and new `observation_names` / dims for the look-ahead block.
2. **`eval-tracking`:** add `--policy-onnx` (onnxruntime with a batch dimension, or the torch module on the GPU) in place of `runner.get_inference_policy` (`scripts/eval_tracking.py:338-347`). Add a self-collision count per clip.
   - For Arm A, an observation adapter builds history from env sensors and reads the 10 future frames from `MultiMotionCommand`'s clip data. Clips are known ahead in eval.
3. **`sim2sim` and deploy:** a `NablaObservation` builder in `src/booster_mjlab/deploy/`. It reuses `ObservationHistory` and `Reference` (look-ahead = the next 10 reference frames). Test it against the adapter in `tests/test_deploy.py`, the way the 122-input builder is checked against mjlab today. Arm B needs nothing new.

## Phase 6: compare and decide
1. **Quality:** `eval-tracking` on heldout-val and val:v1 for `y1r48dhc`, Arm A and Arm B, then `tools/eval_summary.py`. Also:
   - `--push`;
   - `sim2sim` on heldout-val clips with `--obs-delay-steps 1` and `2` and `--push`.
2. **Efficiency curve:** evaluate `y1r48dhc`'s W&B checkpoints (every 500 iterations, wall time from the run's `_runtime`) and the ∇Mimic 10-minute checkpoints on heldout-val. Plot clips passing and hand cm against minutes on the 5070 Ti.
3. **Decision gate**, written up in `notes/log.md`:
   - **Better** = heldout-val ≥ 193/194 and hands ≤ 3.82 cm, val:v1 ≥ 468/472, no worse under pushes, `sim2sim` with delay has no falls, and no new self-collisions.
   - **More efficient** = reaches `y1r48dhc`'s final heldout-val level in ≤ half its wall time (≤ about 40 min).
   - **Both arms win** → ∇Mimic becomes the training engine. The Arm B policy is a drop-in tracker candidate for the next robot session (gantry first).
   - **Only Arm A wins** → ∇Mimic still becomes the engine. Deploying Arm A means about 0.2 s of look-ahead in the 50 Hz stream plus the new observation in `booster_deploy`; that becomes its own plan.
   - **Efficient but not better** → use ∇Mimic for fast reward experiments in W3, with the final run still on mjlab PPO.
   - **Neither** → stay on mjlab PPO (W3 starts from `2wagxxko`) and record why.

## Files
- **New outside the repo:**
  - on the club PC: `~/bmcox2/nabla/{NablaMimic,NablaPO@k1,NablaEngine}`;
  - on the laptop: a copy of the NablaPO `k1` branch for editing.
- **New in the repo:**
  - `notes/plans/nablamimic_plan.md` (this plan; `presenter_plan.md` W2 points to it);
  - `tools/nabla_to_onnx.py`;
  - `src/booster_mjlab/deploy/nabla_observation.py`;
  - a small exporter for the training library, if the loader reads a pre-sliced float16 `.npz` instead of the 7.7 GB file.
- **Changed:** `src/booster_mjlab/scripts/eval_tracking.py` (`--policy-onnx`, Arm A adapter, self-collision count), `src/booster_mjlab/scripts/sim2sim.py` (history / look-ahead observation), `tests/test_deploy.py`.
- **Reused:**
  - `deploy/observation.py`, `deploy/policy.py`, `ObservationHistory`, `Reference`;
  - `rl/exporter_utils.attach_metadata_to_onnx`, `tools/eval_summary.py`;
  - `k1_constants.py` tables;
  - `MultiMotionCommand` clip data.
- **Untouched:** mjlab (pinned), `booster_deploy` (until a winner exists).

## Verification
- Phase 0: G1 return-vs-minutes curve on the 5070 Ti.
- Phase 1: `robot_check.py` passes; open-loop trajectories match MuJoCo; `y1r48dhc` tracks inside NablaEngine.
- Phase 5:
  - `uv run --with pytest pytest tests/ -q` passes, including the new observation-builder test;
  - `eval-tracking --policy-onnx` run on `y1r48dhc`'s own `policy.onnx` reproduces its `.pt` results (193/194, 3.82 cm). This proves the ONNX path is a neutral referee before ∇Mimic policies go through it.
- Phase 6: the comparison table and curve in `notes/log.md`, the decision in `presenter_plan.md` W2 and the roadmap.

## Rough time
About 1.5–2 weeks of sessions over break, mostly Phases 1–2 and 5. ∇Mimic training itself is hours. **[you]:**
- club PC access and a check-in at each gate;
- a look at side-by-side `sim2sim` videos before the decision.
