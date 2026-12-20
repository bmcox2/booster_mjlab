"""K1 reference libraries from tools/nabla/export_motions.py files (BEAT2 retargets of booster_mjlab, 50 fps).

The file holds MuJoCo states (qpos, qvel) per frame; the world poses and velocities of the tracked bodies are computed
here with MJX on the exported K1, with the formulas the tracking env applies to the robot (body-origin linear velocity
from cvel and the root subtree's centre of mass), so reference and robot are measured the same way.
"""

import hashlib
import os
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
from mujoco import mjx
from mujoco.mjx._src import smooth
from nablapo.tasks.tracking.motion import MotionLibrary

ENV_VARS = {"train": "K1_NABLA_TRAIN", "eval": "K1_NABLA_EVAL"}


def data_file(path, kind):
    p = path or os.environ.get(ENV_VARS[kind], "")
    if not p:
        raise FileNotFoundError(f"no K1 reference file: set task.{'data' if kind == 'train' else 'eval'}_file or "
                                f"${ENV_VARS[kind]} (tools/nabla/export_motions.py)")
    return Path(p).expanduser()


def select_clips(lengths, clip_every=1, max_clips=0):
    keep = np.arange(0, len(lengths), clip_every)
    return keep[:max_clips] if max_clips else keep


def body_tables(m, qpos, qvel, bodies, chunk=8192):
    """(pos, quat, lin, ang) of `bodies` for every state: world position, orientation (wxyz), linear velocity of the
    point and angular velocity, world frame. A body's point is its origin; a model.POINTS name's is its site (on the
    site's body, with that body's orientation and angular velocity)."""
    from mujoco.mjx._src import math as mjm

    from .model import kinematics_model, tracked
    mk, _ = kinematics_model(m)
    mx = mjx.put_model(mk)
    d0 = mjx.make_data(mk)
    ids_np, off_np = tracked(m, bodies)
    ids, off = jnp.asarray(ids_np), jnp.asarray(off_np)
    root = int(m.body_rootid[ids_np[0]])

    def one(q, v):
        dx = mjx.kinematics(mx, d0.replace(qpos=q, qvel=v))
        dx = smooth.com_pos(mx, dx)
        dx = smooth.com_vel(mx, dx)
        quat = dx.xquat[ids]
        pos = dx.xpos[ids] + jax.vmap(mjm.rotate)(off, quat)
        ang = dx.cvel[ids, :3]
        lin = dx.cvel[ids, 3:] - jnp.cross(pos - dx.subtree_com[root], ang)
        return pos, quat, lin, ang

    fn = jax.jit(jax.vmap(one))
    outs = [[], [], [], []]
    for a in range(0, len(qpos), chunk):
        q, v = qpos[a:a + chunk], qvel[a:a + chunk]
        k = len(q)
        if k < chunk:  # pad with the last frame: one compiled shape
            q = np.concatenate([q, np.repeat(q[-1:], chunk - k, 0)])
            v = np.concatenate([v, np.repeat(v[-1:], chunk - k, 0)])
        for o, x in zip(outs, fn(jnp.asarray(q), jnp.asarray(v))):
            o.append(np.asarray(x)[:k])
    return tuple(np.concatenate(o).astype(np.float32) for o in outs)


def load(path, m, bodies, clip_every=1, max_clips=0):
    """A MotionLibrary of the clips of an export_motions file (every clip_every-th, at most max_clips)."""
    path = Path(path)
    with np.load(path) as z:
        fps = float(z["fps"])
        lengths = z["clip_lengths"].astype(np.int64)
        names_all = [str(n) for n in z["clip_names"]]
        qpos_all, qvel_all = z["qpos"], z["qvel"]
    if abs(fps - 50.0) > 1e-6:
        raise ValueError(f"{path}: {fps} fps; the K1 task runs at 50 Hz")
    if qpos_all.shape[1] != m.nq or qvel_all.shape[1] != m.nv:
        raise ValueError(f"{path}: states of width {qpos_all.shape[1]} / {qvel_all.shape[1]}, model {m.nq} / {m.nv}")
    starts_all = np.concatenate([[0], np.cumsum(lengths)[:-1]])
    keep = select_clips(lengths, clip_every, max_clips)
    idx = np.concatenate([np.arange(starts_all[c], starts_all[c] + lengths[c]) for c in keep])
    qpos, qvel = qpos_all[idx].astype(np.float32), qvel_all[idx].astype(np.float32)
    lens = lengths[keep]
    starts = np.concatenate([[0], np.cumsum(lens)[:-1]])
    last = np.repeat(starts + lens - 1, lens)
    pos, quat, lin, ang = body_tables(m, qpos, qvel, bodies)
    digest = hashlib.sha256(f"{path.resolve()}:{path.stat().st_size}:{path.stat().st_mtime_ns}".encode()).hexdigest()
    names = [names_all[c] for c in keep]
    return MotionLibrary(qpos=qpos, qvel=qvel, body_pos=pos, body_quat=quat, body_lin_vel=lin, body_ang_vel=ang,
                         last=last, names=names, starts=starts, fps=fps, bodies=tuple(bodies),
                         source={"file": str(path), "id": digest[:16], "clips": len(names)})
