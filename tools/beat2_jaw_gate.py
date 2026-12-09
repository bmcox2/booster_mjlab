"""Jaw sync gate (``gesture/sync.py``) on every take of the motion-vocabulary sets, with a per-speaker table.

Motion-vocabulary plan, step V1.2 (notes/plans/motion_tokens_plan.md). A take whose jaw (from the motion capture) is more
than 0.2 s off its audio has gestures off by as much; such takes stay out of the library. Library v0 passed 298/310.

Results are cached per take in ``~/robotics/data/gesture/jaw_sync.json`` (keyed by take, invalidated when the wav's
size changes), so it can run while ``tools/beat2_fetch.py`` is still downloading and again afterwards.

    uv run python tools/beat2_jaw_gate.py                  # train-a, val, heldout
    uv run python tools/beat2_jaw_gate.py --sets train-a --workers 12
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

from beat2_fetch import ROOT, SEGMENTS, SETS, SUB, takes_by_set

from booster_mjlab.gesture.sync import MAX_LAG_S, jaw_sync

BEAT2 = ROOT / SUB
CACHE = Path.home() / "robotics/data/gesture/jaw_sync.json"


def _job(take: str) -> tuple[str, dict | None]:
    wav, smplx = BEAT2 / "wave16k" / f"{take}.wav", BEAT2 / "smplxflame_30" / f"{take}.npz"
    if not wav.exists() or not smplx.exists():
        return take, None
    return take, {**asdict(jaw_sync(smplx, wav)), "wav_bytes": wav.stat().st_size}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sets", nargs="+", default=list(SETS), choices=SETS)
    ap.add_argument("--segments", type=Path, default=SEGMENTS)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    sets = takes_by_set(args.segments)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    takes = sorted({t for s in args.sets for t in sets[s]})
    stale = [t for t in takes if (BEAT2 / "wave16k" / f"{t}.wav").exists()
             and cache.get(t, {}).get("wav_bytes") != (BEAT2 / "wave16k" / f"{t}.wav").stat().st_size]
    print(f"[jaw] {len(takes)} takes, {len(stale)} to check ({len(takes) - len(stale)} cached or without audio)")
    if stale:
        with ProcessPoolExecutor(args.workers) as pool:
            for i, (take, r) in enumerate(pool.map(_job, stale, chunksize=4), 1):
                if r is not None:
                    cache[take] = r
                if i % 100 == 0:
                    print(f"[jaw] {i}/{len(stale)}", flush=True)
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, indent=0, sort_keys=True))

    for s in args.sets:
        by = defaultdict(lambda: {"takes": 0, "checked": 0, "pass": 0, "fails": []})
        for t in sets[s]:
            spk = "_".join(t.split("_")[:2])
            row = by[spk]
            row["takes"] += 1
            if t in cache:
                row["checked"] += 1
                row["pass"] += cache[t]["passed"]
                if not cache[t]["passed"]:
                    row["fails"].append(f"{t.split('_', 2)[2]} {cache[t]['lag_s']:+.2f}")
        tot = {k: sum(r[k] for r in by.values()) for k in ("takes", "checked", "pass")}
        print(f"\n== {s}: {tot['pass']}/{tot['checked']} checked takes pass (|lag| <= {MAX_LAG_S} s); "
              f"{tot['takes'] - tot['checked']} of {tot['takes']} without audio yet")
        print(f"{'speaker':14} {'takes':>5} {'checked':>7} {'pass':>5} {'rate':>6}  failing takes (lag s)")
        for spk in sorted(by, key=lambda k: int(k.split("_")[0])):
            r = by[spk]
            rate = f"{100 * r['pass'] / r['checked']:.0f}%" if r["checked"] else "-"
            fails = ", ".join(r["fails"][:6]) + (f" (+{len(r['fails']) - 6})" if len(r["fails"]) > 6 else "")
            print(f"{spk:14} {r['takes']:5} {r['checked']:7} {r['pass']:5} {rate:>6}  {fails}")


if __name__ == "__main__":
    main()
