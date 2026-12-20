"""GVHMR speaker by speaker while the shot filter is still running (track G, G2; notes/plans/presentation_plan.md).

For each speaker in spec order: wait until every one of its lectures has a shot list
(<data_dir>/shots/<course>/L<nn>.json, written by tools/presenter_shots_all.py), then run
`presenter_batch.py --speakers <id> --stages takes` (cut → GVHMR on the club PC → takes). One GVHMR run at a time.
If the shared club PC has no room or is unreachable, the batch exits non-zero and the speaker is retried later.
Afterwards run presenter_batch over all speakers once (segment → … → combine).

  uv run python tools/presenter_hmr_queue.py --spec tools/datasets/presenter_v2.toml [--speakers ...]
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def expand(p: str) -> Path:
    q = Path(os.path.expanduser(p))
    return q if q.is_absolute() else REPO / q


def lecture_id(file: str) -> str:  # same rule as presenter_batch.lecture_id
    return f"L{int(re.findall(r'(\d+)', Path(file).stem)[-1]):02d}"


def log(msg: str) -> None:
    print(f"{datetime.now():%m-%d %H:%M} {msg}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--speakers", nargs="+", default=None, help="only these (default: all, in spec order)")
    ap.add_argument("--retry-min", type=float, default=20.0, help="wait before retrying a speaker whose run failed")
    ap.add_argument("--max-tries", type=int, default=12)
    args = ap.parse_args()
    spec = tomllib.loads(args.spec.read_text())
    data_dir = expand(spec["data_dir"])
    speakers = [sp for sp in spec["speaker"] if not args.speakers or sp["id"] in args.speakers]
    for sp in speakers:
        shots = [data_dir / "shots" / sp["course"] / f"{lecture_id(lec)}.json" for lec in sp["lectures"]]
        missing = [p for p in shots if not p.exists()]
        if missing:
            log(f"{sp['id']}: waiting for {len(missing)} shot list(s)")
        while any(not p.exists() for p in shots):
            time.sleep(120)
        for attempt in range(1, args.max_tries + 1):
            log(f"{sp['id']}: cut + GVHMR + takes (try {attempt})")
            r = subprocess.run(["uv", "run", "python", "tools/presenter_batch.py", "--spec", str(args.spec),
                                "--speakers", sp["id"], "--stages", "takes"], cwd=REPO)
            if r.returncode == 0:
                log(f"{sp['id']}: done")
                break
            log(f"{sp['id']}: batch exited {r.returncode}; retrying in {args.retry_min:.0f} min")
            time.sleep(args.retry_min * 60)
        else:
            log(f"{sp['id']}: gave up after {args.max_tries} tries")
    log("queue finished")
    sys.exit(0)


if __name__ == "__main__":
    main()
