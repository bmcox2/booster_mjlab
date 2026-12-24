"""Check videos for presenter clips (track G pilot), three panels with the lecture's sound:
  1. the lecture shot,
  2. the K1 reference played back exactly (no physics): what retargeting made of the person,
  3. the deployable tracker (sim2sim, plain MuJoCo, placed on the clip's first frame like eval-tracking) following it.
So a problem in 2 is the retarget's (or GVHMR's), one only in 3 is the tracker's.

    uv run python tools/presenter_sidebyside.py --spec tools/datasets/presenter_v0.toml --n 10 [--seed 0]
    uv run python tools/presenter_sidebyside.py --spec ... --clips zelenski_L26_s004_t5-15 ...
Writes <out_dir>/sidebyside/<clip>.mp4 and a summary line per clip (sim2sim's hand error, falls).
The K1 is filmed from where the lecture camera was: GVHMR's in-camera pelvis orientation says how far the person
faces away from the camera (mean over the clip), and the sim camera is turned by the same angle from the K1's front.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
RUN = "bmcox2-university-of-illinois-urbana-champaign/mjlab/rx07jnc3"


def mean_heading_deg(quat_wxyz: np.ndarray) -> float:
    w, x, y, z = quat_wxyz.T
    yaw = np.arctan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return float(np.degrees(np.arctan2(np.sin(yaw).mean(), np.cos(yaw).mean())))


def facing_in_camera_deg(hmr_pt: Path, a: float, b: float) -> float:
    """Mean angle the person's pelvis faces away from the camera over [a, b) s of the take (0 = facing the camera,
    + = turned toward image right), from GVHMR's in-camera SMPL orientation (camera x right, y down, z forward)."""
    import torch
    from scipy.spatial.transform import Rotation as R
    go = torch.load(hmr_pt, map_location="cpu", weights_only=True)["smpl_params_incam"]["global_orient"].numpy()
    fwd = R.from_rotvec(go[int(a * 30):int(b * 30)]).apply([0, 0, 1])
    ang = np.arctan2(fwd[:, 0], -fwd[:, 2])
    return float(np.degrees(np.arctan2(np.sin(ang).mean(), np.cos(ang).mean())))


def sim_video(args, combined: Path, name: str, az: float, dst: Path, kinematic: bool) -> str:
    cmd = ["uv", "run", "sim2sim", *(["--policy", str(args.policy)] if args.policy else ["--wandb-run-path", args.wandb_run_path]),
           "--motion-file", str(combined),
           "--clip", name, "--start", "reference", "--hold-end-s", "0", "--video", str(dst), "--video-azimuth", f"{az:.1f}"]
    if kinematic:
        cmd.append("--kinematic")
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, env={**os.environ, "MUJOCO_GL": "egl"})
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])
    return next((ln.strip() for ln in r.stdout.splitlines()[::-1] if re.match(r"\s*run", ln)), "?")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--set", default="train", help="which combined file (presenter-v0-<set>.npz)")
    ap.add_argument("--clips", nargs="*", default=[])
    ap.add_argument("--n", type=int, default=10, help="random clips when --clips is not given")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--wandb-run-path", default=RUN)
    ap.add_argument("--policy", type=Path, default=None, help="local policy.onnx of that run, when W&B can't be reached")
    args = ap.parse_args()

    spec = tomllib.loads(args.spec.read_text())
    out = Path(spec["out_dir"]).expanduser()
    combined = out / "combined" / f"{spec['name']}-{args.set}.npz"
    z = np.load(combined)
    names = [str(n) for n in z["clip_names"]]
    starts = np.concatenate([[0], np.cumsum(z["clip_lengths"])])
    clips = {c["name"]: c for t in json.loads((out / "segments.json").read_text())["takes"] for c in t.get("clips", [])}
    pick = args.clips or random.Random(args.seed).sample(names, min(args.n, len(names)))
    dst = out / "sidebyside"
    dst.mkdir(exist_ok=True)

    for name in pick:
        i = names.index(name)
        c = clips[name]
        a, b = c["start"], c["end"]
        take = c["take"]
        facing = facing_in_camera_deg(out / "hmr" / take / "hmr4d_results.pt", a, b)
        # MuJoCo's camera looks along (cos az, sin az); a robot heading psi then appears turned toward image right
        # by psi - az - 180, so az = psi + 180 - facing films it from the lecture camera's angle.
        az = 180.0 + mean_heading_deg(z["body_quat_w"][starts[i]:starts[i + 1], 0]) - facing
        ref_mp4, sim_mp4 = dst / f"{name}_ref.mp4", dst / f"{name}_sim.mp4"
        try:
            sim_video(args, combined, name, az, ref_mp4, kinematic=True)
            summary = sim_video(args, combined, name, az, sim_mp4, kinematic=False)
        except RuntimeError as e:
            print(f"[sidebyside] {name}: sim2sim failed\n{e}", file=sys.stderr)
            continue
        label = "drawtext=fontsize=18:fontcolor=yellow:x=8:y=8:text="
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                        "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", str(out / "cut" / f"{take}.mp4"),
                        "-i", str(ref_mp4), "-i", str(sim_mp4),
                        "-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", str(out / "audio" / f"{take}.wav"),
                        "-filter_complex",
                        f"[0:v]scale=-2:480,fps=30,setpts=PTS-STARTPTS,{label}'{name}'[l];"
                        f"[1:v]fps=30,setpts=PTS-STARTPTS,{label}'K1 reference (retarget)'[m];"
                        f"[2:v]fps=30,setpts=PTS-STARTPTS,{label}'tracker ({args.wandb_run_path.split("/")[-1]})'[r];"
                        "[l][m][r]hstack=inputs=3:shortest=1[v]",
                        "-map", "[v]", "-map", "3:a", "-c:v", "libx264", "-crf", "20", "-c:a", "aac", "-shortest",
                        str(dst / f"{name}.mp4")], check=True)
        ref_mp4.unlink()
        sim_mp4.unlink()
        print(f"[sidebyside] {name} ({c['tier']}, {c['framing']}, {b - a:.0f} s, faces {facing:+.0f} deg from the camera): "
              f"{summary}", flush=True)

if __name__ == "__main__":
    main()
