"""sim2sim over many clips in parallel: the robot-style check (start from standing, sensor delay, pushes) per clip.

Runs ``uv run sim2sim`` once per (clip, delay) with ``--push``, ``--jobs`` at a time, and writes one JSON with every
run's last line parsed (falls, hands cm, drift, foot slip, heading) plus a summary per delay. For the ∇Mimic vs
y1r48dhc comparison (notes/plans/nablamimic_plan.md, phase 6: "sim2sim with delay has no falls").

    uv run python tools/nabla/sim2sim_batch.py --policy logs/nabla/<run>_<ckpt>/policy.onnx \\
        --motion-file <heldout-val.npz> --label nabla_B --delays 1 2 --jobs 6
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

LINE = re.compile(r"\[sim2sim\] (\d+)/(\d+) without a fall, hands ([\d.]+) cm, worst drift ([\d.]+) cm, "
                  r"foot slip ([\d.]+) cm, heading ([\d.]+) deg")


def one(policy: str, motion: str, clip: str, delay: int, runs: int) -> dict:
    cmd = ["nice", "-n", "10", "uv", "run", "sim2sim", "--policy", policy, "--motion-file", motion, "--clip", clip,
           "--obs-delay-steps", str(delay), "--push", "--runs", str(runs)]
    out = subprocess.run(cmd, capture_output=True, text=True)
    m = None
    for line in out.stdout.splitlines()[::-1]:
        m = LINE.search(line)
        if m:
            break
    if m is None:
        return {"clip": clip, "delay": delay, "error": (out.stderr or out.stdout)[-400:]}
    ok, n, hands, drift, slip, heading = m.groups()
    return {"clip": clip, "delay": delay, "ok": int(ok), "runs": int(n), "hands_cm": float(hands),
            "drift_cm": float(drift), "foot_slip_cm": float(slip), "heading_deg": float(heading)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--policy", required=True)
    ap.add_argument("--motion-file", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--clips", nargs="*", default=None, help="default: every clip in the file")
    ap.add_argument("--delays", nargs="+", type=int, default=[1, 2])
    ap.add_argument("--runs", type=int, default=1, help="push seeds per clip")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--out-dir", type=Path, default=Path("logs/eval/sim2sim"))
    a = ap.parse_args()
    motion = str(Path(a.motion_file).expanduser())
    clips = a.clips or [str(c) for c in np.load(motion)["clip_names"]]
    tasks = [(c, d) for d in a.delays for c in clips]
    print(f"[sim2sim_batch] {a.label}: {len(clips)} clips x delays {a.delays}, {a.jobs} at a time", flush=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        results = list(ex.map(lambda t: one(a.policy, motion, t[0], t[1], a.runs), tasks))
    summary = {}
    for d in a.delays:
        rs = [r for r in results if r["delay"] == d and "error" not in r]
        errs = [r for r in results if r["delay"] == d and "error" in r]
        falls = [r["clip"] for r in rs if r["ok"] < r["runs"]]
        summary[f"delay_{d}"] = {
            "clips": len(rs), "errors": len(errs), "clips_with_a_fall": len(falls), "fall_clips": falls,
            "hands_cm_mean": float(np.mean([r["hands_cm"] for r in rs])) if rs else None,
            "drift_cm_mean": float(np.mean([r["drift_cm"] for r in rs])) if rs else None,
            "foot_slip_cm_mean": float(np.mean([r["foot_slip_cm"] for r in rs])) if rs else None,
            "heading_deg_mean": float(np.mean([r["heading_deg"] for r in rs])) if rs else None,
        }
        s = summary[f"delay_{d}"]
        print(f"  delay {d} ({20 * d} ms) + pushes: {s['clips'] - s['clips_with_a_fall']}/{s['clips']} clips no fall, "
              f"hands {s['hands_cm_mean']:.2f} cm, drift {s['drift_cm_mean']:.1f} cm, foot slip "
              f"{s['foot_slip_cm_mean']:.1f} cm, heading {s['heading_deg_mean']:.1f} deg, errors {s['errors']}; "
              f"falls: {falls[:6]}", flush=True)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    out = a.out_dir / f"{a.label}_{Path(motion).stem}.json"
    out.write_text(json.dumps({"policy": a.policy, "motion": motion, "summary": summary, "runs": results}, indent=2))
    print(f"saved -> {out}")


if __name__ == "__main__":
    main()
