"""The K1 motion-tracking environment: ∇PO's TrackingEnv (nablapo.tasks.tracking.env) on the exported K1.

What changes against the G1 env (everything else, rewards, terminations, DR, noise, critic input, is ∇PO's):
  - robot: tools/nabla/export_k1.py's K1 (model.py): the task's gains, action scale and home pose, forest engine;
  - tracked bodies: the K1 counterparts of the G1's 14 (BODIES); anchor and root = Trunk (the K1 has no waist, so the
    Trunk stands in for both the G1's pelvis and torso_link); the head is tracked (Head_2), the G1 has none;
  - sizes from the model (22 joints) instead of the G1's literals (proprioception 93, goal frame 68);
  - observation variants (task.obs): native = ∇Mimic's input (10-frame history, 10 future frames); obs122 = our
    deployable tracker's input (no history, the current frame's reference joint angles and velocities).

__init__ follows nablapo.tasks.tracking.env.TrackingEnv.__init__ (nablapo 0.1.0, Apache-2.0, Copyright the ∇PO
authors) with those changes.
"""

import jax
import jax.numpy as jnp
import mujoco
import numpy as np
from mujoco import mjx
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
)
ANCHOR = "Trunk"
ANCHOR_DIM = 9
GOAL_ANCHOR = base.GOAL_ANCHOR
VARIANTS = {"native": dict(hist=10, future=10), "obs122": dict(hist=1, future=1)}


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
        self.body_ids = jnp.asarray([m.body(n).id for n in BODIES])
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

    def set_library(self, lib):
        super().set_library(lib)
        self.goal_feat = jnp.asarray(goal_features(lib, self._q0_np, self.cfg.obs))

    # ---------------------------------------------------------------- observations
    def _noise(self, key):
        lim = jnp.concatenate([
            jnp.full(self.nu, NOISE["joint_pos"]), jnp.full(self.nu, NOISE["joint_vel"] * SCALE["joint_vel"]),
            jnp.full(3, NOISE["ang_vel"] * SCALE["ang_vel"]), jnp.full(3, NOISE["gravity"]), jnp.zeros(self.nu)])
        return jax.random.uniform(key, (self.proprio_dim,), minval=-1.0, maxval=1.0) * lim

    def goal_ref(self, frame):
        idx = jnp.minimum(frame + jnp.arange(self.future_n), self.ref_last[frame])
        return self.goal_feat[idx].reshape(-1)

    def static_goals(self, index0, horizon):
        n = index0.shape[0]
        fr = jnp.minimum(index0[None, :] + jnp.arange(horizon)[:, None], self.ref_last[index0][None, :])
        return jax.vmap(self.goal_ref)(fr.reshape(-1)).reshape(horizon, n, -1)

    # ---------------------------------------------------------------- reset
    def reset(self, key, frame):
        s = super().reset(key, frame)  # ∇PO tiles one proprioception row 10 times; keep hist_n of them
        return s._replace(hist=s.hist[:self.hist_n])

    # ---------------------------------------------------------------- WM mode
    def wm_mirror(self):
        return k1.mirror_maps(self.m)


__all__ = ["BODIES", "ANCHOR", "K1trackEnv", "STD", "goal_features"]
