"""Reference features of the ∇PO K1 task ("native" observation, Arm A), in NumPy.

Each reference frame becomes 54 numbers (nablapo ``tasks/tracking/env.py`` ``goal_features``; the K1 task's
``goal_frame``): joint angles - default pose (22), joint velocities x 0.2 (22), gravity in the Trunk frame (3),
Trunk angular velocity (Trunk frame) x 0.5 (3), Trunk linear velocity in the heading frame (3), Trunk height (1).
The goal is the current frame and the next 9 (held at the clip's last frame) plus the reference Trunk orientation in
the robot Trunk frame, as the first two columns of the rotation matrix, column by column (r00 r10 r20 r01 r11 r21; mjlab's
``motion_anchor_ori_b`` stores the same six numbers row by row).

The Trunk velocities are central differences within each clip (one-sided at the clip ends), as
``tools/nabla/export_motions.py`` made the training references.
"""

from __future__ import annotations

import numpy as np

FUTURE = 10
JOINT_VEL_SCALE = 0.2
ANG_VEL_SCALE = 0.5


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


def rotate_inv(q, v):
    """v expressed in the frame of unit quaternion q (wxyz): R(q)^T v."""
    return quat_mul(quat_mul(quat_conj(q), np.concatenate([np.zeros(v.shape[:-1] + (1,)), v], -1)), q)[..., 1:]


def yaw_quat(q):
    w, x, y, z = np.moveaxis(q, -1, 0)
    yaw = np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    zero = np.zeros_like(yaw)
    return np.stack([np.cos(yaw / 2), zero, zero, np.sin(yaw / 2)], -1)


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


def frame_features(joint_pos, joint_vel, root_pos, root_quat, root_lin_w, root_ang_b, q0):
    """(T, 54) per-frame features (joint arrays in the policy's joint order)."""
    q = root_quat / np.linalg.norm(root_quat, axis=-1, keepdims=True)
    grav = rotate_inv(q, np.broadcast_to(np.array([0.0, 0.0, -1.0]), q.shape[:-1] + (3,)))
    lin_h = rotate_inv(yaw_quat(q), root_lin_w)
    return np.concatenate([joint_pos - q0, joint_vel * JOINT_VEL_SCALE, grav, root_ang_b * ANG_VEL_SCALE, lin_h,
                           root_pos[..., 2:3]], -1).astype(np.float32)


def clip_features(joint_pos, joint_vel, root_pos, root_quat, lengths, q0, dt):
    """frame_features of concatenated clips, with the root velocities differenced inside each clip."""
    root_pos = np.asarray(root_pos, np.float64)
    root_quat = np.asarray(root_quat, np.float64)
    root_quat = root_quat / np.linalg.norm(root_quat, axis=-1, keepdims=True)
    lin, ang = root_velocity(root_pos, root_quat, lengths, dt)
    return frame_features(np.asarray(joint_pos, np.float64), np.asarray(joint_vel, np.float64), root_pos, root_quat,
                          lin, ang, np.asarray(q0, np.float64))


def last_frames(lengths):
    """(T,) index of each frame's clip's last frame."""
    lengths = np.asarray(lengths, np.int64)
    ends = np.cumsum(lengths) - 1
    return np.repeat(ends, lengths)


def anchor_ori(robot_quat, ref_quat):
    """(..., 6): R(robot)^T R(ref), first two columns, column by column."""
    rel = quat_mul(quat_conj(robot_quat), ref_quat)
    m = quat_to_mat(rel)
    return np.concatenate([m[..., :, 0], m[..., :, 1]], -1)


def quat_to_mat(q):
    q = q / np.linalg.norm(q, axis=-1, keepdims=True)
    w, x, y, z = np.moveaxis(q, -1, 0)
    return np.stack([
        np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
        np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
        np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], -2)
