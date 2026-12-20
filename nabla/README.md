# booster-nabla: the K1 gesture tracker in ∇Mimic / ∇PO

The K1 motion-tracking task for [∇PO](https://github.com/sailab-ai/NablaPO) (∇Mimic's policy library: training from
exact simulator gradients on NablaEngine), so the K1 can be trained on our BEAT2 data and compared with our mjlab PPO
tracker `y1r48dhc`. Plan, phases and the decision rule: `notes/plans/nablamimic_plan.md`.

It is a separate Python project (Python 3.12, JAX, ∇PO 0.1.0), like `speech/`. ∇PO finds the task through an entry
point (`[task] family = "k1track"`), so ∇PO itself stays unmodified.

## What's here
- `src/booster_nabla/k1track/`: the task. `model.py` (the exported K1: our task's gains, action scale, home pose),
  `motion.py` (reference loader, body poses by MJX), `env.py` (∇PO's tracking env with K1 bodies, Trunk anchor, sizes
  from 22 joints, observation variants), `task.py`, `config.py`.
- `configs/k1_native.toml` (arm A: ∇Mimic's own input) and `configs/k1_obs122.toml` (arm B: our 122 inputs). Both
  inherit ∇Mimic's current LAFAN1 recipe and change only the task: the K1, our data, absolute actions (no residual
  actions), the forest engine, evaluation on heldout-val (`configs/eval/k1_heldout_val.toml`).
- `tests/`: CPU checks (no GPU needed).

## Inputs (made in the main repo)
```
uv run python tools/nabla/export_k1.py --out ~/robotics/data/nabla/k1 --check
uv run python tools/nabla/export_motions.py ~/robotics/data/beat2_full_torso/combined/beat2-full-torso-train-ab.npz \
    --model ~/robotics/data/nabla/k1 --out ~/robotics/data/nabla/motions/train-ab.npz      # also heldout-val, val
```
`export_k1.py` writes the K1 of `Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation` from mjlab's own config:
actuators in joint order, every contact pair explicit with MuJoCo's mixed parameters, the hand-end balls fused into
the hands (with their mass) and kept as sites. `--check` compares it with mjlab's model: dynamics agree to ~1e-6.

## Tests (laptop, CPU)
```
cd ~/projects/nabla && uv venv --python 3.12 .venv-cpu && VIRTUAL_ENV=$PWD/.venv-cpu uv pip install "nablapo[jax]==0.1.0" pytest
VIRTUAL_ENV=$PWD/.venv-cpu uv pip install -e ~/projects/booster-mjlab/nabla
cd ~/projects/booster-mjlab/nabla && ~/projects/nabla/.venv-cpu/bin/python -m pytest tests -q -p no:warnings   # ~3 min
```

## Training on the club PC
The ∇Mimic environment is `~/bmcox2/nabla/NablaMimic/.venv` (installed 2026-12-11). Copy the inputs and this project,
then install it there:
```
rsync -a ~/robotics/data/nabla/ booster@10.193.169.55:~/bmcox2/nabla/data/
rsync -a --exclude __pycache__ --exclude '*.egg-info' ~/projects/booster-mjlab/nabla/ booster@10.193.169.55:~/bmcox2/nabla/booster_nabla/
ssh booster@10.193.169.55 '~/bmcox2/nabla/NablaMimic/.venv/bin/pip install -e ~/bmcox2/nabla/booster_nabla'
```
Run from `configs/` (the eval protocol path is relative), in tmux, with the GPU free (`nvidia-smi`):
```
source ~/bmcox2/nabla/NablaMimic/.venv/bin/activate
export PATH=/usr/local/cuda-12.8/bin:$PATH XLA_PYTHON_CLIENT_PREALLOCATE=false
export K1_NABLA_MODEL=~/bmcox2/nabla/data/k1 K1_NABLA_EVAL=~/bmcox2/nabla/data/motions/heldout-val.npz
export K1_NABLA_TRAIN=~/bmcox2/nabla/data/motions/train-ab.npz
cd ~/bmcox2/nabla/booster_nabla/configs
# pilot: ~215 clips spread over the speakers, small batch
nablapo-train k1_native.toml --out ~/bmcox2/nabla/runs/k1_native_pilot \
    --set task.clip_every=50 learner.num_envs=256 learner.window.remat=true run.updates=600 eval.every=300 \
    run.ckpt_every=100000
```
All overrides go after one `--set`. 16 GB: `learner.num_envs` well below ∇Mimic's 2048 (their recipe used ~40 GB),
`learner.window.remat=true`. GPU memory is in `log.jsonl` (`gpu_mem_gb`, updates 10, 30, then every 100; there is no
`run.mem_log` in 0.1.0). The full training set is 5.2 M frames; its reference tables take ~6 GB of GPU memory.
A checkpoint is 33 MB (actor) / 155 MB (full); the club PC's disk is nearly full, so keep `ckpt_every` sparse.

**Full train-ab run on 16 GB** (2026-12-19, `~/bmcox2/nabla/tools/full_a.sh` on the club PC, tmux `nabla_full`):
```
export XLA_PYTHON_CLIENT_ALLOCATOR=platform   # JAX returns freed memory: the engine needs ~5 GB free at its first backward
nablapo-train k1_native.toml --out ~/bmcox2/nabla/runs/full_native_1219 --set run.seed=0 learner.num_envs=256 \
    learner.window.remat=true run.updates=100000 run.hours=2.0 eval.every=1000 run.ckpt_every=1000 \
    run.full_ckpt_every=5000 task.ref_body_dtype=float16
```
Memory: NablaEngine reserves ~1.8 GB at its first forward and ~5.1 GB at its first backward (per-thread scratch
for the whole GPU, the same at 64 or 256 worlds; fewer envs don't help). The rest is JAX: train-ab's reference tables
(5.0 GB in float32; 3.1 GB with `task.ref_body_dtype=float16`, the body tables halved; no `goal_feat` table: the
goal features are computed from `ref_qpos` / `ref_qvel`) plus the training buffers. JAX's default pool grows to 75% of
the GPU and keeps it, so the engine's reservation failed (`k_adjoint launch: out of memory`) until the platform
allocator; float32 tables still didn't fit. Peak with both: 14.6 GB of 16.3, 0.41–0.47 s per update.

**Body kinematics come from MJX (`task.kinematics = "mjx"`, the default).** NablaEngine 1.0.5's own kinematics
outputs (`EnginePhysics(kinematics=True)`, what ∇PO's tracking task uses) read at most 3 children per body with a
stride of 3 (`g1_engine/kinematics.py`, `kin_children`), but the forest engine lays its child table out as wide as the
model needs (5 for the K1's Trunk). The values look right, the gradients of every body term are wrong (and NaN in a
third of worlds over 4 steps): the first pilot (2026-12-19) got worse from update 0 and thrashed. The engine's
qpos / qvel step and its VJP are exact on the K1 (NablaEngine `robot_check.py grad64`: median relative error 1e-6).

`tools/grad_e2e.py CONFIG [--set ...]`: d(rewards over H steps)/d(actions) against central differences, per term,
through the whole env (engine + rewards). Run it after any change to the model or the env, with the G1 as control:
```
python tools/grad_e2e.py k1_native.toml --set task.clip_every=50                     # from configs/
python tools/grad_e2e.py configs/lafan1_tracking.toml --set task.engine=forest        # from NablaMimic/
```
Healthy: H = 1 sign agreement 1.00 and relative error ~1e-4; H = 4 about 0.95; every term's correlation near 1.

## What the K1 task adds to ∇PO's tracking env (as `y1r48dhc` trains; all on by default, `[task]` in the config)
| Option | Default | What |
|---|---|---|
| `torque_speed` | `"on"` | torque-speed limits from `k1_constants.py` (`MotorCurve.unitree`; the head's knee is softened to 0.01 below its top speed) |
| `push`, `push_interval`, `push_lin`, `push_ang` | on, 1.5–4 s, (0.14, 0.14, 0.1) m/s, (0.26, 0.26, 0.39) rad/s | velocity kicks added to the Trunk, like mjlab's `push_robot` |
| `pd_gains`, `pd_gain_range` | on, 0.8–1.2 | per-joint kp and kd scales per episode, folded into the servo target (the engine refuses per-world gains together with torque-speed limits) |
| `inertia`, `inertia_alpha`, `inertia_t_trunk`, `inertia_t_limbs` | on, 0.05, 0.05 m, 0.025 m | mjlab's `pseudo_inertia`: every body's mass × e^{2α} and inertia, centre of mass + t |
| `delay`, `delay_lag`, `delay_hold` | on, 2–8 substeps, 0.3 | command delay per 5 ms substep, resampled each substep unless held, as mjlab's actuator delay |
| `ref_body_dtype` | `"float32"` | `float16` halves the body tables (the full run uses it) |
| `kinematics` | `"mjx"` | see above |

Delay and gain scaling make the engine run one substep per call (4 calls per control step); the gradient check
(`tools/grad_e2e.py`) with everything on: H = 1 sign agreement 1.00, correlation 0.999; H = 4 0.95 / 0.905. Plus the
hand-end balls as tracked points (`model.POINTS`) and friction 0.75–1.25 / encoder bias ±0.015 in `[task.dr]`.
∇PO's evaluator (`eval_mode`) switches all of them off; the physics build stays the same (one engine per process).

The full run with all of it: `~/bmcox2/nabla/tools/full_a.sh` → `runs/full_native_dr_1219` (2026-12-19, 1.3 h cap):
the command above with `run.hours=1.3` (the features are defaults), peak 15.0 GB of 16.3, ~0.45 s per update.

## Into our tools (main repo, plan phase 5)
- `uv run eval-tracking --task Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation --nabla-policy <run>/ckpt/actor_NNNNNN.npz --motion-file <combined.npz>`:
  the actor (light checkpoint = EMA weights, or a release directory) in mjlab with our referee; the observation
  (10 history rows, 10 reference frames ahead) is rebuilt by `src/booster_mjlab/nabla/mjlab_obs.py`.
- `uv run python tools/nabla/to_onnx.py <run>/ckpt/actor_NNNNNN.npz` → `logs/nabla/<run>_<ckpt>/policy.onnx` for
  `booster_mjlab.deploy.TrackingPolicy` (one input = [history, goal]; setpoint clip in the metadata), plus the release
  files. The robot-side observation is `src/booster_mjlab/deploy/nabla_observation.py`; `tests/test_nabla.py` checks
  it against the eval adapter and the ONNX against the torch actor.
- `uv run python tools/nabla/wandb_upload.py <local run copy> --onnx-dir <to_onnx output> --name "MM-DD nabla-k1-..." --eval ... --sim2sim ...`:
  the run on W&B (project `mjlab`; curves, our referee's results, policy files). ONNX files have a fixed batch of 1
  (`booster_deploy`'s runner freezes on dynamic output shapes). Arm B (`obs122`) exports in `y1r48dhc`'s exact
  input layout and runs in `booster_deploy` / `sim2sim` unchanged.
- Not yet: `sim2sim` with Arm A's observation (needs the reference's Trunk height and velocity, which the live gesture
  stream doesn't carry today).
