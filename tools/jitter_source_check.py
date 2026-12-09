"""Is the hand jitter in the K1 clips already in the human recording, or added by retargeting (GMR IK)?

Raters saw jittery hands in every version of the E2 clips, the real retargeted motion included (notes/archive/log_2026-11.md 2026-11-16).
For a sample of library clips per speaker this compares fast shaking (above 5 Hz) of the arms:

- **human**: shoulder + elbow rotations of the SMPL-X clip (``beat2_full_torso/smplx/<clip>.npz``, 30 fps), RMS
  angular speed above 5 Hz (deg/s);
- **K1**: the 8 arm joints of the retargeted clip in the library (50 fps), the same measure, and the hand position
  jitter (cm/s, trunk frame).

If K1 jitter follows the human's from clip to clip (high correlation, steady ratio), it is in the recording; clips
where the K1 shakes far more than its human are retargeting.

    uv run python tools/jitter_source_check.py [--per-speaker 80]
"""
import argparse
from pathlib import Path

import numpy as np
from scipy.signal import butter, filtfilt

DATA = Path.home() / "robotics/data"
HZ = 5.0


def hp_rms(x: np.ndarray, fps: float) -> float:
    b, a = butter(2, HZ / (fps / 2), "high")
    v = filtfilt(b, a, np.gradient(x, axis=0) * fps, axis=0)
    return float(np.sqrt(np.mean(v ** 2)))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--library", type=Path, default=DATA / "gesture/library_v1.npz")
    ap.add_argument("--per-speaker", type=int, default=80)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    L = np.load(args.library)
    names, spk, off, ln = L["clip_name"], L["clip_speaker"], L["clip_offset"], L["clip_length"]
    jp, mot = L["joint_pos"], L["motion"]
    rng = np.random.default_rng(args.seed)
    rows = []
    for s in sorted(set(spk), key=lambda x: int(x.split("_")[0])):
        idx = np.flatnonzero(spk == s)
        for i in rng.permutation(idx)[: args.per_speaker]:
            f = DATA / "beat2_full_torso/smplx" / f"{names[i]}.npz"
            if not f.exists() or ln[i] < 100:
                continue
            z = np.load(f)
            body = z["pose_body"].reshape(len(z["pose_body"]), 21, 3)[:, [15, 16, 17, 18]]  # shoulders, elbows
            fps_h = float(z["mocap_frame_rate"])
            sl = slice(off[i], off[i] + ln[i])
            rows.append((s, str(names[i]).split("_")[1], np.degrees(hp_rms(body.reshape(len(body), -1), fps_h)),
                         np.degrees(hp_rms(jp[sl, 2:10].astype(np.float64), 50.0)),
                         100 * hp_rms(mot[sl, 3:9].astype(np.float64), 50.0)))
    S = np.array([r[0] for r in rows])
    X = np.array([r[2:] for r in rows])
    print(f"{len(rows)} clips. Arm shaking above {HZ:.0f} Hz (RMS): human shoulders + elbows (deg/s), K1 arm joints (deg/s), "
          f"K1 hands (cm/s)")
    print(f"{'speaker':12} {'clips':>5} {'human':>7} {'K1 arms':>8} {'K1 hands':>9} {'K1/human':>9} {'r(clip)':>8}")
    for s in list(dict.fromkeys(S)) + ["ALL"]:
        m = np.ones(len(S), bool) if s == "ALL" else S == s
        h, k, d = X[m].T
        r = np.corrcoef(h, k)[0, 1] if m.sum() > 2 else float("nan")
        print(f"{s:12} {m.sum():5} {np.median(h):7.2f} {np.median(k):8.2f} {np.median(d):9.2f} {np.median(k / h):9.2f} {r:8.2f}")
    ratio = X[:, 1] / X[:, 0]
    worst = np.argsort(-ratio)[:8]
    print("K1 shakes most relative to its human (retargeting suspects): "
          + ", ".join(f"{rows[i][0]} x{ratio[i]:.1f}" for i in worst))
    print(f"clips where the K1 arm joints shake > 2x the human's: {100 * np.mean(ratio > 2):.1f}%")


if __name__ == "__main__":
    main()
