"""The ∇PO K1 policy's observation (Arm A, "native") from robot measurements + reference features, in NumPy.

Same numbers as ``booster_mjlab.nabla.mjlab_obs`` builds inside mjlab (``tests/test_nabla.py`` checks the two
against each other); layout in ``booster_mjlab.nabla.reference``. Use:

    obs = NablaObservation(policy, features, anchor_quat, last)  # features: reference.clip_features(...)
    obs.reset(state)                        # after (re)starting: all 10 history rows = this state, previous action 0
    x = obs(state.trunk_quat, frame)        # the first decision
    action = policy.act(x); q_target = policy.joint_targets(action)
    ... one control step later ...
    obs.push(state, action)                 # the new measurement row, with the action just applied
    x = obs(state.trunk_quat, frame + 1)

The policy looks 10 frames (0.2 s) ahead: ``features`` must hold them (the last frame repeats at a clip's end).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from booster_mjlab.deploy.observation import RobotState
from booster_mjlab.nabla.reference import ANG_VEL_SCALE, FUTURE, JOINT_VEL_SCALE, anchor_ori, rotate_inv

if TYPE_CHECKING:
    from booster_mjlab.deploy.policy import TrackingPolicy

HIST = 10
GRAVITY = np.array([0.0, 0.0, -1.0])


class NablaObservation:
    def __init__(self, policy: TrackingPolicy, features: np.ndarray, anchor_quat: np.ndarray,
                 last: np.ndarray | None = None):
        """features (T, 54) and anchor_quat (T, 4) per reference frame, policy joint order; last (T,): each frame's
        clip end (default: the final frame)."""
        md = policy.metadata
        if md.get("observation_format") != "nablapo-k1-native":
            raise ValueError(f"{policy.path} is not a ∇PO native-observation export (tools/nabla/to_onnx.py)")
        self.policy = policy
        self.q0 = policy.default_joint_pos
        self.features = np.asarray(features, np.float64)
        self.anchor_quat = np.asarray(anchor_quat, np.float64)
        self.last = np.full(len(self.features), len(self.features) - 1) if last is None else np.asarray(last)
        self.hist = np.zeros((HIST, policy.observation_dims[0] // HIST))

    def applied_action(self, action: np.ndarray) -> np.ndarray:
        """The action as the robot applied it (after the setpoint clip), in action units."""
        return (self.policy.joint_targets(action) - self.q0) / self.policy.action_scale

    def proprio(self, state: RobotState, prev_applied: np.ndarray) -> np.ndarray:
        return np.concatenate([state.joint_pos - self.q0, state.joint_vel * JOINT_VEL_SCALE, state.gyro * ANG_VEL_SCALE,
                               rotate_inv(state.trunk_quat, GRAVITY), prev_applied])

    def reset(self, state: RobotState) -> None:
        self.hist[:] = self.proprio(state, np.zeros(self.policy.num_joints))

    def push(self, state: RobotState, action: np.ndarray) -> None:
        """Append the measurement after a control step; ``action`` = the raw policy output of that step."""
        self.hist = np.concatenate([self.hist[1:], self.proprio(state, self.applied_action(action))[None]], 0)

    def goal(self, trunk_quat: np.ndarray, frame: int) -> np.ndarray:
        idx = np.minimum(frame + np.arange(FUTURE), self.last[frame])
        return np.concatenate([self.features[idx].reshape(-1), anchor_ori(trunk_quat, self.anchor_quat[frame])])

    def __call__(self, trunk_quat: np.ndarray, frame: int) -> np.ndarray:
        return np.concatenate([self.hist.reshape(-1), self.goal(trunk_quat, frame)]).astype(np.float32)
