"""Presenter clips: leg cleanup + hand contacts, between GMR and ground_clip (track G, presentation_plan.md G2).

Video motion capture is weakest on the legs: lecture shots are knees-up and GVHMR guesses the feet, so on
tier-B clips the K1 reference steps, crosses and dips while the speaker only shifts her weight (the near
falls in the 2026-12-19 pilot). GMR also retargets each hand on its own, so hands that touch (clasped, on
the thigh, on the chest) end up apart on the K1.

swaps     Where an arm joint still steps > ``swap_step`` rad in one frame (shoulder pitch and elbow yaw trading places
          near the pose where both turn the arm about one axis), the arm is re-solved around it: elbow and hand stay
          on GMR's path as closely as smooth joints allow.
head      ``head_offset`` (rad) comes off the head pitch: lecturers look down at a seated room.
legs      Both feet on one fixed standing stance under GVHMR's trunk. The trunk keeps its heading, lean and
          sway relative to the feet (its height is lightly smoothed). The feet stay planted while the trunk
          twists less than ``twist_max`` from the stance heading (the hips take it); a turn further than that
          is a **pivot**: the stance turns to the new heading as two short steps, the foot on the turning
          side first, which ground_clip then lifts on an arc like any step (slow, short ones stay planted).
contacts  Her hand-hand / hand-thigh / hand-torso contacts, from the SMPL-X mesh skinned with GVHMR's pose
          (closest-vertex distances between body parts). While one lasts, the K1 hand (its end ball) is
          pulled to the matching K1 surface with a small gap left for the self-collision check (damped IK on
          the 4 arm joints, staying near GMR's arm pose), blended in and out over ``blend_s``.

<name>.pkl (GMR) -> <name>_clean.pkl, plus a line per clip in the returned summary. presenter_batch.py runs
this as its `clean` stage; ground_clip then reads the clean clip.

  uv run python tools/presenter_clean.py <clip.pkl> --smplx <clip.npz> [--out x_clean.pkl]
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
from dataclasses import dataclass
from pathlib import Path

import mujoco
import numpy as np
from scipy.ndimage import binary_closing, binary_opening, uniform_filter1d
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as R

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import beat2_to_gmr as b2g  # noqa: E402
from ground_clip import LEG_JOINTS, RENAME, Grounder  # noqa: E402

from booster_mjlab.gesture.generate import _heading, _quat_mul, _solve_leg_soft, _yaw, _yaw_quat  # noqa: E402

BODY = mujoco.mjtObj.mjOBJ_BODY
JOINT = mujoco.mjtObj.mjOBJ_JOINT


@dataclass
class CleanCfg:
    # legs
    twist_max_deg: float = 25.0      # trunk heading vs stance heading the hips take before the stance pivots
    yaw_smooth_s: float = 0.5        # trunk heading low-pass used to plan pivots
    stance_smooth_s: float = 1.0     # low-pass of GMR's foot midpoint / stance heading (trunk offset reference)
    pivot_deg_per_s: float = 120.0   # pivot duration = turn / this, clipped to pivot_s
    pivot_s: tuple = (0.5, 1.2)
    width_cm: tuple = (16.0, 24.0)   # stance width clamp (GMR's median width otherwise)
    stagger_cm: float = 4.0          # fore-aft offset of each foot from the stance center, at most
    toe_out_deg: float = 15.0        # each foot's heading vs the stance heading, at most
    sway_cm: tuple = (5.0, 7.0)      # trunk offset over the stance center, at most (forward, sideways)
    z_smooth_s: float = 0.3          # trunk height low-pass
    roll_margin: float = 0.04        # hip / ankle roll kept this far (rad) from their limits (trunk moved in)
    reach_frac: float = 0.985        # hip-to-ankle distance as a fraction of the straight leg, at most
    # fast arm swaps
    swap_step: float = 0.25          # rad per frame (7.5 rad/s)
    swap_pad_s: float = 0.4          # re-solved this far to each side of the fast frames
    # contacts (human side, closest mesh-vertex distance in m, with hysteresis)
    enter_m: float = 0.025
    exit_m: float = 0.05
    min_contact_s: float = 0.2
    blend_s: float = 0.2
    # contacts (K1 side): gap between collision geoms
    gap_m: float = 0.012
    max_move_m: float = 0.15         # contact spans needing a bigger hand move are left alone
    delta_smooth_s: float = 0.25     # low-pass of the arm-joint correction
    arm_reg: float = 0.003           # IK pull toward GMR's arm joints (keeps the rest of the pose)


# ------------------------------------------------------------------------------------------------ helpers

def _smoothstep(u):
    u = np.clip(u, 0.0, 1.0)
    return u * u * (3 - 2 * u)


def _rot2(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s], [s, c]])


def _fk_feet(g: Grounder, motion: dict):
    n = len(motion["dof_pos"])
    pos = {s: np.zeros((n, 3)) for s in g.feet}
    yaw = {s: np.zeros(n) for s in g.feet}
    for t in range(n):
        g.set_pose(motion["root_pos"][t], motion["root_rot"][t], motion["dof_pos"][t])
        for s, f in g.feet.items():
            pos[s][t] = g.data.xpos[f["body"]]
            yaw[s][t] = _heading(g.data.xmat[f["body"]].reshape(3, 3))
    return pos, yaw


def plan_stance(trunk_yaw: np.ndarray, fps: float, cfg: CleanCfg):
    """Stance heading per frame for each foot, and the pivots.

    Greedy: the longest stretch from the current frame whose smoothed trunk heading stays within
    2 x twist_max is one stance, at the middle of that heading range (fewest pivots). Between two stances
    the feet turn over the pivot time, centred where the trunk crosses halfway: first foot in the first
    half, second foot in the second."""
    n = len(trunk_yaw)
    psi = uniform_filter1d(trunk_yaw, max(1, round(cfg.yaw_smooth_s * fps)), mode="nearest")
    lim = 2 * np.radians(cfg.twist_max_deg)
    stances, a = [], 0  # (start, end, heading)
    while a < n:
        lo = hi = psi[a]
        b = a
        while b + 1 < n and max(hi, psi[b + 1]) - min(lo, psi[b + 1]) <= lim:
            b += 1
            lo, hi = min(lo, psi[b]), max(hi, psi[b])
        stances.append((a, b, (lo + hi) / 2))
        a = b + 1
    sigma = {s: np.full(n, stances[0][2]) for s in ("left", "right")}
    pivots = []
    prev_end = 0
    for k in range(1, len(stances)):
        s0, s1 = stances[k - 1][2], stances[k][2]
        half = (s0 + s1) / 2
        b = stances[k][0]
        # where the trunk crosses halfway, searched around the boundary
        win = np.arange(max(prev_end, b - round(1.5 * fps)), min(n, b + round(1.5 * fps)))
        c = int(win[np.argmin(np.abs(psi[win] - half))]) if len(win) else b
        dur = float(np.clip(abs(s1 - s0) / np.radians(cfg.pivot_deg_per_s), *cfg.pivot_s))
        t0 = max(prev_end, c - round(dur * fps / 2))
        t1 = min(n - 1, t0 + max(2, round(dur * fps)))
        tm = (t0 + t1) // 2
        first = "left" if s1 > s0 else "right"  # turning left (counter-clockwise): left foot opens first
        second = "right" if first == "left" else "left"
        for side, (u0, u1) in ((first, (t0, tm)), (second, (tm, t1))):
            u = _smoothstep((np.arange(n) - u0) / max(1, u1 - u0))
            sigma[side] = np.where(np.arange(n) >= prev_end, s0 + (s1 - s0) * u, sigma[side])
        pivots.append(dict(t=round(c / fps, 2), deg=round(float(np.degrees(s1 - s0)), 1),
                           dur_s=round((t1 - t0) / fps, 2), first=first))
        prev_end = t1
    return sigma, psi, pivots


# ------------------------------------------------------------------------------------------------ legs

def clean_legs(motion: dict, g: Grounder, cfg: CleanCfg) -> tuple[dict, dict]:
    fps = float(motion["fps"])
    n = len(motion["dof_pos"])
    root_pos = np.array(motion["root_pos"], float)
    root_rot = np.array(motion["root_rot"], float)
    dof = np.array(motion["dof_pos"], float)
    fpos, fyaw = _fk_feet(g, motion)
    trunk_yaw = np.unwrap([_yaw(q) for q in root_rot])

    # GMR's stance (smoothed): reference frame for the trunk's sway and for the feet's layout
    w = max(1, round(cfg.stance_smooth_s * fps))
    mid = uniform_filter1d((fpos["left"][:, :2] + fpos["right"][:, :2]) / 2, w, axis=0, mode="nearest")
    across = fpos["left"][:, :2] - fpos["right"][:, :2]
    s_orig = uniform_filter1d(np.unwrap(np.arctan2(across[:, 1], across[:, 0]) - np.pi / 2), w, mode="nearest")

    def to_stance(xy, t):
        return _rot2(-s_orig[t]) @ (xy - mid[t])

    # fixed foot layout in stance coordinates (x forward, y left)
    width = float(np.clip(np.median(np.linalg.norm(across, axis=1)) * 100, *cfg.width_cm)) / 100
    layout, toe = {}, {}
    for s, sign in (("left", 1), ("right", -1)):
        fx = np.median([to_stance(fpos[s][t, :2], t)[0] for t in range(n)])
        layout[s] = np.array([np.clip(fx, -cfg.stagger_cm / 100, cfg.stagger_cm / 100), sign * width / 2])
        rel = np.angle(np.mean(np.exp(1j * (fyaw[s] - s_orig))))
        toe[s] = float(np.clip(rel, -np.radians(cfg.toe_out_deg), np.radians(cfg.toe_out_deg)))
    # level floor: both feet planted at the lower foot's typical height (ground_clip regrounds later)
    foot_z = float(np.median(np.minimum(fpos["left"][:, 2], fpos["right"][:, 2])))

    sigma, psi, pivots = plan_stance(trunk_yaw, fps, cfg)
    sig_mid = (sigma["left"] + sigma["right"]) / 2
    center = mid[0].copy()

    # trunk: offset from GMR's stance centre (in its stance frame), clamped, placed on the new stance
    off = np.array([to_stance(root_pos[t, :2], t) for t in range(n)])
    lim = np.array(cfg.sway_cm) / 100
    off_c = np.clip(off - np.median(off, axis=0), -lim, lim)  # sway around the typical position...
    base = np.median(off, axis=0)
    base[1] = np.clip(base[1], -0.02, 0.02)                     # ...which sits over the middle of the feet
    base[0] = np.clip(base[0], -0.03, 0.03)
    off_n = off_c + base
    clamped = int(np.sum(np.any(np.abs(off - np.median(off, axis=0)) > lim, axis=1)))
    new_pos = root_pos.copy()
    for t in range(n):
        new_pos[t, :2] = center + _rot2(sig_mid[t]) @ off_n[t]
    new_pos[:, 2] = uniform_filter1d(root_pos[:, 2], max(1, round(cfg.z_smooth_s * fps)), mode="nearest")

    # feet targets
    tgt = {s: np.zeros((n, 3)) for s in g.feet}
    tyaw = {s: np.zeros(n) for s in g.feet}
    for s in g.feet:
        for t in range(n):
            tgt[s][t, :2] = center + _rot2(sigma[s][t]) @ layout[s]
        tgt[s][:, 2] = foot_z
        tyaw[s] = sigma[s] + toe[s]

    # trunk height: lower it where a foot would be out of reach (straight leg), smoothly
    hip_ids = {s: mujoco.mj_name2id(g.rob, BODY, f"{s.title()}_Hip_Pitch") for s in g.feet}
    g.set_pose(np.zeros(3), [0, 0, 0, 1], np.zeros(dof.shape[1]))
    leg_len = min(np.linalg.norm(g.data.xpos[hip_ids[s]] - g.data.xpos[g.feet[s]["body"]]) for s in g.feet)
    need = np.zeros(n)
    for t in range(n):
        g.set_pose(new_pos[t], root_rot[t], dof[t])
        for s in g.feet:
            d = tgt[s][t] - g.data.xpos[hip_ids[s]]
            r_xy2 = d[0] ** 2 + d[1] ** 2
            reach = cfg.reach_frac * leg_len
            if r_xy2 < reach ** 2:
                need[t] = max(need[t], -np.sqrt(reach ** 2 - r_xy2) - d[2])  # >0: hip must come down by this
            else:
                need[t] = max(need[t], 0.1)  # unreachable sideways: drop a lot (rare; reported)
    need = np.maximum(need, 0.0)
    drop = uniform_filter1d(_running_max(need, round(0.3 * fps)), max(1, round(0.3 * fps)), mode="nearest")
    new_pos[:, 2] -= drop

    # leg IK. Pass 1 finds frames where a hip roll ends near its limit (sideways lean + sway over a narrow
    # stance; the K1's hip adducts only 0.38 rad and ground_clip's exact leg IK then fails) and moves the trunk
    # toward the stance centre there, smoothly; pass 2 solves the legs for real.
    roll = [LEG_JOINTS.index("Hip_Roll"), LEG_JOINTS.index("Ankle_Roll")]
    _, _, _, short = _solve_legs(g, new_pos, root_rot, dof, tgt, tyaw, roll, cfg.roll_margin)
    shift = np.zeros(n)
    for t in np.flatnonzero(short):
        for k in range(1, 9):
            pos_t = new_pos[t].copy()
            pos_t[:2] = _toward(pos_t[:2], center, 0.01 * k)
            if not _solve_legs(g, pos_t[None], root_rot[t:t + 1], dof[t:t + 1], {s_: tgt[s_][t:t + 1] for s_ in tgt},
                               {s_: tyaw[s_][t:t + 1] for s_ in tyaw}, roll, cfg.roll_margin)[3][0]:
                break
        shift[t] = 0.01 * k
    w3 = max(1, round(0.3 * fps))
    shift = uniform_filter1d(_running_max(shift, w3), w3, mode="nearest") if shift.any() else shift
    for t in range(n):
        new_pos[t, :2] = _toward(new_pos[t, :2], center, shift[t])
    new_dof, worst, held, short = _solve_legs(g, new_pos, root_rot, dof, tgt, tyaw, roll, cfg.roll_margin)
    twist = np.degrees(np.abs(trunk_yaw - sig_mid))
    info = dict(pivots=pivots, width_cm=round(width * 100, 1), twist_max_deg=round(float(twist.max()), 1),
                stance_yaw_range_before_deg=round(float(np.degrees(np.ptp(s_orig))), 1),
                foot_move_before_cm=round(float(max(np.linalg.norm(fpos[s][:, :2] - np.median(fpos[s][:, :2], 0),
                                                                   axis=1).max() for s in g.feet) * 100), 1),
                sway_clamped_frames=clamped, drop_max_cm=round(float(drop.max() * 100), 1),
                leg_ik_worst_mm=round(worst * 1000, 1), leg_ik_held=held,
                roll_shift_max_cm=round(float(shift.max() * 100), 1), roll_limit_frames=int(short.sum()))
    return {**motion, "root_pos": new_pos, "root_rot": root_rot, "dof_pos": new_dof}, info


def _toward(xy, c, d):
    """xy moved by up to d toward c (not past it)."""
    v = c - xy
    L = np.linalg.norm(v)
    return xy + v * min(1.0, d / L) if L > 1e-9 else xy


def _solve_legs(g: Grounder, pos, root_rot, dof, tgt, tyaw, margin_cols, margin):
    """Leg IK on every frame (warm-started). Returns dof, worst residual, frames held, and per frame whether a
    joint in margin_cols (LEG_JOINTS indices) is within margin of its limit."""
    n = len(pos)
    new_dof = dof.copy()
    q_prev = {s: dof[0, g.feet[s]["leg_cols"]].copy() for s in g.feet}
    worst, held = 0.0, 0
    short = np.zeros(n, bool)
    stand = np.array([-0.2, 0.0, 0.0, 0.4, -0.2, 0.0])  # LEG_JOINTS order: knees bent a little
    for t in range(n):
        g.set_pose(pos[t], root_rot[t], new_dof[t])
        for s, f in g.feet.items():
            q, res = _solve_leg_soft(g, f, tgt[s][t], tyaw[s][t], q_prev[s])
            if res > 0.001:
                # far from the start pose (first frames: GMR's legs stand elsewhere): more starts, chained solves
                for seed in (q, dof[t, f["leg_cols"]], stand):
                    q2, r2 = seed, np.inf
                    for _ in range(6):
                        q2, r_new = _solve_leg_soft(g, f, tgt[s][t], tyaw[s][t], q2)
                        if r_new > 0.98 * r2:
                            r2 = min(r2, r_new)
                            break
                        r2 = r_new
                    if r2 < res:
                        q, res = q2, r2
                    if res < 0.001:
                        break
            if res > 0.005:
                held += 1
                q = q_prev[s]
            worst = max(worst, res)
            lo, hi = f["leg_lo"][margin_cols], f["leg_hi"][margin_cols]
            short[t] |= bool(np.any((q[margin_cols] - lo < margin) | (hi - q[margin_cols] < margin)))
            g.data.qpos[f["leg_adr"]] = q
            new_dof[t, f["leg_cols"]] = q
            q_prev[s] = q
    return new_dof, worst, held, short


def _running_max(x, w):
    w = max(1, int(w))
    pad = np.r_[np.full(w, x[0]), x, np.full(w, x[-1])]
    return np.array([pad[i:i + 2 * w + 1].max() for i in range(len(x))])


# ------------------------------------------------------------------------------------------------ human contacts

_MODEL_CACHE: dict = {}


def _smplx_model(model_dir: Path, gender: str):
    key = (str(model_dir), gender)
    if key not in _MODEL_CACHE:
        m = np.load(model_dir / f"SMPLX_{gender.upper()}.npz", allow_pickle=True)
        part = m["weights"].argmax(1)
        parts = dict(
            hand_l=np.flatnonzero(np.isin(part, [20, *range(25, 40)])),
            hand_r=np.flatnonzero(np.isin(part, [21, *range(40, 55)])),
            thigh_l=np.flatnonzero(part == 1), thigh_r=np.flatnonzero(part == 2),
            torso=np.flatnonzero(np.isin(part, [0, 3, 6, 9])),
        )
        _MODEL_CACHE[key] = dict(v=m["v_template"], sd=m["shapedirs"], J=m["J_regressor"], W=m["weights"],
                                 parents=m["kintree_table"][0].astype(int), parts=parts)
    return _MODEL_CACHE[key]


def human_contact_distances(smplx_npz: Path, model_dir: Path) -> dict[str, np.ndarray]:
    """Per frame, the closest distance (m) between her body parts on the skinned SMPL-X mesh (no pose
    blend shapes, flat hands: enough at the cm level): left/right hand to the other hand, to each thigh and
    to the torso (pelvis, belly, chest)."""
    take = b2g.read_take(smplx_npz, model_dir, None, verbose=False)
    m = _smplx_model(model_dir, str(take["gender"]))
    betas = np.asarray(take["betas"], float)
    v0 = m["v"] + m["sd"][:, :, :len(betas)] @ betas
    J = m["J"] @ v0
    par = m["parents"]
    nj = len(par)
    n = len(take["root_orient"])
    loc = np.zeros((n, nj, 3))
    loc[:, 0] = take["root_orient"]
    loc[:, 1:22] = take["pose_body"].reshape(n, 21, 3)
    rl = R.from_rotvec(loc.reshape(-1, 3)).as_matrix().reshape(n, nj, 3, 3)
    Rg = np.zeros_like(rl)
    pg = np.zeros((n, nj, 3))
    Rg[:, 0] = rl[:, 0]
    pg[:, 0] = J[0] + take["trans"]
    for j in range(1, nj):
        p = par[j]
        Rg[:, j] = Rg[:, p] @ rl[:, j]
        pg[:, j] = pg[:, p] + np.einsum("nij,j->ni", Rg[:, p], J[j] - J[p])
    parts = m["parts"]
    use = {k: v[:: (2 if k.startswith("hand") else 3)] for k, v in parts.items()}
    idx = np.unique(np.concatenate(list(use.values())))
    pos_in = {k: np.searchsorted(idx, v) for k, v in use.items()}
    W = m["W"][idx]                                          # (V, J)
    rel = v0[idx][:, None, :] - J[None, :, :]                # (V, J, 3): each vertex from each joint
    out = {k: np.zeros(n) for k in ("hands", "l_thigh_l", "l_thigh_r", "l_torso", "r_thigh_l", "r_thigh_r", "r_torso")}
    for t in range(n):
        # v = sum_j W_vj (R_j (v - J_j) + p_j)
        vj = np.einsum("jab,vjb->vja", Rg[t], rel) + pg[t][None]
        v = np.einsum("vj,vja->va", W, vj)
        P = {k: v[i] for k, i in pos_in.items()}
        trees = {k: cKDTree(P[k]) for k in ("hand_r", "thigh_l", "thigh_r", "torso")}
        out["hands"][t] = trees["hand_r"].query(P["hand_l"])[0].min()
        for h, hk in (("l", "hand_l"), ("r", "hand_r")):
            for part in ("thigh_l", "thigh_r", "torso"):
                out[f"{h}_{part}"][t] = trees[part].query(P[hk])[0].min()
    return out


def contact_masks(d: np.ndarray, fps: float, cfg: CleanCfg) -> np.ndarray:
    """Hysteresis (enter / exit distances), then drop contacts shorter than min_contact_s and fill gaps as short."""
    on, state = np.zeros(len(d), bool), False
    for t, x in enumerate(d):
        state = x < cfg.enter_m if not state else x < cfg.exit_m
        on[t] = state
    k = max(1, round(cfg.min_contact_s * fps))
    on = binary_closing(np.r_[False, on, False], np.ones(k))[1:-1]
    return binary_opening(on, np.ones(k)) if on.any() else on


# ------------------------------------------------------------------------------------------------ K1 contacts

class ArmIK:
    """K1 hand targets: geometry of the contact surfaces and damped IK on the 4 arm joints."""

    ARM = ("Shoulder_Pitch", "Shoulder_Roll", "Elbow_Pitch", "Elbow_Yaw")

    def __init__(self, g: Grounder):
        self.g = g
        rob = g.rob
        robot_name = {RENAME.get(nm, nm): i for i, nm in enumerate(g.gmr_joints)}
        self.arm = {}
        for side in ("left", "right"):
            S = side.title()
            jids = [mujoco.mj_name2id(rob, JOINT, f"{S}_{j}") for j in self.ARM]
            self.arm[side] = dict(
                cols=[robot_name[f"{S}_{j}"] for j in self.ARM],
                qadr=rob.jnt_qposadr[jids], dadr=rob.jnt_dofadr[jids],
                lo=rob.jnt_range[jids, 0], hi=rob.jnt_range[jids, 1],
                ball=mujoco.mj_name2id(rob, BODY, f"{side}_hand_end_ball"),
                elbow=int(rob.jnt_bodyid[jids[3]]),
                hip=mujoco.mj_name2id(rob, BODY, f"{S}_Hip_Yaw"),
                knee=mujoco.mj_name2id(rob, BODY, f"{S}_Shank"))
        self.trunk = mujoco.mj_name2id(rob, BODY, "Trunk")
        gid = lambda nm: mujoco.mj_name2id(rob, mujoco.mjtObj.mjOBJ_GEOM, nm)  # noqa: E731
        self.r_ball = float(rob.geom_size[gid("left_hand_end_collision")][0])
        self.r_thigh = float(max(rob.geom_size[gid("left_hip_yaw_collision")][0], rob.geom_size[gid("left_shank_collision")][0]))
        b = gid("trunk_collision")
        hs, c = rob.geom_size[b], rob.geom_pos[b]
        w = gid("waist_collision")
        z_lo = rob.geom_pos[w][2] - rob.geom_size[w][0]  # waist cylinder (axis sideways) bottom
        self.box_lo = np.array([c[0] - hs[0], c[1] - hs[1], z_lo])  # trunk box extended down over the waist
        self.box_hi = c + hs

    def ball(self, side):
        return self.g.data.xpos[self.arm[side]["ball"]].copy()

    def thigh_target(self, p, thigh_side, gap):
        a = self.g.data.xpos[self.arm[thigh_side]["hip"]]
        b = self.g.data.xpos[self.arm[thigh_side]["knee"]]
        ab = b - a
        u = np.clip(np.dot(p - a, ab) / np.dot(ab, ab), 0.25, 1.0)
        q = a + u * ab
        nvec = p - q
        nvec -= np.dot(nvec, ab) / np.dot(ab, ab) * ab
        if np.linalg.norm(nvec) < 1e-6:
            nvec = self.g.data.xmat[self.trunk].reshape(3, 3)[:, 1] * (1 if thigh_side == "left" else -1)
        return q + nvec / np.linalg.norm(nvec) * (self.r_thigh + self.r_ball + gap)

    def torso_target(self, p, gap):
        Rt = self.g.data.xmat[self.trunk].reshape(3, 3)
        pt = Rt.T @ (p - self.g.data.xpos[self.trunk])
        q = np.clip(pt, self.box_lo, self.box_hi)
        if np.allclose(q, pt):  # inside: out through the nearest face
            dist = np.r_[pt - self.box_lo, self.box_hi - pt]
            k = int(np.argmin(dist))
            nloc = np.zeros(3)
            nloc[k % 3] = -1 if k < 3 else 1
            q = pt.copy()
            q[k % 3] = self.box_lo[k % 3] if k < 3 else self.box_hi[k % 3]
        else:
            nloc = (pt - q) / np.linalg.norm(pt - q)
        return self.g.data.xpos[self.trunk] + Rt @ (q + nloc * (self.r_ball + gap))

    def in_front(self, p, gap):
        """p moved forward (trunk x) until a hand ball there clears the chest: hands meet in front of the body."""
        Rt = self.g.data.xmat[self.trunk].reshape(3, 3)
        o = self.g.data.xpos[self.trunk]
        pt = Rt.T @ (p - o)
        pt[0] = max(pt[0], self.box_hi[0] + self.r_ball + gap)
        return o + Rt @ pt

    def points(self, side, q):
        """Elbow and hand ball positions (6,) and their Jacobian (6, 4) at arm joints q; the rest of the pose stays."""
        a, rob, data = self.arm[side], self.g.rob, self.g.data
        data.qpos[a["qadr"]] = q
        mujoco.mj_kinematics(rob, data)
        mujoco.mj_comPos(rob, data)
        p, J, jac = [], [], np.zeros((3, rob.nv))
        for b in (a["elbow"], a["ball"]):
            p.append(data.xpos[b].copy())
            mujoco.mj_jacBody(rob, data, jac, None, b)
            J.append(jac[:, a["dadr"]].copy())
        return np.concatenate(p), np.concatenate(J)

    def solve(self, side, target, q_ref, q0, reg, iters=25):
        """Arm joints putting the end ball at target, pulled toward q_ref (GMR's arm), from q0."""
        a, rob, data = self.arm[side], self.g.rob, self.g.data
        q = q0.copy()
        jac = np.zeros((3, rob.nv))
        for _ in range(iters):
            data.qpos[a["qadr"]] = q
            mujoco.mj_kinematics(rob, data)
            mujoco.mj_comPos(rob, data)
            err = target - data.xpos[a["ball"]]
            if np.linalg.norm(err) < 5e-4:
                break
            mujoco.mj_jacBody(rob, data, jac, None, a["ball"])
            Jq = jac[:, a["dadr"]]
            A = Jq.T @ Jq + (reg + 1e-4) * np.eye(4)
            dq = np.linalg.solve(A, Jq.T @ err + reg * (q_ref - q))
            q = np.clip(q + np.clip(dq, -0.2, 0.2), a["lo"], a["hi"])
        data.qpos[a["qadr"]] = q
        mujoco.mj_kinematics(rob, data)
        return q, float(np.linalg.norm(target - data.xpos[a["ball"]]))


def _smooth_window(ik: ArmIK, side: str, q: np.ndarray, weight: float, ends: tuple[bool, bool] = (True, True),
                   iters: int = 12) -> np.ndarray:
    """Arm joints (frames, 4) with small second differences whose elbow and hand stay near those of q (Gauss-Newton);
    the first / last two frames are fixed where ``ends`` says so (not at the clip's own start or end)."""
    n, a = len(q), ik.arm[side]
    goal = np.stack([ik.points(side, x)[0] for x in q])
    D = np.zeros((n - 2, n))
    for i in range(n - 2):
        D[i, i:i + 3] = 1, -2, 1
    S = weight * np.kron(D.T @ D, np.eye(4))
    free = np.arange(8 * ends[0], 4 * n - 8 * ends[1])
    x = q.copy()
    for _ in range(iters):
        H, b = S + 1e-3 * np.eye(4 * n), -S @ x.ravel()
        for t in range(n):
            p, J = ik.points(side, x[t])
            e, s = (goal[t] - p) / 0.02, J / 0.02  # 2 cm off costs 1
            H[4 * t:4 * t + 4, 4 * t:4 * t + 4] += s.T @ s
            b[4 * t:4 * t + 4] += s.T @ e
        dx = np.zeros(4 * n)
        dx[free] = np.linalg.solve(H[np.ix_(free, free)], b[free])
        x = np.clip(x + np.clip(dx.reshape(n, 4), -0.3, 0.3), a["lo"], a["hi"])
        if np.abs(dx).max() < 1e-3:
            break
    return x


def fix_swaps(motion: dict, ik: ArmIK, cfg: CleanCfg) -> tuple[dict, list[str]]:
    """Slow down fast arm-joint swaps (see the top of the file). Arms only, in the trunk's frame."""
    fps, dof, info = float(motion["fps"]), np.array(motion["dof_pos"], float), []
    n, pad = len(dof), round(cfg.swap_pad_s * fps)
    for side in ("left", "right"):
        cols = ik.arm[side]["cols"]
        fast = np.flatnonzero(np.abs(np.diff(dof[:, cols], axis=0)).max(1) > cfg.swap_step)
        spans: list[list[int]] = []
        for t in fast:
            a, b = max(0, t - pad), min(n, t + 2 + pad)
            if spans and a <= spans[-1][1]:
                spans[-1][1] = b
            else:
                spans.append([a, b])
        for a, b in spans:
            if b - a < 6:  # clips are >= 4 s: only a safety net
                continue
            ik.g.set_pose(np.zeros(3), np.array([0.0, 0, 0, 1]), dof[a])
            q = dof[a:b][:, cols]
            before = np.abs(np.diff(q, axis=0)).max()
            for weight in (3.0, 10.0, 30.0, 100.0, 300.0):  # as little smoothing as brings the step under the limit
                new = _smooth_window(ik, side, q, weight, (a > 0, b < n))
                after = np.abs(np.diff(new, axis=0)).max()
                if after <= cfg.swap_step:
                    break
            off = max(np.linalg.norm(ik.points(side, u)[0][3:] - ik.points(side, v)[0][3:]) for u, v in zip(new, q))
            if after < before:
                dof[a:b, cols] = new
                info.append(f"{side} {a / fps:.1f}-{b / fps:.1f}s step {before:.2f} -> {after:.2f} rad, hand moved {off * 100:.1f} cm")
    return {**motion, "dof_pos": dof}, info


def hand_contacts(motion: dict, g: Grounder, dists: dict, cfg: CleanCfg, ik: ArmIK | None = None) -> tuple[dict, dict]:
    fps = float(motion["fps"])
    n = len(motion["dof_pos"])
    ik = ik or ArmIK(g)
    if len(dists["hands"]) != n:
        raise ValueError(f"human clip has {len(dists['hands'])} frames, K1 clip {n}")
    # which contact each hand is in: hands together first, else the closer of thigh / torso
    masks = {"hands": contact_masks(dists["hands"], fps, cfg)}
    kind = {}
    for h in ("l", "r"):
        side = "left" if h == "l" else "right"
        cand = {p: contact_masks(dists[f"{h}_{p}"], fps, cfg) for p in ("thigh_l", "thigh_r", "torso")}
        k = np.full(n, "", dtype=object)
        for t in range(n):
            if masks["hands"][t]:
                k[t] = "hands"
                continue
            on = [p for p in cand if cand[p][t]]
            if on:
                k[t] = min(on, key=lambda p: dists[f"{h}_{p}"][t])
        # one kind per contact span (the most common): switching thigh <-> torso mid-contact jerked the arm
        on_idx = np.flatnonzero(np.diff(np.r_[0, (k != "").astype(int), 0]))
        for a, b in zip(on_idx[::2], on_idx[1::2]):
            vals, counts = np.unique(k[a:b].astype(str), return_counts=True)
            k[a:b] = vals[np.argmax(counts)]
        kind[side] = k
    weight = {}
    ramp = max(1, round(cfg.blend_s * fps))
    for side in ("left", "right"):
        on = (kind[side] != "").astype(float)
        weight[side] = uniform_filter1d(on, ramp + 1, mode="constant")  # linear ramp centred on each edge
        weight[side][weight[side] < 1e-6] = 0.0
        # hold the last kind through the blend-out so the target is defined while the weight fades
        last = ""
        for t in range(n):
            last = kind[side][t] or last
            if weight[side][t] > 0 and not kind[side][t]:
                kind[side][t] = last
        nxt = ""
        for t in range(n - 1, -1, -1):
            nxt = kind[side][t] or nxt
            if weight[side][t] > 0 and not kind[side][t]:
                kind[side][t] = nxt

    dof = np.array(motion["dof_pos"], float)
    # pass 1: each hand's contact target (full weight) and GMR's hand position, per frame
    star = {s: np.full((n, 3), np.nan) for s in ("left", "right")}
    ball = {s: np.full((n, 3), np.nan) for s in ("left", "right")}
    for t in range(n):
        if weight["left"][t] == 0 and weight["right"][t] == 0:
            continue
        g.set_pose(motion["root_pos"][t], motion["root_rot"][t], dof[t])
        p = {s: ik.ball(s) for s in ("left", "right")}
        for s in ("left", "right"):
            ball[s][t] = p[s]
            if weight[s][t] == 0:
                continue
            k = kind[s][t]
            if k == "hands":
                o = "right" if s == "left" else "left"
                mid_, d = ik.in_front((p[s] + p[o]) / 2, cfg.gap_m), p[s] - p[o]
                star[s][t] = mid_ + d / max(np.linalg.norm(d), 1e-6) * (ik.r_ball + cfg.gap_m / 2)
            elif k == "torso":
                star[s][t] = ik.torso_target(p[s], cfg.gap_m)
            else:
                star[s][t] = ik.thigh_target(p[s], "left" if k == "thigh_l" else "right", cfg.gap_m)
    # a contact is a small correction: a span needing a bigger move means GMR's arm is somewhere else entirely
    # (its arm-behind-the-body clips), where 4-joint IK swings the arm through the trunk. Leave those spans alone.
    dropped = []
    for s in ("left", "right"):
        on = weight[s] > 0
        edges = np.flatnonzero(np.diff(np.r_[0, on.astype(int), 0]))
        for a_, b_ in zip(edges[::2], edges[1::2]):
            move = np.nanmax(np.linalg.norm(star[s][a_:b_] - ball[s][a_:b_], axis=1))
            if move > cfg.max_move_m:
                sides = ("left", "right") if "hands" in set(kind[s][a_:b_]) else (s,)
                for s2 in sides:
                    weight[s2][a_:b_] = 0.0
                dropped.append(f"{s} {a_ / fps:.1f}-{b_ / fps:.1f}s ({move * 100:.0f} cm)")
    # pass 2: arm IK toward the blended targets
    new = dof.copy()
    q_prev = {s: dof[0, ik.arm[s]["cols"]].copy() for s in ("left", "right")}
    res_max, moved = {"left": 0.0, "right": 0.0}, {"left": 0.0, "right": 0.0}
    for t in range(n):
        if weight["left"][t] == 0 and weight["right"][t] == 0:
            for s in q_prev:
                q_prev[s] = dof[t, ik.arm[s]["cols"]]
            continue
        g.set_pose(motion["root_pos"][t], motion["root_rot"][t], dof[t])
        for s in ("left", "right"):
            w_s = weight[s][t]
            if w_s == 0:
                q_prev[s] = dof[t, ik.arm[s]["cols"]]
                continue
            target = (1 - w_s) * ball[s][t] + w_s * star[s][t]
            cols = ik.arm[s]["cols"]
            q, res = ik.solve(s, target, dof[t, cols], q_prev[s], cfg.arm_reg)
            new[t, cols] = q
            q_prev[s] = q
            res_max[s] = max(res_max[s], res * w_s)
            moved[s] = max(moved[s], float(np.linalg.norm(target - ball[s][t])))
    # low-pass the correction (not the motion): keeps GMR's own arm speed, no flicks at blend edges or
    # where the IK's spare (4th) degree of freedom turns the upper arm
    for s in ("left", "right"):
        cols = ik.arm[s]["cols"]
        new[:, cols] = dof[:, cols] + uniform_filter1d(new[:, cols] - dof[:, cols], max(1, round(cfg.delta_smooth_s * fps)),
                                                       axis=0, mode="nearest")
    spans = {}
    for s in ("left", "right"):
        k = kind[s]
        segs, t = [], 0
        while t < n:
            if weight[s][t] > 0.99:
                u = t
                while u + 1 < n and weight[s][u + 1] > 0.99 and k[u + 1] == k[t]:
                    u += 1
                segs.append(f"{k[t]} {t / fps:.1f}-{(u + 1) / fps:.1f}s")
                t = u + 1
            else:
                t += 1
        spans[s] = segs
    info = dict(contacts=spans, dropped=dropped, hand_move_cm={s: round(v * 100, 1) for s, v in moved.items()},
                hand_res_cm={s: round(v * 100, 1) for s, v in res_max.items()})
    return {**motion, "dof_pos": new}, info


# ------------------------------------------------------------------------------------------------ one clip

def clean_clip(src: Path, dst: Path, smplx_npz: Path, model_dir: Path, g: Grounder, cfg: CleanCfg,
               legs: bool = True, contacts: bool = True, ik: ArmIK | None = None,
               head_offset: float = 0.0) -> dict:
    with open(src, "rb") as f:
        motion = pickle.load(f)
    ik = ik or ArmIK(g)
    motion, swaps = fix_swaps(motion, ik, cfg)
    info: dict = {"swaps": swaps, "head_offset": round(head_offset, 4)}
    if head_offset:
        lo, hi = g.rob.jnt_range[mujoco.mj_name2id(g.rob, JOINT, "Head_Pitch")]
        col = [RENAME.get(j, j) for j in g.gmr_joints].index("Head_Pitch")
        motion["dof_pos"][:, col] = np.clip(motion["dof_pos"][:, col] - head_offset, lo, hi)
    if legs:
        motion, info["legs"] = clean_legs(motion, g, cfg)
    if contacts:
        dists = human_contact_distances(smplx_npz, model_dir)
        motion, info["hands"] = hand_contacts(motion, g, dists, cfg, ik)
    tmp = dst.with_name(dst.stem + ".tmp.pkl")
    with open(tmp, "wb") as f:
        pickle.dump(motion, f)
    tmp.replace(dst)
    dst.with_suffix(".json").write_text(json.dumps(info, indent=1))
    return info


def main() -> None:
    from ground_clip import DEFAULT_GMR_XML, DEFAULT_ROBOT_XML
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("clip", type=Path, help="GMR .pkl")
    ap.add_argument("--smplx", type=Path, required=True, help="the clip's SMPL-X npz (convert stage output)")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--model-dir", type=Path, default=b2g.DEFAULT_MODEL_DIR)
    ap.add_argument("--no-legs", action="store_true")
    ap.add_argument("--no-contacts", action="store_true")
    args = ap.parse_args()
    g = Grounder(DEFAULT_GMR_XML, DEFAULT_ROBOT_XML)
    out = args.out or args.clip.with_name(args.clip.stem + "_clean.pkl")
    info = clean_clip(args.clip, out, args.smplx, args.model_dir, g, CleanCfg(), not args.no_legs, not args.no_contacts)
    print(json.dumps(info, indent=1))
    print(f"-> {out}")


if __name__ == "__main__":
    main()

