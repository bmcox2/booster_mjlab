"""The K1 control model: the K1 of our deployable tracking task as tools/nabla/export_k1.py exported it.

Everything comes from the export (k1_nabla.xml + k1_nabla.json), nothing from ∇PO's G1 rules: the PD gains are the
task's (not ∇PO's armature formula, which would give the arms kp ~ 4 instead of 20), the action scale is the task's
(0.25 effort / kp for legs and head, 0.35 for the arms), the default pose is the task's home pose. The control rate is
50 Hz with 4 x 5 ms physics substeps, as in mjlab. Joint order = actuator order = qpos[7:] order.
"""

import copy
import json
import os
from pathlib import Path

import mujoco
import numpy as np

SUBSTEPS, TIMESTEP, DT = 4, 0.005, 0.02
PSEUDO = np.array([-1.0, 1.0, -1.0], np.float32)  # left-right mirror of an axial vector (angular velocity)
POLAR = np.array([1.0, -1.0, 1.0], np.float32)    # ... of a polar vector (gravity, linear velocity)


def model_dir(cfg_dir=""):
    d = cfg_dir or os.environ.get("K1_NABLA_MODEL", "")
    if not d:
        raise FileNotFoundError("no K1 export: set task.model_dir or $K1_NABLA_MODEL (tools/nabla/export_k1.py)")
    return Path(d).expanduser()


def load_meta(directory):
    meta = json.loads((Path(directory) / "k1_nabla.json").read_text())
    if meta.get("format") != "booster_mjlab.k1_nabla/1":
        raise ValueError(f"{directory}: not a booster_mjlab K1 export ({meta.get('format')})")
    return meta


def build_model(directory, solver_iterations=10):
    """(MjModel, meta) of the exported K1: its own actuators (position servos with the task's kp / kd and force
    limits), setpoints allowed past the joint range by effort / kp on each side (mjlab's and ∇PO's rule)."""
    directory = Path(directory)
    meta = load_meta(directory)
    m = mujoco.MjModel.from_xml_path(str(directory / "k1_nabla.xml"))
    m.opt.iterations = solver_iterations
    m.opt.timestep = TIMESTEP
    assert m.nu == len(meta["joint_names"]) and joint_names(m) == meta["joint_names"], "export and model disagree"
    assert all(m.jnt_qposadr[m.actuator_trnid[i, 0]] == 7 + i for i in range(m.nu)), "actuators not in qpos order"
    kp = m.actuator_gainprm[:, 0]
    assert np.allclose(kp, meta["kp"]) and np.allclose(-m.actuator_biasprm[:, 2], meta["kd"])
    effort = np.asarray(meta["effort_limit"])
    for i in range(m.nu):
        j = m.actuator_trnid[i, 0]
        ext = effort[i] / kp[i]
        m.actuator_ctrlrange[i] = (m.jnt_range[j, 0] - ext, m.jnt_range[j, 1] + ext)
        m.actuator_ctrllimited[i] = 1
    return m, meta


def kinematics_model(m):
    """A copy of m that MJX accepts, for ∇PO's MJX uses: kinematics (resets, body poses, velocities) and model
    containers, never contacts (NablaEngine computes those on the full model). MJX refuses models with contact pairs
    it has no collision function for (here cylinder against the head and foot meshes); each such pair is pointed at
    its non-mesh geom against the floor, a pair the model already has, so the pair count and order (the foot-pair
    friction indices) stay the same. Returns (model, [names of the redirected pairs])."""
    from mujoco.mjx._src import collision_driver as cd
    mk = copy.copy(m)
    floor = m.geom("floor").id
    mesh = int(mujoco.mjtGeom.mjGEOM_MESH)
    redirected = []
    for i in range(m.npair):
        g1, g2 = int(m.pair_geom1[i]), int(m.pair_geom2[i])
        t1, t2 = sorted((m.geom_type[g1], m.geom_type[g2]))
        if cd.has_collision_fn(t1, t2):
            continue
        other = g2 if m.geom_type[g1] == mesh else g1
        if m.geom_type[other] == mesh or not cd.has_collision_fn(*sorted((m.geom_type[other],
                                                                          m.geom_type[floor]))):
            raise NotImplementedError(f"pair {m.pair(i).name}: no MJX-safe stand-in")
        mk.pair_geom1[i], mk.pair_geom2[i] = other, floor
        redirected.append(m.pair(i).name)
    return mk, redirected


def joint_names(m):
    return [m.joint(m.actuator_trnid[i, 0]).name for i in range(m.nu)]


# Tracked points that aren't body origins: the hand-end balls, fused into the hand links by the export
# (fusestatic), are kept as sites; the tracker follows the site as a point on its body (y1r48dhc tracks both the hand
# link and the hand-end ball, and its hand error is measured at the ball).
POINTS = {"left_hand_end": "left_hand_end_ball_site", "right_hand_end": "right_hand_end_ball_site"}


def tracked(m, names):
    """(body ids, point offsets in the body frame (n, 3)) of tracked names: a body (offset 0) or a POINTS entry (its
    site's body and position)."""
    ids, off = [], []
    for n in names:
        if n in POINTS:
            s = m.site(POINTS[n]).id
            ids.append(int(m.site_bodyid[s]))
            off.append(np.asarray(m.site_pos[s], np.float32))
        else:
            ids.append(m.body(n).id)
            off.append(np.zeros(3, np.float32))
    return np.asarray(ids), np.stack(off)


def motor_limits(m, meta):
    """NablaEngine MotorLimits equal to booster_mjlab's torque-speed limits (robots/booster_k1/torque_speed.py):
    peak torque up to the knee speed, then linearly to 0 at the speed limit, the same driving and braking. The engine's
    curve needs knee < limit; the head's knee equals its limit (a step to 0 at 7.85 rad/s), taken as limit - 0.01."""
    import re
    from nablaengine.motor import MotorCurve, MotorLimits
    ts = meta["torque_speed"]
    curves = []
    for n, peak, vmax, knee in zip(meta["joint_names"], ts["peak"], ts["velocity_limit"], ts["knee_velocity"]):
        curves.append((re.escape(n), MotorCurve.unitree(peak, peak, min(knee, vmax - 0.01), vmax)))
    return MotorLimits(curves=tuple(curves), name="booster_k1")


def mirror_maps(m):
    """(perm, sign) of the left-right mirror over the actuated joints: Left_* <-> Right_*, the head onto itself;
    joints about a pitch (y) axis keep their sign, roll and yaw joints flip it."""
    names = joint_names(m)
    perm, sign = [], []
    for nm in names:
        other = nm.replace("Left_", "@").replace("Right_", "Left_").replace("@", "Right_")
        perm.append(names.index(other))
        ax = m.jnt_axis[m.actuator_trnid[names.index(nm), 0]]
        sign.append(1.0 if abs(ax[1]) > 0.5 else -1.0)
    return np.asarray(perm), np.asarray(sign, np.float32)
