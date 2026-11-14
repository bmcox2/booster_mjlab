"""Unit descriptors: what each gesture unit looks like, as numbers (motion-vocabulary plan, step V3).

Two kinds, both from the library's per-frame hand features (``motion.MOTION_FEATURES``: hand positions in the
trunk frame, x forward, y left, z up; hand speeds) and joint angles:

**Shape vector** (for clustering units into "motion words", V5, and for nearest neighbours). Groups:

| group | numbers | what |
|---|---|---|
| ``left_path``, ``right_path`` | 8 x 3 each | the hand's trunk-frame path, resampled to 8 evenly timed points |
| ``start_arms``, ``end_arms`` | 8 each | the 8 arm joints (rad) at the first / last frame: where the unit joins others |
| ``energy`` | 2 | log mean and log peak hand speed |

Normalization (``Normalizer``): every number is centred on the library mean; each **group** is divided by one
shared spread (its RMS over the library), so inside a group 5 cm forward counts the same as 5 cm up (the path's
geometry is kept); then each group is multiplied by ``weight / sqrt(numbers in the group)``, so a group's weight is
what it contributes to a distance, however many numbers it has. Weights (``GROUP_WEIGHTS``): paths 1.0 each, arm
poses 0.5 each (they mostly repeat the paths' ends), energy 0.75.

**Readable descriptors** (``READABLE``), for people, cluster names and context tags: duration, energy (mean / peak
hand speed), reach (horizontal hand distance from the trunk), size (largest hand path extent), height (highest hand),
which arms move and how symmetric, how much of it is held still, stroke count.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.analysis import stroke_ends

ARMS = slice(2, 10)  # K1 joint order: head 2, left arm 4, right arm 4, legs 12
PATH_POINTS = 8
GROUPS = (("left_path", PATH_POINTS * 3), ("right_path", PATH_POINTS * 3), ("start_arms", 8), ("end_arms", 8),
          ("energy", 2))
GROUP_WEIGHTS = {"left_path": 1.0, "right_path": 1.0, "start_arms": 0.5, "end_arms": 0.5, "energy": 0.75}
SHAPE_DIM = sum(n for _, n in GROUPS)
HELD_SPEED = 0.15  # m/s, both hands together: below this a frame counts as "held"
MOVING_PATH = 0.08  # m: a hand whose path is shorter than this counts as not moving
READABLE = ("duration_s", "speed_mean", "speed_peak", "reach_m", "size_m", "height_m", "left_share", "symmetry",
            "held_frac", "strokes")
ARM_LABELS = ("still", "left", "right", "both")


def _resample(x: np.ndarray, k: int) -> np.ndarray:
    """(T, D) -> (k, D), linear interpolation at k evenly spaced times from the first to the last frame."""
    t = np.linspace(0, len(x) - 1, k)
    i = np.floor(t).astype(int)
    j = np.minimum(i + 1, len(x) - 1)
    f = (t - i)[:, None]
    return x[i] * (1 - f) + x[j] * f


def unit_descriptors(motion: np.ndarray, joint_pos: np.ndarray, fps: float,
                     strokes: int | None = None) -> tuple[np.ndarray, np.ndarray, int]:
    """One unit's frames -> (shape vector (SHAPE_DIM,), readable (len(READABLE),), arm label index).

    ``motion``: (T, 9) ``MOTION_FEATURES`` rows of the unit; ``joint_pos``: (T, 22). ``strokes``: the unit's stroke
    count if known with the clip around it (``Units.strokes``); otherwise counted on the unit alone."""
    left, right = motion[:, 3:6].astype(np.float64), motion[:, 6:9].astype(np.float64)
    speed = motion[:, 2].astype(np.float64)
    arms = joint_pos[:, ARMS].astype(np.float64)
    sm, sp = float(speed.mean()), float(speed.max())
    shape = np.concatenate([_resample(left, PATH_POINTS).ravel(), _resample(right, PATH_POINTS).ravel(),
                            arms[0], arms[-1], [np.log(sm + 1e-3), np.log(sp + 1e-3)]])

    path_l = float(np.linalg.norm(np.diff(left, axis=0), axis=1).sum())
    path_r = float(np.linalg.norm(np.diff(right, axis=0), axis=1).sum())
    share = path_l / (path_l + path_r + 1e-9)
    moving = (path_l > MOVING_PATH, path_r > MOVING_PATH)
    label = {(False, False): 0, (True, False): 1, (False, True): 2, (True, True): 3}[moving]
    if label == 3 and share > 0.75:  # the other hand only drifts along
        label = 1
    elif label == 3 and share < 0.25:
        label = 2
    vl, vr = np.diff(left, axis=0), np.diff(right, axis=0) * np.array([1.0, -1.0, 1.0])  # right mirrored onto left
    if label == 3 and len(vl) > 2:
        a, b = vl - vl.mean(0), vr - vr.mean(0)
        symmetry = float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-12))
    else:
        symmetry = 0.0
    reach = float(max(np.linalg.norm(left[:, :2], axis=1).max(), np.linalg.norm(right[:, :2], axis=1).max()))
    size = float(max(np.linalg.norm(left.max(0) - left.min(0)), np.linalg.norm(right.max(0) - right.min(0))))
    height = float(max(left[:, 2].max(), right[:, 2].max()))
    n_strokes = strokes if strokes is not None else len(stroke_ends(speed, fps))
    readable = np.array([len(motion) / fps, sm, sp, reach, size, height, share, symmetry,
                         float((speed < HELD_SPEED).mean()), n_strokes])
    return shape, readable, label


@dataclass
class Normalizer:
    """Group-wise normalization of shape vectors (see the module docstring). Fit on the vocabulary's units only
    (never on held-out speakers), then applied to anything (held-out units, generated motion)."""

    mean: np.ndarray
    group_sd: np.ndarray  # (SHAPE_DIM,): each number's group spread
    weight: np.ndarray  # (SHAPE_DIM,): group weight / sqrt(group size)

    @classmethod
    def fit(cls, shape: np.ndarray) -> "Normalizer":
        mean = shape.mean(0)
        c = shape - mean
        sd, w = np.zeros(SHAPE_DIM), np.zeros(SHAPE_DIM)
        k = 0
        for g, n in GROUPS:
            sd[k:k + n] = np.sqrt((c[:, k:k + n] ** 2).sum(1).mean() / n) + 1e-9
            w[k:k + n] = GROUP_WEIGHTS[g] / np.sqrt(n)
            k += n
        return cls(mean, sd, w)

    def __call__(self, shape: np.ndarray) -> np.ndarray:
        return (shape - self.mean) / self.group_sd * self.weight

    def to_dict(self) -> dict:
        return {"norm_mean": self.mean, "norm_group_sd": self.group_sd, "norm_weight": self.weight}

    @classmethod
    def from_dict(cls, d) -> "Normalizer":
        return cls(np.asarray(d["norm_mean"]), np.asarray(d["norm_group_sd"]), np.asarray(d["norm_weight"]))


def library_descriptors(library: Path, unit_strokes: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """Descriptors of every unit of a library ``.npz`` (``library.build``). ``unit_strokes``: (n_units, 12) stroke
    frames from ``Units.strokes`` (NaN = none), so strokes are counted with their clip around them."""
    L = np.load(library)
    fps = float(L["fps"])
    motion, jp = L["motion"], L["joint_pos"]
    off = L["clip_offset"].astype(int)
    uc, ua, ub = (L[k].astype(int) for k in ("unit_clip", "unit_start", "unit_end"))
    n = len(uc)
    shape, readable, arms = np.zeros((n, SHAPE_DIM)), np.zeros((n, len(READABLE))), np.zeros(n, np.int8)
    for u in range(n):
        sl = slice(off[uc[u]] + ua[u], off[uc[u]] + ub[u])
        ns = int(np.isfinite(unit_strokes[u]).sum()) if unit_strokes is not None else None
        shape[u], readable[u], arms[u] = unit_descriptors(motion[sl], jp[sl], fps, ns)
    return {"shape": shape, "readable": readable, "arms": arms}


def describe(readable: np.ndarray, arms: int) -> str:
    """A short phrase for people: 'both arms, wide, fast, chest height, 2 strokes'."""
    r = dict(zip(READABLE, readable))
    side = ("hands still", "left arm", "right arm", "both arms")[arms]
    if arms == 3 and r["symmetry"] > 0.5:
        side += " mirrored"
    # Thresholds near library v0's quartiles (2026-11-14): size 0.08 / 0.26 m, mean speed 0.20 / 0.52 m/s (both
    # hands summed), highest hand 0.05 / 0.18 m above the trunk origin.
    size = "small" if r["size_m"] < 0.08 else "wide" if r["size_m"] > 0.26 else "medium"
    pace = "slow" if r["speed_mean"] < 0.20 else "fast" if r["speed_mean"] > 0.52 else "brisk"
    h = r["height_m"]
    height = "low" if h < 0.0 else "waist height" if h < 0.12 else "chest height" if h < 0.25 else "high"
    held = ", mostly held" if r["held_frac"] > 0.6 else ""
    return f"{side}, {size}, {pace}, {height}, {int(r['strokes'])} stroke{'s' * (int(r['strokes']) != 1)}{held}"
