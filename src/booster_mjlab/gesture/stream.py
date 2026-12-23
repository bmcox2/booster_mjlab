"""Streaming gesture motion: one session timeline of 50 Hz K1 reference frames (notes/plans/gesture_plan.md step 7).

``generate.py`` makes a whole reply at once, after it was spoken. Here motion is made **while the
conversation runs**: the timeline always holds a few seconds of idle ahead of "now", and each spoken
piece replaces the timeline from just before its audio plays. The tracker reads one frame per
control step (``live.py``).

What a frame is: joint positions, joint velocities, trunk orientation: all the policy observes of
the reference (``deploy.RefFrame``). No forward kinematics of the whole body, no Gate 1, no files.

How a plan (a few units in a row) is put on the timeline, ``MotionStream.place``:

1. **Stitch** at 50 fps straight from the units' source clips. A new unit is turned and moved so its
   trunk continues from the timeline's pose at its first frame, and crossfaded with what was there
   (the crossfade is centered on the seam when there is time, otherwise it starts at the earliest
   frame that may still change).
2. **Foot lock** on one stance for the whole session, fixed at start from the persona's typical
   stance (``generate.foot_lock`` uses one stance per reply). The stance frame (between the feet) is
   smoothed with a *trailing* 0.8 s average, which needs no future frames: replacing the timeline
   from frame f never changes what was sent before f.
3. Feet go to a fixed height with level soles, so ``ground_clip`` isn't needed.

Speech features are normalized with running statistics of the session's voice (``RunningFeatures``):
a 2 s piece is too short to z-score on its own.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import mujoco
import numpy as np

from booster_mjlab.gesture import audio as A
from booster_mjlab.gesture.analysis import strong_accents
from booster_mjlab.gesture.context import (
    HEAD,
    NAMED,
    POINT,
    ContextCfg,
    Modulation,
    RateLimiter,
    load_named,
)
from booster_mjlab.gesture.generate import (
    FPS,
    LEAD_S,
    GenCfg,
    Reply,
    Units,
    _heading,
    _load_pkl,
    _quat_mul,
    _sample,
    _slerp,
    _solve_leg_soft,
    _tool,
    _wrap,
    _yaw,
    _yaw_quat,
    candidates,
    search,
    segment,
)
from booster_mjlab.gesture.stage import (
    SHOULDER_Z,
    STYLES,
    GazePlan,
    Stage,
    move_frames,
    phrase_starts,
    point_pose,
)

LEAD = round(LEAD_S * FPS)  # frames the motion runs ahead of its audio


@dataclass
class StreamCfg:
    margin_s: float = 0.1
    """A new plan may only change frames this far past "now": the time until its first frames are
    published (features + search + stitch + the first chunk of foot lock: 30-50 ms), plus a little."""
    cancel_margin_s: float = 0.25
    """Barge-in (``interrupt``): idle takes over this far past now. Longer than ``margin_s``: the plan (idle search,
    stitch, first foot-lock chunk) took ~80 ms on the laptop and will be slower on the robot's Orin, and a quarter
    second of the old gesture before easing into idle isn't noticeable."""
    publish_chunk_s: float = 0.5
    idle_chunk_s: float = 2.0
    """Idle is planned in chunks of this length (~50 ms each: a piece that arrives meanwhile waits)."""
    stance_smooth_s: float = 0.8
    min_piece_s: float = 0.4
    """A piece with less than this left to gesture (it arrived late) gets no motion of its own."""
    blind_activity: float = 0.3
    """Pre-start (text known, audio not): pick units about this lively (sd above the take's mean)."""
    max_residual_m: float = 0.005
    stance_samples: int = 300
    context: ContextCfg = field(default_factory=ContextCfg)
    """Context gestures: tags from the speech loop (named gestures, emphasis, mood)."""


class RunningFeatures:
    """``analysis.recording_features`` for pieces of one voice arriving one at a time: loudness and
    onset strength are z-scored with the mean and spread of all speech heard so far this session."""

    def __init__(self) -> None:
        self.n = 0
        self.s = np.zeros(2)
        self.ss = np.zeros(2)

    def __call__(self, x: np.ndarray, rate: int = 16000) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        hop = rate / FPS
        n = max(1, int(len(x) / hop))
        # Silence around the piece, as in a whole reply: the speech mask measures loudness against
        # the quietest 5% of the recording, and a piece that is all voice has no quiet part.
        k = round(0.3 * FPS)
        pad = np.zeros(round(k * hop))
        raw = A.speech_features(np.concatenate([pad, x, pad]), rate, FPS)[k:k + n]
        loud, onset, voiced, pitch, speech = (raw[:, j].astype(np.float64) for j in range(5))
        onset = np.log1p(onset)
        sp = speech > 0 if np.any(speech > 0) else np.ones(n, bool)
        v = np.stack([loud[sp], onset[sp]], 1)
        self.n += len(v)
        self.s += v.sum(0)
        self.ss += (v ** 2).sum(0)
        mean = self.s / self.n
        sd = np.sqrt(np.maximum(self.ss / self.n - mean ** 2, 0.0)) + 1e-9
        feats = np.zeros((n, 5))
        feats[:, 0] = (loud - mean[0]) / sd[0]
        feats[:, 1] = (onset - mean[1]) / sd[1]
        feats[:, 2] = voiced
        feats[:, 4] = speech
        p = np.where(pitch != 0, pitch, np.nan)
        ok = ~np.isnan(p)
        if ok.sum() >= 2:
            p = np.interp(np.arange(n), np.flatnonzero(ok), p[ok])
        feats[:, 3] = np.where(speech > 0, np.nan_to_num(p), 0.0)
        return feats, (pitch != 0) & (voiced > 0), pitch


class MotionStream:
    """The session timeline. One planner thread calls ``extend_idle`` / ``speak`` / ``pre_start``;
    any thread may call ``frame`` (the control loop). Frame k is the reference at k / 50 s after the
    session clock started."""

    def __init__(self, units: Units, joint_names: list[str], gen: GenCfg, cfg: StreamCfg | None = None, seed: int = 0):
        self.units, self.gen, self.cfg = units, gen, cfg or StreamCfg()
        self.rng = np.random.default_rng(seed)
        gc = _tool("ground_clip")
        self.g = gc.Grounder(gc.DEFAULT_GMR_XML, gc.DEFAULT_ROBOT_XML)
        gmr = [gc.RENAME.get(n, n) for n in self.g.gmr_joints]
        self.to_policy = np.array([gmr.index(n) for n in joint_names])  # policy joint -> dof_pos column
        self.features = RunningFeatures()
        self.cache: dict = {}
        self.used: dict[int, int] = {}  # unit -> frame it last started at
        self.uses: dict[int, int] = {}  # unit -> times placed this session (GenCfg.w_usage)
        self.lock = threading.Lock()
        self.n = 0  # frames planned (planner thread)
        self.n_pub = 0  # frames the control loop may read
        self.starved = 0
        self.last_piece = None
        self.q_good: dict[str, np.ndarray] = {}
        self.lock_fails = 0
        self._a: dict[str, np.ndarray] = {}
        for name, width in (("raw_pos", 3), ("raw_rot", 4), ("raw_dof", 22), ("smid", 2), ("out_dof", 22), ("out_rot", 4), ("out_pos", 3),
                            ("jp", 22), ("jv", 22), ("aq", 4)):
            self._a[name] = np.zeros((4096, width))
        self._a["syaw"] = np.zeros(4096)
        self._a["leg"] = np.zeros((4096, 2))  # hip-to-foot distance of the stitched pose, per side
        m = self.g.rob
        m_data = self.g.data
        self.g.set_pose(np.zeros(3), np.array([0.0, 0.0, 0.0, 1.0]), np.zeros(22))
        self.hip_local = {}  # hip joint position in the trunk frame (fixed: the hip is on the trunk)
        for side in self.g.feet:
            j = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{side.title()}_Hip_Pitch")
            self.hip_local[side] = m_data.xanchor[j].copy()
        self._a["unit"] = np.full(4096, -1)
        self._a["kind"] = np.zeros(4096, np.int8)  # 0 idle, 1 speaking, 2 pre-start
        # Context gestures (gesture/context.py): rate rules, mood, head / arm-size modulation applied at
        # publish time, and named-gesture units (excluded from beat retrieval, forced onto tagged words).
        self.ctx = self.cfg.context
        self.limiter = RateLimiter(self.ctx)
        self.mod = Modulation()
        self.style_name, self.style = "conversation", STYLES["conversation"]
        self.gaze = GazePlan(self.mod.gaze, seed)
        self.point_side, self.point_q = "left", None  # near arm and its pointing pose (policy order of that arm)
        self.mood = "neutral"
        self.last_tags: list[dict] = []
        self.protect_until = 0  # frames before this belong to a placed named gesture: a later piece starts after it
        self.rest: np.ndarray | None = None  # arm rest pose (policy order) for the amplitude gain
        self.arm_idx = np.array([i for i, n in enumerate(joint_names) if "Shoulder" in n or "Elbow" in n])
        self.joint_names = list(joint_names)
        self.head_idx = np.array([joint_names.index("Head_Yaw"), joint_names.index("Head_Pitch")])
        self.arms = {s: np.array([joint_names.index(f"{s.title()}_{j}") for j in
                                  ("Shoulder_Pitch", "Shoulder_Roll", "Elbow_Pitch", "Elbow_Yaw")]) for s in ("left", "right")}
        jid = [mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n) for n in joint_names]
        self.limits = np.array([m.jnt_range[j] for j in jid]) + np.array([0.02, -0.02])
        self.named_units: dict[str, list[int]] = {}
        if self.ctx.enabled:
            for tag, variants in load_named(self.ctx.named_file).items():
                for v in variants:
                    try:
                        self.named_units.setdefault(tag, []).append(units.add_named(tag, v))
                    except Exception as e:  # a missing clip must not stop the service
                        print(f"[stream] named gesture {tag} variant skipped: {e}")
            units.__dict__.pop("_lib_arrays", None)  # ~300 MB, only needed while adding them
        self._calibrate_stance()

    # ------------------------------------------------------------------------------------ set-up

    def _allowed(self) -> np.ndarray:
        u = self.units
        ok = (u.side_shift <= self.gen.max_side_shift) & ~u.named
        if self.gen.speaker:
            ok &= u.speaker == self.gen.speaker
        if self.gen.speakers:
            ok &= np.isin(u.speaker, list(self.gen.speakers))
        return ok

    def _feet(self) -> dict:
        d = self.g.data
        return {s: (d.xpos[f["body"]].copy(), d.xmat[f["body"]].reshape(3, 3).copy()) for s, f in self.g.feet.items()}

    @staticmethod
    def _stance(feet: dict) -> tuple[np.ndarray, float]:
        """The stance frame of one pose: the point between the feet, x forward (perpendicular to the
        line from the right foot to the left)."""
        l, r = feet["left"][0][:2], feet["right"][0][:2]
        across = l - r
        return (l + r) / 2, float(np.arctan2(across[1], across[0]) - np.pi / 2)

    @staticmethod
    def _rot(q: np.ndarray) -> np.ndarray:
        """Rotation matrix of an x y z w quaternion."""
        x, y, z, w = q
        return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                         [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                         [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])

    def _calibrate_stance(self) -> None:
        """The session's stance: each foot's median position and heading in the stance frame, and its
        height, over a sample of the persona's units (their source clips are grounded, feet flat)."""
        u = self.units
        pool = np.flatnonzero(self._allowed())
        pick = self.rng.choice(pool, size=min(self.cfg.stance_samples, len(pool)), replace=False)
        xy = {s: [] for s in self.g.feet}
        yaw = {s: [] for s in self.g.feet}
        z = {s: [] for s in self.g.feet}
        for i in pick:
            clip = _load_pkl(str(u.source[u.clip[i]]), self.cache)
            pos, rot, dof = _sample(clip, np.array([u.a[i] / FPS]))
            self.g.set_pose(pos[0], rot[0], dof[0])
            feet = self._feet()
            mid, sy = self._stance(feet)
            c, s_ = np.cos(-sy), np.sin(-sy)
            for s, (p, R) in feet.items():
                d = p[:2] - mid
                xy[s].append([c * d[0] - s_ * d[1], s_ * d[0] + c * d[1]])
                yaw[s].append(_wrap(_heading(R) - sy))
                z[s].append(p[2])
        self.canon = {s: np.median(xy[s], axis=0) for s in xy}
        self.canon_yaw = {s: float(np.angle(np.mean(np.exp(1j * np.array(yaw[s]))))) for s in yaw}
        self.foot_z = {s: float(np.median(z[s])) for s in z}

    def _grow(self, n: int) -> None:
        cap = len(self._a["syaw"])
        if n <= cap:
            return
        new = max(n, 2 * cap)
        with self.lock:  # the control loop reads jp / jv / aq
            for k, v in self._a.items():
                w = np.zeros((new, *v.shape[1:]), v.dtype)
                w[:cap] = v
                self._a[k] = w

    # ------------------------------------------------------------------------------------ stitching

    @staticmethod
    def _frames(piece: tuple, f: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """A placed unit's pose at timeline frames f (also before its start and past its end: the
        source clip's neighbouring frames, held at the clip's ends)."""
        clip, f0, ua, stretch, dyaw, Rz, offset = piece
        pos, rot, dof = _sample(clip, ua + (np.asarray(f) - f0) / FPS / stretch)
        pos = np.column_stack([pos[:, :2] @ Rz.T + offset, pos[:, 2]])
        rot = _quat_mul(np.repeat(_yaw_quat(dyaw)[None], len(pos), 0), rot)
        return pos, rot, dof

    def _extend(self, upto: int) -> None:
        """Continue the last unit past its end (for crossfades and gaps)."""
        if upto <= self.n:
            return
        self._grow(upto)
        f = np.arange(self.n, upto)
        a = self._a
        a["raw_pos"][f], a["raw_rot"][f], a["raw_dof"][f] = self._frames(self.last_piece, f)
        a["unit"][f], a["kind"][f] = a["unit"][self.n - 1], a["kind"][self.n - 1]
        self.n = upto

    def place(self, segs: list[tuple[int, int]], chosen: list[int], earliest: int, kind: int,
              spans: list | None = None) -> dict:
        """Put units on the timeline: ``segs`` are frame ranges in a row, and everything from the
        first one on is replaced. Frames before ``earliest`` stay as they are. Returns what changed.
        ``spans`` (optional, per segment): ``(start in the source clip (s), stretch)`` instead of the
        unit's own start and the stretch that fits it to the segment (named gestures: played at their
        own speed, starting a little before or after their cut)."""
        t0 = time.perf_counter()
        u, a, gen = self.units, self._a, self.gen
        dirty = None
        for s_i, ((fa, fb), i) in enumerate(zip(segs, chosen)):
            clip = _load_pkl(str(u.source[u.clip[i]]), self.cache)
            ua = u.a[i] / FPS
            stretch = (fb - fa) / u.length[i]
            if spans and spans[s_i] is not None:
                ua, stretch = spans[s_i]
            p0, r0, d0 = _sample(clip, np.array([ua]))
            self._grow(fb)
            if self.n == 0:  # the very first unit: at the origin, facing +x
                dyaw = -_yaw(r0[0])
                c, s = np.cos(dyaw), np.sin(dyaw)
                Rz = np.array([[c, -s], [s, c]])
                piece = (clip, fa, ua, stretch, dyaw, Rz, -Rz @ p0[0, :2])
                f = np.arange(fa, fb)
                a["raw_pos"][f], a["raw_rot"][f], a["raw_dof"][f] = self._frames(piece, f)
                w0 = fa
                dirty = fa if dirty is None else dirty
            else:
                before = self.n
                self._extend(fa + 1)
                dyaw = _yaw(a["raw_rot"][fa]) - _yaw(r0[0])
                c, s = np.cos(dyaw), np.sin(dyaw)
                Rz = np.array([[c, -s], [s, c]])
                piece = (clip, fa, ua, stretch, dyaw, Rz, a["raw_pos"][fa, :2] - Rz @ p0[0, :2])
                # Crossfade long enough that no joint moves faster than max_seam_speed because of it.
                d = np.abs(a["raw_dof"][fa] - d0[0]).max()
                T = float(np.clip(1.5 * d / gen.max_seam_speed, gen.crossfade_s, min(gen.max_crossfade_s, (fb - fa) / FPS)))
                h = max(1, round(T / 2 * FPS))
                w0 = min(max(fa - h, earliest, 1), fa)
                w1 = min(w0 + 2 * h, fb)
                self._extend(w1)
                f = np.arange(w0, fb)
                pos, rot, dof = self._frames(piece, f)
                m = f < w1
                w = (f[m] - w0 + 1) / (w1 - w0 + 1)
                w = (w * w * (3 - 2 * w))[:, None]
                pos[m] = (1 - w) * a["raw_pos"][f[m]] + w * pos[m]
                dof[m] = (1 - w) * a["raw_dof"][f[m]] + w * dof[m]
                rot[m] = _slerp(a["raw_rot"][f[m]], rot[m], w[:, 0])
                a["raw_pos"][f], a["raw_rot"][f], a["raw_dof"][f] = pos, rot, dof
                dirty = min(w0, before) if dirty is None else min(dirty, w0)
            a["unit"][fa:fb], a["kind"][fa:fb] = i, kind
            self.n, self.last_piece = fb, piece
            self.used[int(i)] = fa
            self.uses[int(i)] = self.uses.get(int(i), 0) + 1
        t_stitch = time.perf_counter() - t0
        # Foot lock is the slow part (~0.7 ms per frame), so the control loop gets the plan half a
        # second of motion at a time: the first frames are out ~20 ms after stitching, and the rest
        # is locked ~30x faster than it plays.
        first_publish = None
        step = round(self.cfg.publish_chunk_s * FPS)
        for lo in range(dirty, self.n, step):
            hi = min(lo + step, self.n)
            self._foot_lock(lo, hi)
            self._publish(lo, hi)
            first_publish = first_publish or time.monotonic()
        return {"first_frame": int(dirty), "start_frame": int(segs[0][0]), "end_frame": int(self.n),
                "units": [int(i) for i in chosen], "stitch_s": t_stitch, "first_publish": first_publish,
                "foot_lock_s": time.perf_counter() - t0 - t_stitch}

    # ------------------------------------------------------------------------------------ foot lock

    def _foot_lock(self, lo: int, n: int) -> None:
        """Frames lo..n-1 of the stitched motion onto the session's stance (see the module docstring)."""
        a, g = self._a, self.g
        sides = list(g.feet)
        for f in range(lo, n):
            g.set_pose(a["raw_pos"][f], a["raw_rot"][f], a["raw_dof"][f])
            feet = self._feet()
            mid, yaw = self._stance(feet)
            a["smid"][f] = mid
            R = self._rot(a["raw_rot"][f])
            a["leg"][f] = [np.linalg.norm(feet[s][0] - (a["raw_pos"][f] + R @ self.hip_local[s])) for s in sides]
            a["syaw"][f] = yaw if f == 0 else a["syaw"][f - 1] + _wrap(yaw - a["syaw"][f - 1])
        w = max(1, round(self.cfg.stance_smooth_s * FPS))
        for f in range(lo, n):
            k = max(0, f - w + 1)
            yaw = a["syaw"][k:f + 1].mean()
            mid = a["smid"][k:f + 1].mean(axis=0)
            c, s = np.cos(-yaw), np.sin(-yaw)
            d = a["raw_pos"][f, :2] - mid
            pos = np.array([c * d[0] - s * d[1], s * d[0] + c * d[1], a["raw_pos"][f, 2]])
            rot = _quat_mul(_yaw_quat(-yaw), a["raw_rot"][f])[0]
            # Trunk height: keep each leg no longer than it was in the unit's own stance. A unit that
            # stood narrower with straight knees can't reach the session's stance from its own height
            # (knee at 0.03 rad, feet missing by 1.3 cm, legs held and then jumping at 11 rad/s).
            R = self._rot(rot)
            drop = -np.inf
            for j, side in enumerate(sides):
                hip = pos + R @ self.hip_local[side]
                r2 = ((hip[:2] - self.canon[side]) ** 2).sum()
                reach = np.sqrt(max(a["leg"][f, j] ** 2 - r2, 1e-6))
                drop = max(drop, (hip[2] - self.foot_z[side]) - reach)
            pos[2] -= float(np.clip(drop, -0.05, 0.05))
            g.set_pose(pos, rot, a["raw_dof"][f])
            out = a["raw_dof"][f].copy()
            for side in sides:
                foot = g.feet[side]
                cols = foot["leg_cols"]
                target = np.array([*self.canon[side], self.foot_z[side]])
                seeds = [a["out_dof"][f - 1, cols] if f else a["raw_dof"][f, cols], a["raw_dof"][f, cols]]
                if side in self.q_good:
                    seeds.append(self.q_good[side])
                q, res = None, np.inf
                for seed in seeds:  # the previous frame's legs first; fresh starts only if that fails
                    q2, r2 = _solve_leg_soft(g, foot, target, self.canon_yaw[side], seed)
                    if r2 < res:
                        q, res = q2, r2
                    if res <= self.cfg.max_residual_m:
                        break
                if res > self.cfg.max_residual_m:  # unreachable: hold the last good legs rather than jump
                    self.lock_fails += 1
                    q = self.q_good.get(side, seeds[0])
                else:
                    self.q_good[side] = q
                g.data.qpos[foot["leg_adr"]] = q
                out[cols] = q
            a["out_dof"][f] = out
            a["out_rot"][f], a["out_pos"][f] = rot, pos

    def _publish(self, lo: int, n: int) -> None:
        """Frames lo..n-1 to the control loop (and the velocity of frame lo - 1, which until now had no
        next frame to difference against)."""
        a = self._a
        k = max(lo - 1, 0)
        k0 = max(k - 1, 0)
        ctx = self._modulate(a["out_dof"][k0:n][:, self.to_policy], np.arange(k0, n))
        jp = ctx[k - k0:]
        jv = np.gradient(ctx, 1 / FPS, axis=0)[-len(jp):] if len(ctx) > 1 else np.zeros_like(jp)
        with self.lock:  # the control loop sees a plan all at once
            a["jp"][k:n], a["jv"][k:n] = jp, jv
            a["aq"][lo:n] = a["out_rot"][lo:n][:, [3, 0, 1, 2]]  # GMR x y z w -> w x y z
            self.n_pub = n

    def _modulate(self, jp: np.ndarray, frames: np.ndarray) -> np.ndarray:
        """Context modulation of published frames (policy order): arm amplitude around the rest pose,
        head offsets; clamped to the joint limits. A function of the frame number only."""
        gain, head = self.mod.at(frames)
        duck = self.mod.duck_level(frames)
        gaze = self.mod.gaze.at(frames)
        point = {s: m.at(frames)[:, 0] for s, m in self.mod.point.items()}
        gain = np.minimum(gain, self.ctx.max_gain)
        on = ((np.abs(gain) > 1e-6) | np.any(np.abs(head) > 1e-6, axis=1) | (duck > 1e-6)
              | np.any(np.abs(gaze) > 1e-6, axis=1) | (point["left"] > 1e-6) | (point["right"] > 1e-6))
        if not on.any():
            return jp
        self._calm()
        jp = jp.copy()
        ar, hd = self.arm_idx, self.head_idx
        sub = jp[on]
        w = duck[on][:, None]
        scale = (1 + gain[on])[:, None] * (1 - w * (1 - self.mod.duck_gain))  # body duck: smaller arm gestures
        sub[:, ar] = self.rest[ar] + scale * (sub[:, ar] - self.rest[ar])
        for side, pw in point.items():  # {point:screen}: this arm goes to the pose, the other one calms down
            p = pw[on][:, None]
            if self.point_q is None or not p.any():
                continue
            arm, other = self.arms[side], self.arms["right" if side == "left" else "left"]
            pose = self.point_q + self.ctx.point_life * (sub[:, arm] - self.rest[arm])
            sub[:, arm] = (1 - p) * sub[:, arm] + p * pose
            sub[:, other] = self.rest[other] + (1 - p * (1 - self.ctx.point_other_arm)) * (sub[:, other] - self.rest[other])
        g = gaze[on]
        sub[:, hd] *= 1 - g[:, 2:3] * (1 - self.ctx.gaze_own_head)  # a held gaze: less of the gesture's own head motion
        sub[:, hd] += g[:, :2] + head[on]
        if self.mod.head_hold is not None:  # body duck: the head eases to where it was and stays there
            sub[:, hd] = (1 - w) * sub[:, hd] + w * self.mod.head_hold
        cols = np.concatenate([ar, hd])
        sub[:, cols] = np.clip(sub[:, cols], self.limits[cols, 0], self.limits[cols, 1])
        jp[on] = sub
        return jp

    def _calm(self) -> np.ndarray:
        """The persona's calm pose: the idle planned at start (never modulated)."""
        if self.rest is None:
            self.rest = np.median(self._a["jp"][:max(1, min(self.n_pub, 250))], axis=0)
        return self.rest

    def duck(self, now_frame: int, on: bool, gain: float = 0.4, ramp_on_s: float = 0.15,
             ramp_off_s: float = 0.3) -> int:
        """Body duck (barge-in): the robot may be being interrupted, so it goes still. on: from ``margin_s`` past now,
        the arm gestures shrink to ``gain`` of their size around the calm pose and the head holds where it is, over
        ``ramp_on_s``. off: back to normal over ``ramp_off_s``. Applied at publish time like the mood (frames already
        planned are re-published). Returns the frame it starts at."""
        start = now_frame + round(self.cfg.margin_s * FPS)
        if on:
            self.mod.duck_gain = float(gain)
            with self.lock:
                k = min(max(start, 0), max(self.n_pub - 1, 0))
                self.mod.head_hold = self._a["jp"][k, self.head_idx].copy()
        self.mod.set_duck(start, (ramp_on_s if on else ramp_off_s) * FPS, 1.0 if on else 0.0)
        self.republish(start)
        return start

    def republish(self, lo: int) -> None:
        """Publish frames lo.. again (after the modulation changed for them)."""
        lo = max(1, lo)
        if lo < self.n_pub:
            self._publish(lo, self.n_pub)

    # ------------------------------------------------------------------------------------ presenter (stage.py)

    def set_style(self, name: str, now_frame: int, arm_gain: float | None = None, stage: Stage | None = None) -> int:
        """Switch how the body behaves (``stage.STYLES``) from ``margin_s`` past now. Returns the frame it starts at."""
        st = STYLES[name]
        start = now_frame + round(self.cfg.margin_s * FPS)
        self.style_name, self.style = name, st
        self.limiter.by_time = st.by_time
        self.mod.style_gain.to(start, FPS, (st.arm_gain if arm_gain is None else float(arm_gain)) - 1.0)
        self.gaze.on, self.gaze.hold = st.stage, not st.sweep
        self.gaze.drop_from(start)
        for m in self.mod.point.values():
            m.to(start, 0.7 * FPS, 0.0)
        if st.stage:
            self.gaze.stage = stage or Stage()
            yaw, up = self.gaze.stage.direction(self.gaze.stage.screen, SHOULDER_Z)
            self.point_side = "left" if yaw >= 0 else "right"
            lim = {n: tuple(self.limits[i]) for i, n in enumerate(self.joint_names)}
            q, off = point_pose(self.g.rob, self.point_side, yaw, up, lim,
                               dict(zip(self.joint_names, self._calm())))
            self.point_q = np.array([q[self.joint_names[i]] for i in self.arms[self.point_side]])
            if off > np.radians(10):
                print(f"[stream] the arm can't point straight at the screen ({np.degrees(off):.0f} deg off)")
            self.gaze.sweep(start)
        else:
            self.gaze.plan.clear()
            self.mod.gaze.to(start, 0.8 * FPS, np.zeros(3))
        self.republish(start)
        return start

    def _plan_point(self, word_frame: int, earliest: int) -> dict | str:
        """{point:screen}: the arm arrives just before its word, holds, and goes back. -> its frames, or why it can't."""
        c = self.ctx
        arrive = word_frame - round(c.stroke_lead_s * FPS)
        arm = self.arms[self.point_side]
        with self.lock:
            k = min(max(arrive - 40, 0), max(self.n_pub - 1, 0))
            d = np.abs(self.point_q - self._a["jp"][k, arm]).max()
        n = move_frames(d, c.point_speed, 0.5, 1.0)
        start = max(arrive - n, earliest)
        if start + n > word_frame + c.point_late_s * FPS:
            return "too_late"
        back = start + n + c.point_hold_s * FPS
        m = self.mod.point[self.point_side]
        m.to(start, n, 1.0)
        m.to(back, max(n, 0.7 * FPS), 0.0)
        return {"target_frame": int(round(start + n)), "window": [int(start), int(back + max(n, 0.7 * FPS))],
                "hold": [int(np.ceil(start + n)), int(back)], "look": max(start - 0.1 * FPS, earliest)}  # the eyes go first

    # ------------------------------------------------------------------------------------ context

    def _mood_ctx(self) -> dict:
        st = self.ctx.mood(self.mood)
        return {"activity": st.activity + self.style.activity, "stretch": st.stretch, "emotion": st.emotion, "w_mood": self.ctx.w_mood}

    def begin_reply(self, mood: str | None, now_frame: int) -> str:
        """A new reply starts: reset the per-reply limits and ease into its mood. Returns the mood used."""
        self.limiter.new_reply()
        if self.ctx.force_mood:
            mood = self.ctx.force_mood
        name = mood if (self.ctx.enabled and mood in self.ctx.moods) else "neutral"
        st = self.ctx.mood(name)
        start = now_frame + round(self.cfg.margin_s * FPS)
        if name != self.mood or name != "neutral":
            self.mod.set_mood(start, self.ctx.mood_ramp_s * FPS, st.gain, st.head_pitch)
            self.republish(start)
        self.mood = name
        return name

    def end_reply(self, end_frame: int, now_frame: int) -> None:
        """The reply finished playing: its mood fades back to neutral while listening."""
        if self.mood == "neutral":
            return
        start = max(end_frame, now_frame + round(self.cfg.margin_s * FPS))
        self.mod.set_mood(start, self.ctx.mood_decay_s * FPS, 1.0, 0.0)
        self.republish(start)
        self.mood = "neutral"

    def _pick_variant(self, tag: str, na_of, now: int) -> int | None:
        """The variant of a named gesture to play: not used recently, smoothest from what plays before it."""
        us = self.named_units.get(tag, [])
        if not us:
            return None
        u = self.units
        cost = []
        for i in us:
            na = na_of(i)
            prev = int(self._a["unit"][min(max(na, 1), self.n) - 1]) if self.n else -1
            c = float(u.transition(np.array([prev]), np.array([i]))[0]) / u.trans_scale if prev >= 0 else 0.0
            c += 10.0 * (now - self.used.get(int(i), -10 ** 9) < self.gen.reuse_gap_s * FPS)
            cost.append(c + self.rng.uniform(0, 0.3))
        return us[int(np.argmin(cost))]

    def _plan_named(self, tag: str, stroke: int, start_min: int) -> dict | str:
        """Window of a named gesture whose stroke lands at timeline frame ``stroke``, or why it can't."""
        u, c = self.units, self.ctx
        i = self._pick_variant(tag, lambda j: stroke - int(u.stroke[j]), stroke)
        if tag == "wave" and self.style.stage and i is not None and stroke - int(u.stroke[i]) < start_min:
            # A talk opens with "Hi": no time for the quick wave's run-up, and cut short it is only a hand slammed down.
            # The long ones are up in half the time and wave on while the sentence goes on.
            whole = [j for j in self.named_units.get("wave:long", []) if stroke - int(u.stroke[j]) >= start_min]
            i = min(whole or [i], key=lambda j: int(u.length[j]))
        if i is None:
            return "no_units"
        na = stroke - int(u.stroke[i])
        nb = na + int(u.length[i])
        skip = 0
        if na < start_min:  # too late for the whole preparation: start part-way in, if enough is left
            if stroke - start_min < round(c.min_prep_s * FPS):
                return "too_late"
            skip, na = start_min - na, start_min
        return {"unit": int(i), "na": int(na), "nb": int(nb), "skip": int(skip), "stroke": int(stroke)}

    def _insert_named(self, segs, ctxs, plan: dict, piece_end: int):
        """Re-cut the piece's segments around a named gesture's window: beat segments before and after
        it, the gesture itself in between (played at its own speed). Slivers shorter than ``min_gap_s``
        are absorbed (into the neighbour, or the gesture extends into its own clip's frames)."""
        gap = round(self.ctx.min_gap_s * FPS)
        u = self.units
        na, nb, i = plan["na"], plan["nb"], plan["unit"]
        before, bctx = [], []
        for (a, b), cx in zip(segs, ctxs):
            if a < na:
                before.append((a, min(b, na)))
                bctx.append(cx)
        pre = 0
        if before and before[-1][1] - before[-1][0] < gap:
            if len(before) >= 2:
                before[-2] = (before[-2][0], na)
                before.pop()
                bctx.pop()
            else:
                pre = na - before[-1][0]
                before.pop()
                bctx.pop()
        after, actx = [], []
        for (a, b), cx in zip(segs, ctxs):
            if b > nb:
                after.append((max(a, nb), b))
                actx.append(cx)
        end = nb
        if after and after[0][1] - after[0][0] < gap:
            if len(after) >= 2:
                after[1] = (nb, after[1][1])
                after.pop(0)
                actx.pop(0)
            else:
                end = after[0][1]
                after, actx = [], []
        ua = (u.a[i] + plan["skip"] - pre) / FPS
        new = before + [(na - pre, end)] + after
        nctx = bctx + [None] + actx
        spans = [None] * len(before) + [(ua, 1.0)] + [None] * len(after)
        if end > piece_end:
            self.protect_until = max(self.protect_until, end)
        return new, nctx, spans

    def _emph_gain(self) -> float:
        """The style's, unless this session's settings say otherwise."""
        base = STYLES["conversation"].emph_gain
        return self.ctx.emph_gain + self.style.emph_gain - base

    def _emph(self, word_s: tuple[float, float], acc: np.ndarray, play_frame: int) -> int:
        """Timeline frame where an emphasized word's stroke should land: its first strong accent (the
        stressed syllable is usually early), else 30% into the word."""
        wa = round(word_s[0] * FPS)
        wb = max(round(word_s[1] * FPS), wa + 1)
        inside = acc[(acc >= wa - 3) & (acc <= wb)]
        return play_frame + (int(inside[0]) if len(inside) else int(wa + 0.3 * (wb - wa)))

    # ------------------------------------------------------------------------------------ planning

    def _choose(self, cands: list[np.ndarray], costs: list[np.ndarray], segs: list[tuple[int, int]]) -> list[int]:
        """``generate.search`` with the timeline's history: the unit playing at the first frame is
        fixed (transition cost into the first segment), and units used in the last ``reuse_gap_s``
        are out."""
        u, gen = self.units, self.gen
        costs = [c.copy() for c in costs]
        if self.n:
            prev = int(self._a["unit"][min(segs[0][0], self.n) - 1])
            costs[0] += gen.w_transition * u.transition(np.array([prev]), cands[0]) / u.trans_scale
        gap = gen.reuse_gap_s * FPS
        for s, (fa, _) in enumerate(segs):
            costs[s] += 1e6 * np.array([fa - self.used.get(int(i), -10 ** 9) < gap for i in cands[s]])
            if gen.w_usage:
                costs[s] += gen.w_usage * np.log1p([self.uses.get(int(i), 0) for i in cands[s]])
        return search(u, cands, costs, gen, [fa / FPS for fa, _ in segs])

    def _successors(self, prev_cands: np.ndarray | None, start: int) -> np.ndarray | None:
        """``GenCfg.continuations``: the natural successors (next unit in the same recording) of the previous
        segment's candidates, or of the unit playing just before ``start`` for the first segment."""
        if not self.gen.continuations:
            return None
        if prev_cands is None:
            if not self.n:
                return None
            prev_cands = np.array([int(self._a["unit"][min(start, self.n) - 1])])
        prev_cands = prev_cands[(prev_cands >= 0) & (prev_cands < len(self.units.next))]
        nxt = self.units.next[prev_cands]
        return np.unique(nxt[nxt >= 0])

    def extend_idle(self, earliest: int = 0, start: int | None = None) -> dict:
        """Add one chunk of idle (listening) motion at the end of the timeline (or from frame ``start``:
        everything planned after it is replaced, see ``interrupt``)."""
        t0 = time.perf_counter()
        k = max(1, round(self.cfg.idle_chunk_s / self.gen.idle_seg_s))
        a0 = self.n if start is None else start
        cuts = np.linspace(a0, a0 + round(self.cfg.idle_chunk_s * FPS), k + 1).round().astype(int)
        segs = list(zip(cuts[:-1].tolist(), cuts[1:].tolist()))
        cc = []
        for a, b in segs:
            cc.append(candidates(self.units, None, (0, b - a), self.gen, self.rng, idle=True,
                                 extra=self._successors(cc[-1][0] if cc else None, a)))
        chosen = self._choose([c[0] for c in cc], [c[1] for c in cc], segs)
        t_search = time.perf_counter() - t0
        if self.gaze.on:  # nobody speaks: the gaze still wanders, more slowly
            self.gaze.fill([a for a, _ in segs if a > earliest], [], [], slow=1.5)
        return {**self.place(segs, chosen, earliest, 0), "search_s": t_search}

    def interrupt(self, now_frame: int) -> dict | None:
        """Barge-in: the reply was cut off. From ``cancel_margin_s`` past now, the planned speaking motion is replaced
        by idle (crossfaded from the motion playing there, like any new plan); named gestures and head / arm
        events that haven't started are dropped. Frames before the cut stay as they are (the control loop
        may already have read them). None if nothing is planned past the cut."""
        cut = now_frame + round(self.cfg.cancel_margin_s * FPS)
        if cut >= self.n:
            return None
        self.protect_until = min(self.protect_until, cut)
        self.mod.drop_after(cut)
        self.gaze.drop_from(cut)
        self.limiter.forget_after(cut / FPS)
        return {**self.extend_idle(earliest=cut, start=cut), "cut_frame": int(cut)}

    def speak(self, audio: np.ndarray, words: list[tuple[str, float, float]], play_frame: int, now_frame: int,
              tags: list[dict] | None = None) -> dict | None:
        """Motion for one spoken piece: 16 kHz ``audio`` whose first sample plays at timeline frame
        ``play_frame``. The motion belongs ``LEAD`` frames earlier; whatever of it lies before
        now + margin is skipped (``late_frames``). None if too little is left.

        ``tags``: context tags of this piece, each ``{tag, word, start, end}`` (seconds into the piece's
        audio, from the TTS word times). Kept or dropped per the rate rules; the result's ``tags``
        says which and why."""
        t0 = time.perf_counter()
        c = self.ctx
        feats, voiced, pitch = self.features(audio)
        n = len(feats)
        f0 = play_frame - LEAD
        earliest = now_frame + round(self.cfg.margin_s * FPS)
        start_min = max(earliest, self.protect_until)
        r = max(0, start_min - f0)
        if n - r < round(self.cfg.min_piece_s * FPS):
            if tags:
                self.last_tags = [{**t, "dropped": "piece_too_late"} for t in tags]
            return None
        acc = strong_accents(feats, FPS)
        sub = Reply(None, feats[r:], voiced[r:], pitch[r:], acc[acc >= r] - r,
                    [(w, s - r / FPS, e - r / FPS) for w, s, e in words if s >= r / FPS], (n - r) / FPS)
        rel = segment(sub, self.gen)
        base = f0 + r  # timeline frame of rel frame 0
        segs = [(base + a, base + b) for a, b in rel]
        ctxs = [self._mood_ctx() for _ in segs]
        log, plan, piece_named = [], None, 0
        lead = round(GazePlan.LEAD_S * FPS)
        changed = f0 + n  # first frame the gaze or a point changes
        looks = []
        if self.gaze.on:  # what idle planned for the time this piece now takes
            changed = max(play_frame - lead, earliest)
            self.gaze.drop_from(changed)
        for tg in tags or []:
            tag = str(tg.get("tag", ""))
            if tag.startswith("slide:"):
                continue  # the viewer's
            ws = float(tg.get("start", 0.0))
            we = float(tg.get("end", ws + 0.3))
            word_frame = play_frame + round(ws * FPS)  # when the word is heard
            rec = {k: tg.get(k) for k in ("tag", "word", "text")}
            rec["word_frame"] = int(word_frame)
            where, _, target = tag.partition(":")
            if where in ("look", "turn", "walk") or tag == POINT and not self.gaze.on:
                if not self.gaze.on:
                    rec["dropped"] = "not_presenting"
                elif where == "walk":
                    rec["dropped"] = "cannot_walk_yet"  # plan S4
                else:  # until it can turn its body (S4), a turn is a look
                    looks.append((max(word_frame - lead, earliest), target, None))
                    rec.update(kept=True, target_frame=int(looks[-1][0]))
                log.append(rec)
                continue
            why = self.limiter.check(tag, word_frame / FPS, piece_named)
            if why is None and tag == "emph":
                target = self._emph((ws, we), acc, play_frame)
                s_i = next((j for j, (a, b) in enumerate(segs) if a <= target < b), None)
                if target < start_min + round(c.min_prep_s * FPS) or s_i is None:
                    why = "too_late" if target < start_min + round(c.min_prep_s * FPS) else "outside_piece"
                else:
                    cx = ctxs[s_i]
                    cx["activity"] = cx.get("activity", 0.0) + c.emph_activity
                    cx["accents"] = [target - base]
                    cx["timing_mult"] = c.emph_timing_mult
                    cx["reach_w"] = c.emph_reach_w
                    if s_i > 0:
                        ctxs[s_i - 1]["activity"] = ctxs[s_i - 1].get("activity", 0.0) + c.emph_before_activity
                    if s_i + 1 < len(segs):
                        ctxs[s_i + 1]["activity"] = ctxs[s_i + 1].get("activity", 0.0) + c.emph_after_activity
                    self.mod.add("gain", target, self._emph_gain(), 2 * c.emph_gain_s * FPS)
                    self.mod.add("dip", target, c.emph_head_dip, c.emph_head_dip_s * FPS)
                    rec["target_frame"] = int(target)
            elif why is None and tag in HEAD:
                length = (c.nod_s if tag == "nod" else c.shake_s) * FPS
                center = max(word_frame, earliest + length / 4)  # a head gesture may start a little late
                if center - word_frame > round(0.3 * FPS):
                    why = "too_late"
                else:
                    amp = c.nod_amp if tag == "nod" else c.shake_amp
                    self.mod.add(tag, center, amp, length)
                    rec["target_frame"] = int(center)
            elif why is None and tag == POINT:
                got = self._plan_point(word_frame, earliest)
                if isinstance(got, str):
                    why = got
                else:
                    look = got.pop("look")
                    looks.append((look, "point", got["hold"][1]))
                    changed = min(changed, look)
                    piece_named += 1
                    rec.update(got)
            elif why is None and tag in NAMED:
                stroke = word_frame - round(c.stroke_lead_s * FPS)
                near = play_frame + acc
                near = near[np.abs(near - stroke) <= round(c.snap_s * FPS)]
                if len(near):
                    stroke = int(near[np.argmin(np.abs(near - stroke))])
                got = self._plan_named(tag, stroke, start_min)
                if isinstance(got, str):
                    why = got
                else:
                    plan = {**got, "tag": tag}
                    piece_named += 1
                    rec.update(target_frame=int(stroke), unit=got["unit"], window=[got["na"], got["nb"]])
            if why is None:
                self.limiter.commit(tag, word_frame / FPS)
                rec["kept"] = True
            else:
                rec["dropped"] = why
            log.append(rec)
        if self.gaze.on:
            at = [play_frame + round(s * FPS) - lead for _, s, _ in words]
            phrases = [play_frame - lead] + [play_frame + round(s * FPS) - lead for s in phrase_starts(words)]
            self.gaze.fill([f for f in phrases if f >= earliest], [f for f in at if f >= earliest], looks)
        spans = None
        if plan is not None:
            segs, ctxs, spans = self._insert_named(segs, ctxs, plan, f0 + n)
        t_feat = time.perf_counter() - t0
        cands, costs = [], []
        for (a, b), cx in zip(segs, ctxs):
            if cx is None:  # the named gesture: forced
                cands.append(np.array([plan["unit"]]))
                costs.append(np.zeros(1))
                continue
            got = candidates(self.units, sub, (a - base, b - base), self.gen, self.rng, ctx=cx,
                             extra=self._successors(cands[-1] if cands else None, a))
            cands.append(got[0])
            costs.append(got[1])
        chosen = self._choose(cands, costs, segs)
        t_search = time.perf_counter() - t0 - t_feat
        for rec in log:  # where the chosen unit's stroke really sits (emphasis: should be on the accent)
            if rec.get("tag") == "emph" and rec.get("kept"):
                f = rec["target_frame"]
                s_i = next((j for j, (a, b) in enumerate(segs) if a <= f < b), None)
                if s_i is not None:
                    a, b = segs[s_i]
                    i = chosen[s_i]
                    st = self.units.strokes[i]
                    st = st[~np.isnan(st)] * (b - a) / self.units.length[i] + a
                    if len(st):
                        rec["planned_stroke_frame"] = int(round(st[np.argmin(np.abs(st - f))]))
                    rec["unit"] = int(i)
        self.last_tags = log
        placed = self.place(segs, chosen, earliest, 1, spans)
        if changed < placed["first_frame"]:  # the head or the arm starts before the new motion does
            self.republish(int(changed))
        return {**placed, "features_s": t_feat, "search_s": t_search,
                "late_frames": int(r), "ideal_start_frame": int(f0), "accents": int(len(acc)), "tags": log,
                "mood": self.mood}

    # When the first words exist but aren't voiced yet, tags on them get estimated times (the real word times
    # come with the piece, too late): the voice starts ``voice_delay_s`` after the pre-start motion (measured
    # per reply by ``gesture live``, ``note_voice_delay``: Cartesia ~0.25 s, Kokoro ~0.5 s; median of the last 5)
    # and runs ~0.28 s per word.
    WORD_S = 0.28
    PRE_START_WORDS = 4  # named / head tags on words 0..4 are placed at pre-start

    def note_voice_delay(self, seconds: float) -> None:
        self._delays = (getattr(self, "_delays", []) + [float(seconds)])[-5:]

    @property
    def voice_delay_s(self) -> float:
        d = getattr(self, "_delays", [])
        return float(np.median(d)) if d else 0.3

    def _blind(self, a: int, b: int, allowed: np.ndarray, st) -> tuple[np.ndarray, np.ndarray]:
        """Candidates for a segment chosen without audio: fairly lively units (mood-shifted)."""
        u, gen = self.units, self.gen
        stretch = (b - a) / u.length
        idx = np.flatnonzero(allowed & (np.abs(np.log(stretch)) <= np.log1p(gen.max_stretch)))
        if len(idx) < gen.k:
            idx = np.flatnonzero(allowed)[np.argsort(np.abs(np.log(stretch[allowed])))[: gen.k * 4]]
        cost = (gen.w_activity * np.abs(u.activity[idx] - self.cfg.blind_activity - st.activity)
                + gen.w_length * np.abs(np.log(stretch[idx])) / np.log1p(gen.max_stretch)
                + self.rng.uniform(0, 0.3, len(idx)))
        if st.emotion:
            cost = cost - self.ctx.w_mood * (u.emotion[idx] == st.emotion)
        order = np.argsort(cost)[: gen.k]
        return idx[order], cost[order]

    def pre_start(self, frames: int, now_frame: int, tags: list[dict] | None = None) -> dict | None:
        """The reply's first words are known but not voiced yet: start gesturing right away (the
        voice follows in ~0.7 s, and hands lead the voice anyway), with fairly lively units chosen
        without audio. The real piece replaces the rest when it arrives.

        ``tags``: tags on the first words (``word`` index only, no times yet). A named gesture on one of
        the first ``PRE_START_WORDS + 1`` words is placed here at the word's estimated time (a gesture
        whose preparation would start before now starts now, unshortened: a greeting wave); a nod / shake
        likewise. They are reported in ``consumed`` so the piece doesn't place them again."""
        t0 = time.perf_counter()
        u, c = self.units, self.ctx
        start = now_frame + round(self.cfg.margin_s * FPS)
        start = max(start, self.protect_until)
        k = max(1, round(frames / (self.gen.seg_target_s * FPS)))
        cuts = np.linspace(start, start + frames, k + 1).round().astype(int)
        segs = list(zip(cuts[:-1].tolist(), cuts[1:].tolist()))
        marks: list = [0] * len(segs)
        spans, consumed, plan = None, [], None

        def word_frame(w: int) -> int:
            return start + round((self.voice_delay_s + self.WORD_S * w) * FPS)

        for tg in tags or []:
            tag = str(tg.get("tag", ""))
            w = int(tg.get("word", 99))
            if tag not in NAMED or w > self.PRE_START_WORDS or self.limiter.check(tag, start / FPS) is not None:
                continue
            stroke = word_frame(w) - round(c.stroke_lead_s * FPS)
            i = self._pick_variant(tag, lambda j: max(start, stroke - int(u.stroke[j])), start)
            if i is None:
                continue
            na = max(start, stroke - int(u.stroke[i]))  # never cut the preparation short here
            plan = {"unit": int(i), "na": int(na), "nb": int(na + u.length[i]), "skip": 0, "tag": tag}
            segs, marks, spans = self._insert_named(segs, marks, plan, start + frames)
            self.protect_until = max(self.protect_until, max(b for (a, b), m in zip(segs, marks) if m is None))
            self.limiter.commit(tag, start / FPS)
            consumed.append({"tag": tag, "word": w, "unit": int(i), "window": [plan["na"], plan["nb"]],
                             "target_frame": int(na + u.stroke[i]), "kept": True, "at": "pre_start"})
            break
        for tg in tags or []:
            tag = str(tg.get("tag", ""))
            w = int(tg.get("word", 99))
            if tag not in HEAD or w > self.PRE_START_WORDS or self.limiter.check(tag, start / FPS) is not None:
                continue
            length = (c.nod_s if tag == "nod" else c.shake_s) * FPS
            center = word_frame(w)
            self.mod.add(tag, center, c.nod_amp if tag == "nod" else c.shake_amp, length)
            self.limiter.commit(tag, start / FPS)
            consumed.append({"tag": tag, "word": w, "target_frame": int(center), "kept": True, "at": "pre_start"})
        allowed = self._allowed()
        st = c.mood(self.mood)
        cands, costs = [], []
        for (a, b), m in zip(segs, marks):
            if m is None:
                cands.append(np.array([plan["unit"]]))
                costs.append(np.zeros(1))
            else:
                ci, co = self._blind(a, b, allowed, st)
                cands.append(ci)
                costs.append(co)
        chosen = self._choose(cands, costs, segs)
        t_search = time.perf_counter() - t0
        return {**self.place(segs, chosen, start, 2, spans), "search_s": t_search, "consumed": consumed}

    # ------------------------------------------------------------------------------------ reading

    def frame(self, k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(joint positions, joint velocities, trunk quaternion w x y z) at frame k, in the policy's
        joint order. Past the planned end the last frame is held (counted in ``starved``)."""
        with self.lock:
            if k >= self.n_pub:
                self.starved += 1
                k = self.n_pub - 1
                return self._a["jp"][k].copy(), np.zeros(22), self._a["aq"][k].copy()
            return self._a["jp"][k].copy(), self._a["jv"][k].copy(), self._a["aq"][k].copy()

    def published(self, lo: int, hi: int) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        """Published frames lo..hi-1 (fewer if the plan ends sooner) as (joint positions, velocities,
        trunk quaternions w x y z), for the robot's shared reference (``gesture live --robot``)."""
        with self.lock:
            hi = min(hi, self.n_pub)
            if hi <= lo:
                return None
            return self._a["jp"][lo:hi].copy(), self._a["jv"][lo:hi].copy(), self._a["aq"][lo:hi].copy()

    def snapshot(self, upto: int) -> dict:
        with self.lock:
            n = min(upto, self.n_pub)
            return {"joint_pos": self._a["jp"][:n].copy(), "joint_vel": self._a["jv"][:n].copy(),
                    "anchor_quat": self._a["aq"][:n].copy(), "unit": self._a["unit"][:n].copy(),
                    "kind": self._a["kind"][:n].copy(), "fps": FPS}
