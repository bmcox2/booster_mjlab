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
    --set task.clip_every=50 learner.num_envs=256 learner.window.remat=true run.updates=2000 run.mem_log=true
```
16 GB: `learner.num_envs` well below ∇Mimic's 2048 (their recipe used ~40 GB), `learner.window.remat=true`. The full
training set is 5.2 M frames; its reference tables take ~6 GB of GPU memory, so check `run.mem_log` in the pilot before
the full run.

## Not done yet (see the plan)
- Torque-speed limits (our tracker trains with them; NablaEngine has `actuators.TorqueSpeed`, ∇PO doesn't pass it yet).
- Our randomization terms ∇PO's tracking env lacks: pushes, PD-gain scale, command delay.
- The hand-end points as tracked points (tracked now: the hand links, whose origin is the elbow-yaw joint).
- Export to our `policy.onnx` format and `eval-tracking --policy-onnx` (plan Phase 5).
