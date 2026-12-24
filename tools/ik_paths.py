"""Pick one smooth, well-fitting motion out of several IK solutions of the same clip (used by gmr_retarget.py --search).

GMR solves each frame starting from the previous one, so an arm that starts in a wrong pose can stay there (error ~3
instead of ~0.6) and pop free seconds later: a teleport. Another pass (backward in time, other start poses) often is right
where the first is wrong; `best_path` is the cheapest way through all of them.
"""
from __future__ import annotations

import numpy as np

STUCK = 1.5        # GMR's table-2 error (12 bodies, m + rad): 0.5-1.3 when the arms follow, 2.7-4.3 with one stuck
JUMP_RAD = 0.3     # one-frame joint step that makes a clip worth a second look


def best_path(q: np.ndarray, err: np.ndarray, step_cost: float = 1.0) -> np.ndarray:
    """q (passes, frames, joints), err (passes, frames) -> the pass to use at each frame, minimizing
    sum err^2 + step_cost * |joint step|^2 (Viterbi)."""
    k, n = err.shape
    cost, back = err[:, 0] ** 2, np.zeros((n, k), int)
    for t in range(1, n):
        step = step_cost * ((q[:, None, t] - q[None, :, t - 1]) ** 2).sum(2) + cost[None]
        back[t] = step.argmin(1)
        cost = step.min(1) + err[:, t] ** 2
    path = np.empty(n, int)
    path[-1] = cost.argmin()
    for t in range(n - 1, 0, -1):
        path[t - 1] = back[t][path[t]]
    return path


def max_step(q: np.ndarray) -> float:
    return float(np.abs(np.diff(q, axis=0)).max()) if len(q) > 1 else 0.0
