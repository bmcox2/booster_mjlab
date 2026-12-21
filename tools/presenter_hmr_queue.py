"""GVHMR speaker by speaker while the shot filter is still running (track G, G2; notes/plans/presentation_plan.md).

Takes up to --batch speakers (spec order) whose lectures all have a shot list (<data_dir>/shots/<course>/L<nn>.json,
written by tools/presenter_shots_all.py) and runs `presenter_batch.py --speakers <ids> --stages takes` (cut → GVHMR on
the club PC → takes). The club PC works through the batch without the laptop, checking for free RAM / GPU before each
speaker (tools/gvhmr_queue.sh), so a VPN drop costs nothing until the batch ends.
If the shared club PC has no room or is unreachable at the start, the batch exits non-zero and is retried later.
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


def next_batch(pending: list[str], lists: dict[str, list[Path]], size: int) -> list[str]:
    """The first `size` pending speakers whose shot lists are all there (fewer if fewer are ready)."""
    return [s for s in pending if all(p.exists() for p in lists[s])][:size]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--speakers", nargs="+", default=None, help="only these (default: all, in spec order)")
    ap.add_argument("--retry-min", type=float, default=20.0, help="wait before retrying a speaker whose run failed")
    ap.add_argument("--batch", type=int, default=2, help="speakers per run on the club PC (it checks for room before each)")
    ap.add_argument("--max-tries", type=int, default=12)
    args = ap.parse_args()
    spec = tomllib.loads(args.spec.read_text())
    data_dir = expand(spec["data_dir"])
    speakers = [sp for sp in spec["speaker"] if not args.speakers or sp["id"] in args.speakers]
    lists = {sp["id"]: [data_dir / "shots" / sp["course"] / f"{lecture_id(lec)}.json" for lec in sp["lectures"]]
             for sp in speakers}
    pending = list(lists)
    while pending:
        batch = next_batch(pending, lists, args.batch)
        if not batch:
            log(f"{pending[0]}: waiting for {sum(not p.exists() for p in lists[pending[0]])} shot list(s)")
            while not (batch := next_batch(pending, lists, args.batch)):
                time.sleep(120)
        name = " + ".join(batch)
        for attempt in range(1, args.max_tries + 1):
            log(f"{name}: cut + GVHMR + takes (try {attempt})")
            r = subprocess.run(["uv", "run", "python", "tools/presenter_batch.py", "--spec", str(args.spec),
                                "--speakers", *batch, "--stages", "takes"], cwd=REPO)
            if r.returncode == 0:
                log(f"{name}: done")
                break
            log(f"{name}: batch exited {r.returncode}; retrying in {args.retry_min:.0f} min")
            time.sleep(args.retry_min * 60)
        else:
            log(f"{name}: gave up after {args.max_tries} tries")
        pending = [p for p in pending if p not in batch]
    log("queue finished")
    sys.exit(0)


if __name__ == "__main__":
    main()
