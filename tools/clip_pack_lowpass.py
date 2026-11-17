"""A copy of a clip pack folder with the head and arm joints low-pass filtered (zero phase), to test whether the hand
jitter people saw goes away without changing the gestures.

The jitter is in the human recordings, not from retargeting (``tools/jitter_source_check.py``, 2026-11-17: K1 arm
shaking above 5 Hz follows the human's, r 0.90, ratio 0.91). Legs and the root are left alone (foot lock redoes the
legs). Not used by the robot: a rating version (``rating.PRESETS['v0_lp']``).

    uv run python tools/clip_pack_lowpass.py [--src ~/robotics/data/gesture/clips_v0] [--hz 6]
"""
import argparse
import shutil
from pathlib import Path

import numpy as np
from scipy.signal import butter, filtfilt

ap = argparse.ArgumentParser()
ap.add_argument("--src", type=Path, default=Path.home() / "robotics/data/gesture/clips_v0")
ap.add_argument("--hz", type=float, default=6.0)
ap.add_argument("--fps", type=float, default=30.0)  # clip packs hold the source clips at generate.PKL_FPS
args = ap.parse_args()
dst = args.src.with_name(f"{args.src.name}_lp{args.hz:g}")
dst.mkdir(exist_ok=True)
for f in ("names.npy", "offsets.npy", "root_pos.npy", "root_rot.npy"):
    shutil.copy2(args.src / f, dst / f)
off = np.load(args.src / "offsets.npy")
dof = np.load(args.src / "dof_pos.npy").copy()
b, a = butter(2, args.hz / (args.fps / 2))
moved = []
for o0, o1 in zip(off[:-1], off[1:]):
    if o1 - o0 > 20:
        x = dof[o0:o1, :10].astype(np.float64)
        y = filtfilt(b, a, x, axis=0)
        moved.append(np.abs(y - x).max())
        dof[o0:o1, :10] = y
np.save(dst / "dof_pos.npy", dof)
print(f"{len(off) - 1} clips -> {dst}; largest change of a joint: median {np.degrees(np.median(moved)):.1f} deg, "
      f"max {np.degrees(np.max(moved)):.1f} deg per clip")
