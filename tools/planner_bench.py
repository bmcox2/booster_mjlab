"""Planner bench (motion-vocabulary plan, step V7): a recorded session through the gesture planner, no physics.

Reports what the runtime budget in notes/plans/motion_tokens_plan.md ("Decisions") is about:
- **startup**: a fresh process until the planner is ready (units + stream + 5 s of idle), and its peak RAM;
- **piece planning** (``speak``): median / p95 / max ms per piece, and per stage;
- **first published frames**: ms from a piece (or the pre-start) arriving to its first frames being published.

Each configuration runs in its own process (clean startup and RAM numbers). The session is replayed on a virtual
clock (``gesture/stream_replay.py``), so every configuration plans exactly the same thing.

    uv run python tools/planner_bench.py                                   # v0: library vs units file, npz vs mmap clips
    uv run python tools/planner_bench.py --configs units:mmap --session speech/runs/<session>
    # On the K1 (after Thursday): the same command with the robot's p2venv and its copies of the files.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

DATA = Path.home() / "robotics/data/gesture"
SESSION = Path("speech/runs/2026-11-14_14-39-28")


def run_one(source: str, pack: str, version: str, session: str, speaker: str | None, turns: int | None) -> dict:
    """In this (fresh) process: start the planner as `gesture live` does, replay, measure."""
    import os
    import resource
    import time

    t0 = time.perf_counter()
    from booster_mjlab.gesture import stream_replay as R
    from booster_mjlab.gesture import units_file as U
    from booster_mjlab.gesture.generate import CLIP_PACK_ENV, Units

    if pack == "mmap":
        U.use_clip_pack(DATA / f"clips_{version}")
    else:
        os.environ[CLIP_PACK_ENV] = str(DATA / f"clips_{version}.npz")
    t1 = time.perf_counter()
    units = Units(DATA / f"library_{version}.npz") if source == "library" else U.load_units(DATA / f"units_{version}.npz")
    t2 = time.perf_counter()
    st = U._make_stream(units, speaker)
    while st.n < round(5.0 * 50):
        st.extend_idle()
    t3 = time.perf_counter()
    rss_ready = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    stats = R.replay(st, Path(session), max_turns=turns)
    stages = {}
    for c in stats.calls:
        for k, v in (c.get("stages_ms") or {}).items():
            stages.setdefault(k, []).append(v)
    import numpy as np

    return {"config": f"{source}:{pack}", "version": version, "imports_s": t1 - t0, "units_s": t2 - t1,
            "stream_s": t3 - t2, "startup_s": t3 - t0, "peak_mb_ready": rss_ready,
            "peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, "session_s": stats.seconds,
            "calls": R.summarize(stats),
            "piece_stages_ms": {k: {"median": float(np.median(v)), "max": float(np.max(v))} for k, v in stages.items()}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", default="v0", help="library / units / clips version (files in ~/robotics/data/gesture)")
    ap.add_argument("--configs", nargs="+", default=["library:npz", "units:npz", "units:mmap"],
                    help="<library|units>:<npz|mmap>")
    ap.add_argument("--session", default=str(SESSION))
    ap.add_argument("--speaker", default="9_miranda", help="persona ('none' = all speakers)")
    ap.add_argument("--turns", type=int, default=None)
    ap.add_argument("--out", type=Path, default=Path("logs/gesture/vocab/planner_bench.jsonl"))
    ap.add_argument("--_child", nargs=6, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a._child:
        src, pack, ver, session, spk, turns = a._child
        print(json.dumps(run_one(src, pack, ver, session, None if spk == "none" else spk,
                                 None if turns == "none" else int(turns))))
        return
    rows = []
    for c in a.configs:
        src, pack = c.split(":")
        p = subprocess.run([sys.executable, __file__, "--_child", src, pack, a.version, a.session, a.speaker,
                            str(a.turns) if a.turns else "none"], capture_output=True, text=True)
        if p.returncode:
            print(p.stderr[-3000:])
            raise SystemExit(f"{c} failed")
        r = json.loads(p.stdout.strip().splitlines()[-1])
        rows.append(r)
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with open(a.out, "a") as f:
            f.write(json.dumps({**r, "session": a.session, "speaker": a.speaker, "host": __import__("socket").gethostname()}) + "\n")
    print(f"\n{a.session} ({rows[0]['session_s']:.0f} s), persona {a.speaker}, {a.version}")
    print(f"{'config':12} {'startup s':>9} {'(units s)':>9} {'RAM MB':>7} {'piece ms med/p95/max':>21} "
          f"{'first frames ms med/max':>24} {'pre-start first ms':>18}")
    for r in rows:
        p, ps = r["calls"].get("piece", {}), r["calls"].get("pre_start", {})
        print(f"{r['config']:12} {r['startup_s']:9.2f} {r['units_s']:9.2f} {r['peak_mb']:7.0f} "
              f"{p.get('median_ms', 0):7.0f}/{p.get('p95_ms', 0):5.0f}/{p.get('max_ms', 0):5.0f} "
              f"{p.get('first_median_ms', 0):12.0f}/{p.get('first_max_ms', 0):5.0f} "
              f"{ps.get('first_median_ms', 0):10.0f}/{ps.get('first_max_ms', 0):5.0f}")
    for r in rows:
        print(f"{r['config']:12} piece stages (median / max ms): "
              + ", ".join(f"{k} {v['median']:.0f}/{v['max']:.0f}" for k, v in r["piece_stages_ms"].items()))
    print("Budget (Orin): first frames <= 50 ms, piece planning <= 250 ms, startup <= 20 s, RAM <= 1 GB")


if __name__ == "__main__":
    main()
