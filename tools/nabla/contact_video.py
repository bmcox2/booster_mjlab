"""One clip in eval-tracking's env, side by side: reference | ∇PO policy | mjlab policy, with self-contacts named.

eval-tracking counts the share of steps with a robot-robot contact (the task's ``self_collision`` sensor: Trunk subtree
against itself, any contact). This shows what touches what: each panel lists the colliding geom pairs (plain MuJoCo
collision on the same model), the panel border turns red on contact, and the reference panel says whether the
reference motion itself makes the same contact. One robot per policy, frame 0 to the clip's end, the eval's randomized
physics (same seed for both).

    uv run python tools/nabla/contact_video.py --clip ayana_0_12_12_t35-49 \\
        --motion-file ~/robotics/data/beat2_full_torso/combined/beat2-full-torso-heldout-val.npz \\
        --nabla-policy ~/robotics/data/nabla/runs/full_native_dr_1219/ckpt/actor_010676.npz \\
        --checkpoint-file logs/rsl_rl/k1_tracking/wandb_checkpoints/y1r48dhc/model_5999.pt --device cpu
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

import booster_mjlab.tasks  # noqa: F401  (task registry before anything else from booster_mjlab)
import mediapy
import mujoco
from mjlab.envs import ManagerBasedRlEnv
from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
from mjlab.tasks.registry import load_env_cfg, load_rl_cfg, load_runner_cls

from booster_mjlab.nabla.mjlab_obs import NablaMjlabPolicy
from booster_mjlab.nabla.policy import NablaActor, load_actor
from booster_mjlab.tasks.tracking.multi_motion_command import read_clip_table

TASK = "Mjlab-Tracking-Flat-Booster-K1-No-State-Estimation"
W, H = 480, 540


def rollout(args, kind: str):
    """(sim qpos per step, reference qpos per step, sensor contact count per step, MjModel, label)."""
    names, lengths = read_clip_table(args.motion_file)
    clip = names.index(args.clip)
    cfg = load_env_cfg(TASK, play=True)
    cfg.scene.num_envs = 1
    cfg.seed = args.seed
    cfg.commands["motion"].motion_file = args.motion_file
    dt = cfg.sim.mujoco.timestep * cfg.decimation
    cfg.episode_length_s = float(lengths[clip]) * dt + 1.0
    agent = load_rl_cfg(TASK)
    torch.manual_seed(args.seed)
    env = RslRlVecEnvWrapper(ManagerBasedRlEnv(cfg=cfg, device=args.device), clip_actions=agent.clip_actions)
    base = env.unwrapped
    cmd = base.command_manager.get_term("motion")
    if kind == "nabla":
        af = load_actor(args.nabla_policy)
        policy = NablaMjlabPolicy(NablaActor(af), af.spec, base, cmd, args.device)
        label = f"∇PO {Path(args.nabla_policy).stem}"
    else:
        runner = (load_runner_cls(TASK) or MjlabOnPolicyRunner)(env, asdict(agent), device=args.device)
        runner.load(args.checkpoint_file, load_cfg={"actor": True}, strict=True, map_location=args.device)
        policy = runner.get_inference_policy(device=args.device)
        label = f"mjlab {Path(args.checkpoint_file).parent.name}"
    sensor = base.scene["self_collision"]
    robot = cmd.robot
    anchor = cmd.motion_anchor_body_index
    qs, refs, found = [], [], []
    with torch.inference_mode():
        cmd.clip_ids[:] = clip
        obs, _ = env.reset()
        if hasattr(policy, "reset"):
            policy.reset()
        steps = int(lengths[clip]) - 1
        for _ in range(steps):
            qs.append(base.sim.data.qpos[0].cpu().numpy().copy())
            if len(qs) == 1:  # the model's qpos = free joint + the robot's joints in robot order (refs use it)
                assert np.allclose(qs[0][7:], robot.data.joint_pos[0].cpu().numpy(), atol=1e-5), "joint order"
            t = int(cmd.time_steps[0])
            m = cmd.motion
            refs.append(np.concatenate([m.body_pos_w[t, anchor].cpu().numpy() + base.scene.env_origins[0].cpu().numpy(),
                                        m.body_quat_w[t, anchor].cpu().numpy(), m.joint_pos[t].cpu().numpy()]))
            found.append(float(sensor.data.found[0].sum()))
            obs, _, dones, _ = env.step(policy(obs))
            if hasattr(policy, "after_step"):
                policy.after_step(dones)
            if bool(dones[0]):
                print(f"[{label}] fell / terminated at {len(qs) * dt:.2f} s")
                break
        model = base.sim.mj_model
        jn = [model.joint(i).name for i in range(model.njnt)]
    env.close()
    return np.array(qs), np.array(refs), np.array(found), model, label, jn


def robot_contacts(model, data):
    """Body-name pairs in contact within one kinematic tree (the robot against itself)."""
    out = []
    for c in data.contact[: data.ncon]:
        b1, b2 = model.geom_bodyid[c.geom1], model.geom_bodyid[c.geom2]
        if b1 == 0 or b2 == 0 or model.body_rootid[b1] != model.body_rootid[b2]:  # world / floor: not self-contact
            continue
        n1 = model.body(b1).name.split("/")[-1]
        n2 = model.body(b2).name.split("/")[-1]
        out.append(tuple(sorted((n1, n2))))
    return sorted(set(out))


def render_panel(renderer, model, data, cam, qpos, title, pairs, red):
    data.qpos[:] = qpos
    mujoco.mj_forward(model, data)
    trunk = model.body([model.body(i).name for i in range(model.nbody) if model.body(i).name.endswith("Trunk")][0]).id
    cam.lookat[:] = data.xpos[trunk] - [0, 0, 0.15]
    renderer.update_scene(data, cam)
    img = renderer.render().copy()
    if red:
        img[:8], img[-8:], img[:, :8], img[:, -8:] = (230, 30, 30), (230, 30, 30), (230, 30, 30), (230, 30, 30)
    return _text(img, [title] + [f"{a} - {b}" for a, b in pairs[:4]])


def _text(img, lines):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return img
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    for i, s in enumerate(lines):
        d.text((14, 12 + 18 * i), s, fill=(255, 255, 255) if i == 0 else (255, 220, 60))
    return np.asarray(im)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clip", required=True)
    ap.add_argument("--motion-file", required=True)
    ap.add_argument("--nabla-policy", required=True)
    ap.add_argument("--checkpoint-file", required=True)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--azimuth", type=float, default=150.0)
    ap.add_argument("--device", default="cuda:0" if torch.cuda.is_available() else "cpu")
    args = ap.parse_args()
    args.motion_file = str(Path(args.motion_file).expanduser())
    out = args.out or Path("logs/nabla/videos") / f"{args.clip}_contacts.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)

    runs = [rollout(args, "nabla"), rollout(args, "mjlab")]
    model = runs[0][3]
    data = mujoco.MjData(model)
    renderer = mujoco.Renderer(model, H, W)
    cam = mujoco.MjvCamera()
    cam.distance, cam.elevation, cam.azimuth = 1.8, -10.0, args.azimuth
    n = min(len(r[0]) for r in runs)
    refs = runs[0][1]
    frames, report = [], {"clip": args.clip, "steps": n}
    tallies = {"reference": Counter()} | {r[4]: Counter() for r in runs}
    sensor_steps = {r[4]: int((r[2][:n] > 0).sum()) for r in runs}
    for k in range(n):
        panels = []
        data.qpos[:] = refs[k]
        mujoco.mj_forward(model, data)
        ref_pairs = robot_contacts(model, data)
        tallies["reference"].update(ref_pairs)
        panels.append(render_panel(renderer, model, data, cam, refs[k], f"reference  t={k * 0.02:5.2f}s", ref_pairs,
                                   bool(ref_pairs)))
        for qs, _, found, _, label, _ in runs:
            data.qpos[:] = qs[k]
            mujoco.mj_forward(model, data)
            pairs = robot_contacts(model, data)
            tallies[label].update(pairs)
            panels.append(render_panel(renderer, model, data, cam, qs[k], label, pairs, found[k] > 0 or bool(pairs)))
        frames.append(np.concatenate(panels, 1))
    mediapy.write_video(str(out), frames, fps=50)
    report["steps_with_contact_sensor"] = sensor_steps
    report["contact_steps_by_pair"] = {k: {f"{a} - {b}": v for (a, b), v in c.most_common()} for k, c in tallies.items()}
    out.with_suffix(".json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print(f"video -> {out}")


if __name__ == "__main__":
    main()
