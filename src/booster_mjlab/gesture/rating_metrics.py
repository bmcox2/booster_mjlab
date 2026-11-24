"""Numbers on the rating clips, next to what people rated (motion-vocabulary plan, E1-E2 item 4).

``uv run vocab rating-metrics [--round logs/gesture/rating/e2] [--ratings <ratings.json>]``

Reads ``poses.npz`` of a rating round (``vocab rating-clips``: the frames people watched, as qpos at 50 fps) and
measures every clip x version:

**Trunk** (the K1 has no waist: trunk = the floating base). "Side-to-side twitch / leaning" in the round-1 notes.
- ``lat_cm_s``: RMS sideways speed of the trunk over the feet (cm/s), in the stance frame;
- ``roll_deg_s`` / ``yaw_deg_s``: RMS roll rate and RMS turn rate of the trunk against the feet (deg/s);
- ``twitch``: fast sideways trunk movements per 10 s: peaks of the sideways speed above ``TWITCH_CM_S``;
- ``lat_range_cm``: how far the trunk travels sideways in the clip (5th-95th percentile).

**Hands** (trunk frame, ``motion.hand_features``).
- ``jitter_cm_s``: RMS of the hand velocity above ``JITTER_HZ`` (both hands): fast shaking that isn't a gesture;
- ``flicks``: hand speed peaks narrower than 0.2 s per 10 s (a quick back-and-forth);
- ``arm_jitter_deg_s``: the same high-pass on the 8 arm joints (RMS over joints): jitter that comes from the joints.

**Rest / gesture contrast** ("hands at the sides, then a clear gesture" in Boston's notes).
- ``rest``: share of frames with the hands held (speed below ``descriptors.HELD_SPEED``);
- ``down``: share of frames with both hands low (within ``DOWN_M`` of the lowest hand height in the round);
- ``front_still``: share of frames with a hand raised but held (the "hands in front, not doing much" complaint);
- ``p90_m_s``: 90th percentile of hand speed (how big the big moments are);
- ``contrast``: p90 / median hand speed;
- ``bursts``: gestures that start from rest per 10 s: a hand speed peak above ``BURST_M_S`` within 1 s after at
  least 0.4 s of held hands.

With ``--ratings`` (the page's ratings doc, as for ``tools/rating_summary.py``): the correlation of every number with
the mean "looks natural" and "fits the speech" scores, over all clip x version pairs and within clips (each clip's
mean removed, so it compares versions of the same speech).

Output: a table per version, ``<round>/metrics.json`` (per clip x version) and the correlations.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks, peak_widths

from booster_mjlab.gesture import motion as M
from booster_mjlab.gesture.descriptors import ARMS, HELD_SPEED

FPS = 50.0
JITTER_HZ = 5.0
TWITCH_CM_S = 8.0
DOWN_M = 0.10
BURST_M_S = 0.8
METRICS = ("lat_cm_s", "roll_deg_s", "yaw_deg_s", "twitch", "lat_range_cm", "jitter_cm_s", "flicks",
           "arm_jitter_deg_s", "rest", "down", "front_still", "p90_m_s", "contrast", "bursts")


@dataclass
class RatingMetricsCfg:
    round: Path = Path("logs/gesture/rating/e2")
    ratings: Path | None = None
    """Ratings doc of the round's page (JSON with ``sessions``); adds the correlations."""


def highpass(x: np.ndarray, hz: float, fps: float = FPS) -> np.ndarray:
    b, a = butter(2, hz / (fps / 2), "high")
    return filtfilt(b, a, x, axis=0)


def body_poses(qpos: np.ndarray, g) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Forward kinematics of (T, 29) qpos -> world body positions / quaternions and the body names."""
    import mujoco

    names = [g.rob.body(b).name for b in range(1, g.rob.nbody)]
    bp, bq = np.zeros((len(qpos), len(names), 3)), np.zeros((len(qpos), len(names), 4))
    d = g.data
    for k, q in enumerate(qpos):
        d.qpos[:] = g.rob.qpos0
        d.qpos[:29] = q
        mujoco.mj_kinematics(g.rob, d)
        bp[k], bq[k] = d.xpos[1:], d.xquat[1:]
    return bp, bq, names


def trunk_metrics(bp: np.ndarray, bq: np.ndarray, names: list[str]) -> dict:
    t, lf, rf = names.index(M.TRUNK), names.index(M.FEET[0]), names.index(M.FEET[1])
    mid = (bp[:, lf, :2] + bp[:, rf, :2]) / 2
    across = bp[:, lf, :2] - bp[:, rf, :2]
    across /= np.linalg.norm(across, axis=1, keepdims=True)  # unit vector to the stance's left
    lat = np.einsum("ti,ti->t", bp[:, t, :2] - mid, across)
    R = M.quat_to_matrix(bq[:, t])
    roll = np.arctan2(R[:, 2, 1], R[:, 2, 2])
    yaw = np.unwrap(M.twist(bp, bq, names))
    v = np.gradient(lat) * FPS * 100  # cm/s
    peaks, _ = find_peaks(np.abs(v), height=TWITCH_CM_S, distance=int(0.2 * FPS))
    rms = lambda x: float(np.sqrt(np.mean(x ** 2)))  # noqa: E731
    return {"lat_cm_s": rms(v), "roll_deg_s": rms(np.degrees(np.gradient(roll) * FPS)),
            "yaw_deg_s": rms(np.degrees(np.gradient(yaw) * FPS)), "twitch": len(peaks) / (len(lat) / FPS / 10),
            "lat_range_cm": float(np.percentile(lat, 95) - np.percentile(lat, 5)) * 100}


def hand_metrics(mot: np.ndarray, joints: np.ndarray, floor_z: float) -> dict:
    """``mot``: (T, 9) ``MOTION_FEATURES``; ``joints``: (T, 22) in MuJoCo order; ``floor_z``: the lowest hand height
    (trunk frame) of the round, the "hands at the sides" level."""
    speed = mot[:, 2]
    T = len(mot) / FPS / 10  # units of 10 s
    hv = np.gradient(mot[:, 3:9], axis=0) * FPS
    jit = highpass(hv, JITTER_HZ)
    aj = highpass(np.gradient(joints[:, ARMS], axis=0) * FPS, JITTER_HZ)
    flicks = 0
    for col in (0, 1):
        pk, _ = find_peaks(mot[:, col], height=0.5, prominence=0.3)
        flicks += int((peak_widths(mot[:, col], pk, rel_height=0.5)[0] < 0.2 * FPS).sum()) if len(pk) else 0
    held = speed < HELD_SPEED
    low = (mot[:, 5] < floor_z + DOWN_M) & (mot[:, 8] < floor_z + DOWN_M)
    # Gestures out of rest: a peak within 1 s after >= 0.4 s of held hands.
    run = np.zeros(len(held), int)
    for i, h in enumerate(held):
        run[i] = (run[i - 1] + 1 if i else 1) if h else 0
    rested = np.flatnonzero(run >= int(0.4 * FPS))
    pk, _ = find_peaks(speed, height=BURST_M_S, distance=int(0.5 * FPS))
    bursts = sum(bool(len(rested) and np.any((rested < p) & (rested >= p - int(1.0 * FPS)))) for p in pk)
    return {"jitter_cm_s": float(np.sqrt(np.mean((jit ** 2).sum(1)))) * 100, "flicks": flicks / T,
            "arm_jitter_deg_s": float(np.degrees(np.sqrt(np.mean(aj ** 2)))),
            "rest": float(held.mean()), "down": float(low.mean()), "front_still": float((held & ~low).mean()),
            "p90_m_s": float(np.percentile(speed, 90)),
            "contrast": float(np.percentile(speed, 90) / (np.median(speed) + 0.02)), "bursts": bursts / T}


def mean_ratings(ratings: Path, key: dict) -> dict[tuple[str, str], tuple[float, float]]:
    """(clip id, version) -> mean (natural, fit) over raters."""
    d = json.loads(ratings.read_text())
    acc: dict[tuple[str, str], list] = {}
    for s in d["sessions"].values():
        for c, r in s["clips"].items():
            for code, ver in key["codes"].items():
                if r["natural"].get(code) is not None and r["fit"].get(code) is not None:
                    acc.setdefault((c, ver), []).append((r["natural"][code], r["fit"][code]))
    return {k: tuple(np.mean(v, axis=0)) for k, v in acc.items()}


def rating_metrics(cfg: RatingMetricsCfg) -> Path:
    from booster_mjlab.gesture.generate import _tool

    z = np.load(cfg.round / "poses.npz")
    versions = list(dict.fromkeys(k.split("/")[0] for k in z.files if "/" in k))
    clips = sorted({k.split("/")[1] for k in z.files if "/" in k})
    gc = _tool("ground_clip")
    g = gc.Grounder(gc.DEFAULT_GMR_XML, gc.DEFAULT_ROBOT_XML)
    fk = {}
    for ver in versions:
        for c in clips:
            q = z[f"{ver}/{c}"]
            bp, bq, names = body_poses(q, g)
            fk[ver, c] = (bp, bq, M.hand_features(bp, bq, names, FPS), q[:, 7:29])
    floor_z = float(np.percentile(np.concatenate([np.minimum(f[2][:, 5], f[2][:, 8]) for f in fk.values()]), 5))
    rows = {(ver, c): {**trunk_metrics(bp, bq, names), **hand_metrics(mot, jp, floor_z)}
            for (ver, c), (bp, bq, mot, jp) in fk.items()}

    print(f"{cfg.round}: {len(clips)} clips x {len(versions)} versions; hands-down level z = {floor_z:.2f} m (trunk frame)")
    print(f"{'':10}" + "".join(f"{m:>17}" for m in METRICS))
    for ver in versions:
        print(f"{ver:10}" + "".join(f"{np.mean([rows[ver, c][m] for c in clips]):17.2f}" for m in METRICS))
    out = {"floor_z": floor_z, "rows": [{"version": ver, "clip": c, **r} for (ver, c), r in rows.items()]}

    if cfg.ratings:
        key = json.loads((cfg.round / "key.json").read_text())
        R = mean_ratings(cfg.ratings, key)
        pairs = [(ver, c) for ver in versions for c in clips if (c, ver) in R]
        rated = np.array([R[c, ver] for ver, c in pairs])  # (n, 2)
        cl = np.array([c for _, c in pairs])

        def within(x: np.ndarray) -> np.ndarray:  # remove each clip's mean
            return x - np.array([x[cl == c].mean(0) for c in cl])

        corr = lambda a, b: float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else float("nan")  # noqa: E731
        print(f"\nCorrelation with the mean ratings ({len(pairs)} clip x version pairs; 'within' = each clip's mean "
              f"removed; |r| > ~{1.96 / np.sqrt(max(len(pairs) - 1, 1)):.2f} is beyond chance at this size)")
        print(f"{'':17} {'natural':>8} {'within':>8} {'fit':>8} {'within':>8}")
        out["correlation"] = {}
        for m in METRICS:
            x = np.array([rows[p][m] for p in pairs])
            c4 = [corr(x, rated[:, 0]), corr(within(x), within(rated[:, 0])), corr(x, rated[:, 1]),
                  corr(within(x), within(rated[:, 1]))]
            out["correlation"][m] = dict(zip(("natural", "natural_within", "fit", "fit_within"), c4))
            print(f"{m:17} " + " ".join(f"{v:+8.2f}" for v in c4))
        for (ver, c), r in rows.items():
            if (c, ver) in R:
                next(o for o in out["rows"] if o["version"] == ver and o["clip"] == c).update(
                    natural=float(R[c, ver][0]), fit=float(R[c, ver][1]))
    path = cfg.round / "metrics.json"
    path.write_text(json.dumps(out, indent=1))
    print(f"[rating-metrics] {path}")
    return path
