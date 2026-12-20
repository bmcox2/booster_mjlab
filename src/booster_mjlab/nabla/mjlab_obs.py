"""Run a ∇PO K1 policy inside mjlab's tracking env (eval-tracking ``--nabla-policy``).

The policy saw, in ∇PO (nablapo ``tasks/tracking/env.py``; booster_nabla ``k1track/env.py``):

- history: the last 10 proprioception rows, oldest first, each [joint angles + encoder bias - default pose (22),
  joint velocities x 0.2 (22), Trunk angular velocity (Trunk frame) x 0.5 (3), gravity in the Trunk frame (3),
  previous action as applied, i.e. after the setpoint clip (22)]. A reset fills all 10 rows with the reset state and
  a previous action of 0.
- goal: reference features of the current frame and the next 9 (``reference.py``) + the reference Trunk orientation
  in the robot Trunk frame (6).

Arm B (``obs = "obs122"``, our deployable tracker's information) is the same with one history row and one reference
frame of [joint angles - default pose, joint velocities x 0.2] (44).

"Current frame" lines up with mjlab: after each step ``MotionCommand.time_steps`` is the reference frame the robot is
scored against, as ∇PO's ``state.index``. The clips are known in advance in eval, so the look-ahead reads the motion
file. Actions become setpoints clip(default + scale * action, ctrl range) and are handed to mjlab's joint-position
action term in its own units.
"""

from __future__ import annotations

import numpy as np
import torch

from mjlab.utils.lab_api.math import matrix_from_quat, quat_conjugate, quat_mul

from booster_mjlab.nabla.policy import Control, NablaActor
from booster_mjlab.nabla.reference import FUTURE, clip_features, last_frames

JOINT_VEL_SCALE = 0.2
ANG_VEL_SCALE = 0.5


class NablaMjlabPolicy:
    """``policy(obs)`` with eval-tracking's call signature; ``after_step(dones)`` must follow every env step and
    ``reset()`` every env reset."""

    def __init__(self, actor: NablaActor, spec: dict, env, cmd, device: str):
        obs = spec["observation"]
        self.variant = spec.get("task", {}).get("obs")
        if self.variant not in ("native", "obs122"):
            raise ValueError(f"unknown K1 observation variant in {spec.get('task')}")
        self.hist_n = int(obs["history_len"])
        self.future = FUTURE if self.variant == "native" else 1
        self.actor = actor.to(device).eval()
        self.env, self.cmd, self.device = env, cmd, device
        self.robot = cmd.robot
        names = list(spec["robot"]["joint_names"])
        robot_names = list(self.robot.joint_names)
        if sorted(names) != sorted(robot_names):
            raise ValueError(f"policy joints {names} differ from the robot's {robot_names}")
        # Policy order <- robot order.
        self.from_robot = torch.tensor([robot_names.index(n) for n in names], device=device)
        ctl = Control.from_spec(spec)
        t = lambda v: torch.tensor(np.asarray(v), dtype=torch.float32, device=device)  # noqa: E731
        self.q0 = t(spec["robot"]["default_pose"])
        self.origin, self.scale, self.lo, self.hi = t(ctl.origin), t(ctl.scale), t(ctl.lo), t(ctl.hi)
        q0_robot = self.robot.data.default_joint_pos[0, self.from_robot]
        if torch.max(torch.abs(q0_robot - self.q0)) > 1e-4:
            raise ValueError("the policy's default pose differs from the mjlab robot's")

        # mjlab's joint-position action term: target = raw * scale + offset, in the term's joint order.
        term = env.action_manager.get_term("joint_pos")
        term_names = list(term._target_names)
        self.to_term = torch.tensor([names.index(n) for n in term_names], device=device)  # term order <- policy order
        self.term_scale = term.scale if isinstance(term.scale, torch.Tensor) else torch.full(
            (cmd.num_envs, len(term_names)), float(term.scale), device=device)
        self.term_offset = term.offset if isinstance(term.offset, torch.Tensor) else torch.full(
            (cmd.num_envs, len(term_names)), float(term.offset), device=device)

        # Reference features of every frame of the motion file, and each frame's clip end.
        m = cmd.motion
        jp = m.joint_pos[:, self.from_robot].cpu().numpy()
        jv = m.joint_vel[:, self.from_robot].cpu().numpy()
        k = cmd.motion_anchor_body_index
        if self.variant == "native":
            feat = clip_features(jp, jv, m.body_pos_w[:, k].cpu().numpy(), m.body_quat_w[:, k].cpu().numpy(),
                                 cmd.clip_lengths.cpu().numpy(), q0=self.q0.cpu().numpy(), dt=env.step_dt)
        else:
            feat = np.concatenate([jp - self.q0.cpu().numpy(), jv * JOINT_VEL_SCALE], 1).astype(np.float32)
        if self.future * feat.shape[1] + 6 != int(obs["goal_dim"]):
            raise ValueError(f"goal size {obs['goal_dim']} != {self.future} frames x {feat.shape[1]} + 6")
        self.feat = torch.from_numpy(feat).to(device)
        self.last = torch.from_numpy(last_frames(cmd.clip_lengths.cpu().numpy())).to(device)
        self.ahead = torch.arange(self.future, device=device)
        n = cmd.num_envs
        self.hist = torch.zeros(n, self.hist_n, int(obs["hist_dim"]) // self.hist_n, device=device)
        self.applied = torch.zeros(n, len(names), device=device)

    # ------------------------------------------------------------------ observation
    def proprio(self, prev_applied: torch.Tensor) -> torch.Tensor:
        d = self.robot.data
        jp = d.joint_pos_biased[:, self.from_robot] - self.q0
        jv = d.joint_vel[:, self.from_robot] * JOINT_VEL_SCALE
        return torch.cat([jp, jv, d.root_link_ang_vel_b * ANG_VEL_SCALE, d.projected_gravity_b, prev_applied], -1)

    def goal(self) -> torch.Tensor:
        rows = self.cmd.time_steps
        idx = torch.minimum(rows[:, None] + self.ahead, self.last[rows][:, None])
        ref = self.feat[idx].reshape(len(rows), -1)
        rel = quat_mul(quat_conjugate(self.cmd.robot_anchor_quat_w), self.cmd.anchor_quat_w)
        mat = matrix_from_quat(rel)
        return torch.cat([ref, mat[..., :, 0], mat[..., :, 1]], -1)

    def reset(self, env_ids: torch.Tensor | None = None) -> None:
        """After an env reset: every history row = the reset state with a previous action of 0."""
        if env_ids is None:
            env_ids = torch.arange(self.cmd.num_envs, device=self.device)
        self.applied[env_ids] = 0.0
        p0 = self.proprio(self.applied)[env_ids]
        self.hist[env_ids] = p0[:, None, :].expand(-1, self.hist_n, -1)

    def after_step(self, dones: torch.Tensor) -> None:
        p = self.proprio(self.applied)
        self.hist = torch.cat([self.hist[:, 1:], p[:, None]], 1)
        done = torch.nonzero(dones.bool()).flatten()
        if len(done):  # mjlab reset these robots inside the step
            self.reset(done)

    # ------------------------------------------------------------------ action
    @torch.no_grad()
    def __call__(self, _obs=None) -> torch.Tensor:
        a = self.actor(self.hist.reshape(len(self.hist), -1), self.goal())
        target = torch.clamp(self.origin + self.scale * a, self.lo, self.hi)
        self.applied = (target - self.origin) / self.scale
        return (target[:, self.to_term] - self.term_offset) / self.term_scale
