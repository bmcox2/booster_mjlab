"""The K1 motion-tracking environment: ∇PO's TrackingEnv (nablapo.tasks.tracking.env) on the exported K1.

What changes against the G1 env (everything else, rewards, terminations, DR, noise, critic input, is ∇PO's):
  - robot: tools/nabla/export_k1.py's K1 (model.py): the task's gains, action scale and home pose, forest engine;
  - tracked bodies: the K1 counterparts of the G1's 14 (BODIES); anchor and root = Trunk (the K1 has no waist, so the
    Trunk stands in for both the G1's pelvis and torso_link); the head is tracked (Head_2), the G1 has none;
  - sizes from the model (22 joints) instead of the G1's literals (proprioception 93, goal frame 68);
  - observation variants (task.obs): native = ∇Mimic's input (10-frame history, 10 future frames); obs122 = our
    deployable tracker's input (no history, the current frame's reference joint angles and velocities);
  - the hand-end points tracked as well (model.POINTS: sites on the hand links);
  - y1r48dhc's physics and randomization on top of ∇PO's (K1trackConfig: torque-speed limits, pushes, PD-gain scale,
    mass / centre-of-mass changes, actuator command delay), carried in K1State / K1Xi.

__init__ follows nablapo.tasks.tracking.env.TrackingEnv.__init__ (nablapo 0.1.0, Apache-2.0, Copyright the ∇PO
authors) with those changes.
"""

from typing import NamedTuple

import jax
import jax.numpy as jnp
import mujoco
import numpy as np
from mujoco import mjx
from mujoco.mjx._src import math as mjm
from nablapo.tasks.api import ObsLayout, Segment
from nablapo.tasks.tracking import env as base
from nablapo.tasks.tracking.env import NOISE, SCALE, STD, TRACK_TERMS, TrackingEnv

from . import model as k1

BODIES = (
    "Trunk", "Head_2",
    "Left_Hip_Roll", "Left_Shank", "left_foot_link",
    "Right_Hip_Roll", "Right_Shank", "right_foot_link",
    "Left_Arm_2", "Left_Arm_3", "left_hand_link",
    "Right_Arm_2", "Right_Arm_3", "right_hand_link",
    "left_hand_end", "right_hand_end",  # model.POINTS
)
ANCHOR = "Trunk"
ANCHOR_DIM = 9
GOAL_ANCHOR = base.GOAL_ANCHOR
VARIANTS = {"native": dict(hist=10, future=10), "obs122": dict(hist=1, future=1)}
BODY_TABLES = ("ref_body_pos", "ref_body_quat", "ref_body_lin", "ref_body_ang")


class K1Xi(NamedTuple):
    """Per-episode randomization: ∇PO's three (critic context) plus the engine's per-world parameters."""
    friction: jnp.ndarray   # ()
    enc_bias: jnp.ndarray   # (nu,)
    com: jnp.ndarray        # (3,) the Trunk's centre-of-mass shift (critic context; the engine gets it in inertial)
    kp: jnp.ndarray         # (nu,) servo gains of this episode
    kv: jnp.ndarray         # (nu,)
    inertial: jnp.ndarray   # (nbody - 1, 7) NablaEngine body_inertial rows: mass, inertia (3), COM offset (3)


class K1State(NamedTuple):
    """∇PO's tracking State plus the command delay's and the pushes' memory."""
    dx: object
    index: jnp.ndarray
    ep: jnp.ndarray
    hist: jnp.ndarray
    prev_a: jnp.ndarray
    xi: K1Xi
    key: jnp.ndarray
    ctrl1: jnp.ndarray      # (nu,) servo target of the previous control step
    ctrl2: jnp.ndarray      # (nu,) ... of the one before
    lag: jnp.ndarray        # () int32 command lag of the last physics substep (substeps)
    push_t: jnp.ndarray     # () seconds to the next push


EXTRA = ("ctrl1", "ctrl2", "lag", "push_t")


def delayed_ctrl(k, lag, target, ctrl1, ctrl2, substeps=4):
    """The servo target at physics substep k of a control step under a lag of `lag` substeps (mjlab's actuator delay
    with targets held for a control step): this step's, the previous one's or the one before."""
    off = k - lag
    return jnp.where(off >= 0, target, jnp.where(off >= -substeps, ctrl1, ctrl2))


def goal_features(lib, q0, obs):
    """Per-frame goal features. native: ∇PO's 2 nu + 10 (joint angles - q0, joint velocities x 0.2, gravity in the root
    frame, root angular velocity x 0.5, heading-frame root velocity, root height); obs122: joint angles - q0 and joint
    velocities x 0.2 only (our tracker's command: the same information up to a fixed offset and scale)."""
    if obs == "native":
        return base.goal_features(lib, q0)
    return np.concatenate([lib.qpos[:, 7:] - q0, lib.qvel[:, 6:] * SCALE["joint_vel"]], axis=1).astype(np.float32)


class K1trackEnv(TrackingEnv):

    def __init__(self, lib, cfg, model_directory):
        """lib: MotionLibrary with bodies == BODIES; cfg: K1trackConfig; model_directory: tools/nabla/export_k1.py's."""
        assert tuple(lib.bodies) == BODIES, "load the library with bodies=BODIES"
        if cfg.engine != "forest":
            raise ValueError("task.engine must be forest for the K1 (the tree engine is built around the G1)")
        v = VARIANTS[cfg.obs]
        self.hist_n, self.future_n = v["hist"], v["future"]
        self.cfg = cfg
        self.m, self.meta = k1.build_model(model_directory, cfg.solver_iterations)
        m = self.m
        dev = jax.local_devices()[0]
        mk, self.mjx_redirected_pairs = k1.kinematics_model(m)  # MJX: kinematics only; the engine gets m
        self.mx = mjx.put_model(mk, device=dev)
        d = mujoco.MjData(m)
        d.qpos[2] = 1.0  # template only; resets overwrite qpos / qvel
        mujoco.mj_forward(m, d)
        self.d0 = mjx.put_data(mk, d, device=dev)
        self.nu = self.action_dim = m.nu
        self.kp = np.asarray(self.meta["kp"])
        self._q0_np = np.asarray(self.meta["default_pose"])
        self.q0 = jnp.asarray(self._q0_np, jnp.float32)
        self.effort = np.asarray(self.meta["effort_limit"])
        self.action_scale = jnp.asarray(self.meta["action_scale"], jnp.float32)
        self.action_origin = jnp.zeros(m.nu) if cfg.residual_action else self.q0
        self.ctrl_lo = jnp.asarray(m.actuator_ctrlrange[:, 0], jnp.float32)
        self.ctrl_hi = jnp.asarray(m.actuator_ctrlrange[:, 1], jnp.float32)
        jr = np.array([m.jnt_range[m.actuator_trnid[i, 0]] for i in range(m.nu)])
        mid, half = jr.mean(1), 0.5 * (jr[:, 1] - jr[:, 0]) * self.meta.get("soft_joint_limit_factor", 0.9)
        self.soft_lo, self.soft_hi = jnp.asarray(mid - half, jnp.float32), jnp.asarray(mid + half, jnp.float32)
        ids, off = k1.tracked(m, BODIES)
        self.body_ids, self.body_off = jnp.asarray(ids), jnp.asarray(off)
        self.anchor_k = BODIES.index(ANCHOR)
        self.torso_id = m.body(ANCHOR).id
        self.root_com_id = int(m.body_rootid[m.body(ANCHOR).id])
        self.foot_pairs = np.asarray([i for i in range(m.npair) if m.pair(i).name in self.meta["foot_floor_pairs"]])
        assert len(self.foot_pairs) == 2, self.meta["foot_floor_pairs"]
        self.dt = k1.DT
        rw = cfg.reward
        self.weights = {k: getattr(rw, k) for k in (*TRACK_TERMS, "action_rate", "joint_limit")}
        self.max_reward = k1.DT * sum(self.weights[k] for k in TRACK_TERMS if self.weights[k] > 0)
        self.hazard_thresholds = (cfg.term_height, cfg.term_tilt)
        self.physics = None
        nu = m.nu
        # y1r48dhc's randomization (off in the evaluation envs: task.make_env(eval_mode) / eval_env)
        self.k1_push, self.k1_pd = cfg.push == "on", cfg.pd_gains == "on"
        self.k1_inertia, self.k1_delay = cfg.inertia == "on", cfg.delay == "on"
        self.kp0 = jnp.asarray(m.actuator_gainprm[:, 0], jnp.float32)
        self.kv0 = jnp.asarray(-m.actuator_biasprm[:, 2], jnp.float32)
        self.inertial_bodies = tuple(range(1, m.nbody))
        self.inertial0 = jnp.asarray(np.concatenate([m.body_mass[1:, None], m.body_inertia[1:],
                                                     np.zeros((m.nbody - 1, 3))], 1), jnp.float32)
        self.t_half = jnp.asarray([cfg.inertia_t_trunk if b == self.torso_id else cfg.inertia_t_limbs
                                   for b in self.inertial_bodies], jnp.float32)
        self.proprio_dim = 3 * nu + 6
        self.goal_frame_dim = 2 * nu + 10 if cfg.obs == "native" else 2 * nu  # G1: 68 = 2 * 29 + 10
        self.set_library(lib)
        self.hist_dim = self.hist_n * self.proprio_dim
        self.goal_dim = self.future_n * self.goal_frame_dim + (GOAL_ANCHOR.stop - GOAL_ANCHOR.start)
        self.xi_dim = 1 + nu + 3
        self.critic_dim = self.proprio_dim + ANCHOR_DIM + self.goal_dim + 1 + 3 + self.xi_dim
        proprio = (Segment("joint_pos", nu, 1.0, NOISE["joint_pos"], "joint angles - default pose (rad)"),
                   Segment("joint_vel", nu, SCALE["joint_vel"], NOISE["joint_vel"], "joint velocities (rad/s)"),
                   Segment("ang_vel", 3, SCALE["ang_vel"], NOISE["ang_vel"], "Trunk angular velocity, body frame"),
                   Segment("gravity", 3, 1.0, NOISE["gravity"], "gravity direction in the Trunk frame"),
                   Segment("prev_action", nu, 1.0, 0.0, "previous action"))
        what = ("joint angles - q0, joint velocities x 0.2, gravity in the root frame, root angular velocity x 0.5, "
                "heading-frame root velocity, root height") if cfg.obs == "native" else \
            "joint angles - q0, joint velocities x 0.2"
        goal = (Segment("ref_frames", self.future_n * self.goal_frame_dim, 1.0, 0.0,
                        f"the current and next {self.future_n - 1} reference frames: {what}"),
                Segment("anchor_ori", 6, 1.0, 0.05, "first two columns of the reference anchor orientation in the "
                                                    "robot anchor frame"))
        critic = (Segment("proprio", self.proprio_dim), Segment("goal", self.goal_dim), Segment("root_err", 4),
                  Segment("anchor_rel", ANCHOR_DIM), Segment("dr_context", self.xi_dim))
        self.obs = ObsLayout(proprio, self.hist_n, goal, 6 if cfg.anchor_to_decoder else 0, critic)

    # no goal_feat table: goal_ref computes the features from ref_qpos / ref_qvel (on train-ab the table is 1.1 GB of
    # GPU memory, and the critic step made a temporary copy of it, which didn't fit in 16 GB)
    TABLES = tuple(t for t in TrackingEnv.TABLES if t != "goal_feat")

    def set_library(self, lib):
        """TrackingEnv.set_library without the goal_feat table."""
        self.lib_names = list(lib.names)
        self.ref_qpos = jnp.asarray(lib.qpos)
        self.ref_qvel = jnp.asarray(lib.qvel)
        self.ref_body_pos = jnp.asarray(lib.body_pos)
        self.ref_body_quat = jnp.asarray(lib.body_quat)
        self.ref_body_lin = jnp.asarray(lib.body_lin_vel)
        self.ref_body_ang = jnp.asarray(lib.body_ang_vel)
        self.ref_last = jnp.asarray(lib.last)
        self.starts = np.asarray(lib.starts)
        self.lengths = np.asarray([lib.last[s] - s + 1 for s in lib.starts])
        self.n_frames = len(lib.last)
        self.valid = np.arange(self.n_frames) < lib.last
        if self.cfg.ref_vel_point == "origin":
            self.ref_body_lin = self.origin_lin_table(lib.qpos, lib.qvel)
        dt = jnp.dtype(self.cfg.ref_body_dtype)
        for k in BODY_TABLES:
            setattr(self, k, getattr(self, k).astype(dt))

    def _ref_bodies(self, f):
        """(pos, quat, lin, ang) of the tracked bodies at reference frame f, float32 (quaternions renormalised after
        float16 storage)."""
        pos, quat, lin, ang = (getattr(self, k)[f].astype(jnp.float32) for k in BODY_TABLES)
        if self.cfg.ref_body_dtype != "float32":
            quat = quat / jnp.linalg.norm(quat, axis=-1, keepdims=True)
        return pos, quat, lin, ang

    # TrackingEnv._anchor_rel / tracking_errors (nablapo 0.1.0) with the reference bodies read through _ref_bodies
    def _anchor_rel(self, dx, frame):
        ra_p, ra_q = dx.xpos[self.torso_id], dx.xquat[self.torso_id]
        rp, rq, _, _ = self._ref_bodies(frame)
        ma_p, ma_q = rp[self.anchor_k], rq[self.anchor_k]
        pos = mjm.rotate(ma_p - ra_p, mjm.quat_inv(ra_q))
        rot = mjm.quat_to_mat(mjm.quat_mul(mjm.quat_inv(ra_q), ma_q))
        return jnp.concatenate([pos, rot[:, 0], rot[:, 1]])

    def _points(self, dx):
        """World position and orientation of the tracked entries: body origins, or model.POINTS sites on them."""
        ids = self.body_ids
        quat = dx.xquat[ids]
        return dx.xpos[ids] + jax.vmap(mjm.rotate)(self.body_off, quat), quat

    def _body_vel(self, dx):
        """TrackingEnv._body_vel at the tracked points (the reference's origin_lin_table goes through it too)."""
        ids = self.body_ids
        ang = dx.cvel[ids, :3]
        lin = dx.cvel[ids, 3:] - jnp.cross(self._points(dx)[0] - dx.subtree_com[self.root_com_id], ang)
        return lin, ang

    def tracking_errors(self, dx, f):
        k = self.anchor_k
        pos, quat = self._points(dx)
        lin, ang = self._body_vel(dx)
        rp, rq, rlin, rang = self._ref_bodies(f)
        ra_p, ra_q, ma_p, ma_q = pos[k], quat[k], rp[k], rq[k]
        d_pos = jnp.concatenate([ra_p[:2], ma_p[2:]])
        d_ori = base.yaw_quat(mjm.quat_mul(ra_q, mjm.quat_inv(ma_q)))
        rel_p = d_pos + jax.vmap(lambda p: mjm.rotate(p - ma_p, d_ori))(rp)
        rel_q = jax.vmap(lambda q: mjm.quat_mul(d_ori, q))(rq)
        qa = base.quat_angle_sq
        return dict(root_pos=jnp.sum((ma_p - ra_p) ** 2), root_ori=qa(ma_q, ra_q),
                    body_pos=jnp.mean(jnp.sum((rel_p - pos) ** 2, -1)),
                    body_ori=jnp.mean(jax.vmap(qa)(rel_q, quat)),
                    body_lin_vel=jnp.mean(jnp.sum((rlin - lin) ** 2, -1)),
                    body_ang_vel=jnp.mean(jnp.sum((rang - ang) ** 2, -1)))

    def goal_frame(self, i):
        """goal_features of reference frame i (JAX): the same numbers as the numpy table, up to float32 rounding."""
        q, v = self.ref_qpos[i], self.ref_qvel[i]
        joints = [q[7:] - self.q0, v[6:] * SCALE["joint_vel"]]
        if self.cfg.obs != "native":
            return jnp.concatenate(joints)
        quat = q[3:7]
        grav = mjm.rotate(jnp.array([0.0, 0.0, -1.0]), mjm.quat_inv(quat))
        lin_h = mjm.rotate(v[:3], mjm.quat_inv(base.yaw_quat(quat)))
        return jnp.concatenate([*joints, grav, v[3:6] * SCALE["ang_vel"], lin_h, q[2:3]])

    # ---------------------------------------------------------------- observations
    def _noise(self, key):
        lim = jnp.concatenate([
            jnp.full(self.nu, NOISE["joint_pos"]), jnp.full(self.nu, NOISE["joint_vel"] * SCALE["joint_vel"]),
            jnp.full(3, NOISE["ang_vel"] * SCALE["ang_vel"]), jnp.full(3, NOISE["gravity"]), jnp.zeros(self.nu)])
        return jax.random.uniform(key, (self.proprio_dim,), minval=-1.0, maxval=1.0) * lim

    def goal_ref(self, frame):
        idx = jnp.minimum(frame + jnp.arange(self.future_n), self.ref_last[frame])
        return jax.vmap(self.goal_frame)(idx).reshape(-1)

    def static_goals(self, index0, horizon):
        n = index0.shape[0]
        fr = jnp.minimum(index0[None, :] + jnp.arange(horizon)[:, None], self.ref_last[index0][None, :])
        return jax.vmap(self.goal_ref)(fr.reshape(-1)).reshape(horizon, n, -1)

    # ---------------------------------------------------------------- randomization / state
    def sample_xi(self, key):
        """∇PO's per-episode draw plus this episode's servo gains and body inertials (nominal when switched off)."""
        x = super().sample_xi(key)
        k_kp, k_kv, k_a, k_t = jax.random.split(jax.random.fold_in(key, 0xD1), 4)
        lo, hi = self.cfg.pd_gain_range
        if self.k1_pd:
            kp = self.kp0 * jax.random.uniform(k_kp, (self.nu,), minval=lo, maxval=hi)
            kv = self.kv0 * jax.random.uniform(k_kv, (self.nu,), minval=lo, maxval=hi)
        else:
            kp, kv = self.kp0, self.kv0
        com, inertial = x.com, self.inertial0
        if self.k1_inertia:
            nb, a = len(self.inertial_bodies), self.cfg.inertia_alpha
            scale = jnp.exp(2.0 * jax.random.uniform(k_a, (nb,), minval=-a, maxval=a))
            t = jax.random.uniform(k_t, (nb, 3), minval=-1.0, maxval=1.0) * self.t_half[:, None]
            inertial = jnp.concatenate([self.inertial0[:, :1] * scale[:, None],
                                        self.inertial0[:, 1:4] * scale[:, None], t], 1)
            com = t[self.inertial_bodies.index(self.torso_id)]
        return K1Xi(x.friction, x.enc_bias, com, kp, kv, inertial)

    def _push_interval(self, key):
        lo, hi = self.cfg.push_interval
        return jax.random.uniform(key, (), minval=lo, maxval=hi)

    def reset(self, key, frame):
        s = super().reset(key, frame)  # ∇PO tiles one proprioception row 10 times; keep hist_n of them
        lo, hi = self.cfg.delay_lag
        k_lag, k_push = jax.random.split(jax.random.fold_in(key, 0xD2))
        z = jnp.zeros(self.nu)
        return K1State(*s._replace(hist=s.hist[:self.hist_n]), ctrl1=z, ctrl2=z,
                       lag=jax.random.randint(k_lag, (), lo, hi + 1), push_t=self._push_interval(k_push))

    def _finish(self, state, action, dx, key, kn):
        s = super()._finish(state, action, dx, key, kn)  # ∇PO's State; the delay / push memory is set by batch_step
        return K1State(*s, **{k: getattr(state, k) for k in EXTRA})

    def compact(self, state):
        return {**TrackingEnv.compact(state), **{k: getattr(state, k) for k in EXTRA}}

    def restore(self, c):
        s = super().restore(c)
        return K1State(*s, **{k: c[k] for k in EXTRA})

    def gain_target(self, ctrl, q, qd, kp, kv):
        """The servo target that makes the model's nominal servo (kp0, kv0) give the force of gains (kp, kv):
        kp0 (c' - q) - kv0 qd = kp (c - q) - kv qd. Exact for the kp part (MuJoCo evaluates it at the substep's start,
        also in implicitfast); the kv change becomes explicit damping (implicitfast treats kv0 implicitly), stable at
        +-20% of the K1's gains. The force limits act on the result as on the real servo's force."""
        return q + (kp / self.kp0) * (ctrl - q) - ((kv - self.kv0) / self.kp0) * qd

    # ---------------------------------------------------------------- physics step
    phys_substeps, phys_params = 4, False  # set by K1trackTask.attach_physics from the physics it builds

    def batch_step(self, state, action):
        """One control step. Without delay, per-world parameters or pushes: ∇PO's. Otherwise: the push (a velocity
        kick added before the physics), then the engine per substep with the delayed servo target (phys_substeps = 1)
        or once for the control step, with this episode's inertials and gains (gain_target)."""
        if self.phys_substeps == k1.SUBSTEPS and not self.phys_params and not self.k1_push:
            return super().batch_step(state, action)
        B = state.index.shape[0]
        phys = self.physics[B]
        target = jax.vmap(self.ctrl_of)(action, state.index)
        keys = jax.vmap(lambda k: jax.random.split(jax.random.fold_in(k, 0xD3), 3 + k1.SUBSTEPS))(state.key)
        qpos, qvel = state.dx.qpos, state.dx.qvel
        push_t = state.push_t
        if self.k1_push:
            due = state.push_t <= 0.0
            lin = jax.vmap(lambda k: jax.random.uniform(k, (3,), minval=-1.0, maxval=1.0))(keys[:, 0]) * \
                jnp.asarray(self.cfg.push_lin)
            ang_w = jax.vmap(lambda k: jax.random.uniform(k, (3,), minval=-1.0, maxval=1.0))(keys[:, 1]) * \
                jnp.asarray(self.cfg.push_ang)
            ang_b = jax.vmap(lambda a, q: mjm.rotate(a, mjm.quat_inv(q)))(ang_w, qpos[:, 3:7])
            kick = jnp.concatenate([lin, ang_b], 1) * due[:, None]
            qvel = qvel.at[:, :6].add(kick)
            push_t = jnp.where(due, jax.vmap(self._push_interval)(keys[:, 2]), push_t) - self.dt
        xi = state.xi
        args = [xi.friction, jnp.zeros_like(xi.com) if self.phys_params and self.k1_inertia else xi.com]
        if self.phys_params:
            lay = phys.rand_layout()
            rand = jnp.zeros((B, sum(w for _, w in lay.values())), jnp.float32)
            for f, (o, w) in lay.items():
                rand = rand.at[:, o:o + w].set({"body_inertial": xi.inertial.reshape(B, -1)}[f])
            args.append(rand)
        warm = state.dx.qacc_warmstart
        lag = state.lag
        if self.phys_substeps == 1:
            ep = state.ep
            c1 = jnp.where((ep == 0)[:, None], target, state.ctrl1)  # too little history: the oldest target there is
            c2 = jnp.where((ep <= 1)[:, None], c1, state.ctrl2)
            lo, hi = self.cfg.delay_lag
            for k in range(k1.SUBSTEPS):
                if self.k1_delay:
                    kh, kl = jax.vmap(jax.random.split, out_axes=1)(keys[:, 3 + k])
                    hold = jax.vmap(lambda kk: jax.random.uniform(kk) < self.cfg.delay_hold)(kh)
                    new = jax.vmap(lambda kk: jax.random.randint(kk, (), lo, hi + 1))(kl)
                    lag = jnp.where(hold, lag, new)
                    ctrl = delayed_ctrl(k, lag[:, None], target, c1, c2)
                else:
                    ctrl = target
                if self.k1_pd:
                    ctrl = self.gain_target(ctrl, qpos[:, 7:], qvel[:, 6:], xi.kp, xi.kv)
                qpos, qvel, warm = phys.step(qpos, qvel, warm, ctrl, *args)[:3]
        else:
            c1 = target
            qpos, qvel, warm = phys.step(qpos, qvel, warm, target, *args)[:3]
        s2 = jax.vmap(self.finish_physics)(state, action, qpos, qvel, warm)
        return s2._replace(ctrl1=target, ctrl2=c1, lag=lag, push_t=push_t)

    # ---------------------------------------------------------------- WM mode
    def wm_mirror(self):
        return k1.mirror_maps(self.m)


__all__ = ["BODIES", "ANCHOR", "K1trackEnv", "STD", "goal_features"]
