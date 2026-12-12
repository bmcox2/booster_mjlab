"""Convert our combined motion files to the reference format of the ∇PO K1 task (notes/plans/nablamimic_plan.md).

Our combined .npz (combine-motions) stores joint angles and the world poses / velocities of all 25 K1 bodies at 50 fps,
clips concatenated (clip_lengths). ∇PO keeps a reference as MuJoCo states and computes the tracked bodies' poses from
them, so this writes per frame

  qpos (T, 7 + 22)  Trunk position, Trunk orientation (wxyz), the 22 joint angles in joint order (= actuator order of
                    tools/nabla/export_k1.py)
  qvel (T, 6 + 22)  Trunk linear velocity (world frame), Trunk angular velocity (Trunk frame; MuJoCo's free-joint
                    convention), the stored joint velocities
  clip_lengths, clip_names, fps

The root velocities are central differences within each clip (one-sided at the clip ends), like ∇PO's own loader.
Before writing, forward kinematics of qpos on the exported K1 is compared with the file's body positions (all 25 bodies;
the fused hand-end balls through their sites): the converted states must reproduce the motion.

    uv run python tools/nabla/export_motions.py ~/robotics/data/beat2_full_torso/combined/beat2-full-torso-heldout-val.npz \\
        --model ~/robotics/data/nabla/k1 --out ~/robotics/data/nabla/motions/heldout-val.npz
"""

import argparse
import json
from pathlib import Path

import mujoco
import numpy as np


def quat_mul(a, b):
    w1, x1, y1, z1 = np.moveaxis(a, -1, 0)
    w2, x2, y2, z2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], -1)


def quat_conj(q):
    return q * np.array([1.0, -1.0, -1.0, -1.0])


def quat_log_vec(q):
    """Rotation vector of unit quaternions (shortest way round)."""
    q = np.where(q[..., :1] < 0, -q, q)
    v = q[..., 1:]
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    angle = 2.0 * np.arctan2(n, q[..., :1])
    return np.where(n > 1e-12, v / np.maximum(n, 1e-12) * angle, 2.0 * v)


def root_velocity(pos, quat, lengths, dt):
    """Central-difference root velocities per clip: linear in the world frame, angular in the body frame."""
    lin = np.empty_like(pos)
    ang = np.empty_like(pos)
    start = 0
    for n in lengths:
        idx = np.arange(start, start + n)
        a = np.maximum(idx - 1, start)
        b = np.minimum(idx + 1, start + n - 1)
        span = ((b - a) * dt)[:, None]
        lin[idx] = (pos[b] - pos[a]) / span
        ang[idx] = quat_log_vec(quat_mul(quat_conj(quat[a]), quat[b])) / span  # q_b = q_a * exp(w_body * span)
        start += n
    return lin, ang


def fk_check(model_dir, meta, qpos, body_pos, frames):
    """Largest distance between the file's body positions and forward kinematics of qpos on the exported K1."""
    m = mujoco.MjModel.from_xml_path(str(Path(model_dir) / "k1_nabla.xml"))
    d = mujoco.MjData(m)
    names = meta["motion_bodies"]
    fused = set(meta["fused_bodies"])
    worst = np.zeros(len(names))
    for f in frames:
        d.qpos[:] = qpos[f]
        mujoco.mj_kinematics(m, d)
        for k, n in enumerate(names):
            p = d.site_xpos[m.site(f"{n}_site").id] if n in fused else d.xpos[m.body(n).id]
            worst[k] = max(worst[k], float(np.linalg.norm(p - body_pos[f, k])))
    return worst


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("motion", type=Path, help="combined .npz (combine-motions layout)")
    ap.add_argument("--model", type=Path, required=True, help="directory written by tools/nabla/export_k1.py")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--check-frames", type=int, default=3000, help="random frames for the kinematics check")
    a = ap.parse_args()

    meta = json.loads((a.model / "k1_nabla.json").read_text())
    anchor = meta["motion_bodies"].index("Trunk")
    z = np.load(a.motion)
    fps = float(z["fps"][0])
    lengths = z["clip_lengths"].astype(np.int64)
    names = z["clip_names"]
    joint_pos = z["joint_pos"].astype(np.float64)
    joint_vel = z["joint_vel"].astype(np.float64)
    body_pos = z["body_pos_w"]
    pos = body_pos[:, anchor].astype(np.float64)
    quat = z["body_quat_w"][:, anchor].astype(np.float64)
    quat /= np.linalg.norm(quat, axis=-1, keepdims=True)
    T = len(joint_pos)
    assert lengths.sum() == T and joint_pos.shape[1] == len(meta["joint_names"]) == 22, (lengths.sum(), T)

    lin, ang = root_velocity(pos, quat, lengths, 1.0 / fps)
    qpos = np.concatenate([pos, quat, joint_pos], 1)
    qvel = np.concatenate([lin, ang, joint_vel], 1)

    rng = np.random.default_rng(0)
    frames = rng.choice(T, size=min(a.check_frames, T), replace=False)
    worst = fk_check(a.model, meta, qpos, body_pos, frames)
    k = int(worst.argmax())
    print(f"kinematics check on {len(frames)} frames: worst body {meta['motion_bodies'][k]} {worst[k] * 1000:.3f} mm")
    if worst.max() > 1e-3:
        raise SystemExit("converted states don't reproduce the file's body positions (> 1 mm): body order or model "
                         "mismatch")
    # Stored world velocities of the Trunk vs the differences (information only: how they were made may differ).
    dv = np.abs(lin - z["body_lin_vel_w"][:, anchor]).mean()
    print(f"root linear velocity: mean |difference - stored| = {dv:.4f} m/s; clips {len(lengths)}, frames {T} "
          f"({T / fps / 3600:.2f} h)")

    a.out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(a.out, qpos=qpos.astype(np.float32), qvel=qvel.astype(np.float32), clip_lengths=lengths,
             clip_names=names, fps=np.float32(fps), source=str(a.motion))
    print(f"wrote {a.out} ({a.out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
