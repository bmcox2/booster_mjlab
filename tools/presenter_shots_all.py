"""Run the shot filter (tools/presenter_shots.py) on every lecture of a presenter spec (track G, G2 "shots").

Lectures are taken in spec order (speaker by speaker, so a speaker's shot lists finish together and its GVHMR can
start while later speakers are still filtered). A lecture still downloading (no file yet, or presenter_fetch's .part)
is waited for; finished ones are skipped. Output per lecture, as in the pilot: <data_dir>/shots/<course>/L<nn>.json,
.jpg (contact sheet) and .log. Runs in the shot filter's own CPU venv, a few lectures at once with fewer threads each.

  uv run python tools/presenter_shots_all.py --spec tools/datasets/presenter_v2.toml [--workers 3] [--threads 6]
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SHOTS_PY = Path.home() / "robotics/envs/presenter-shots/bin/python"


def expand(p: str) -> Path:
    q = Path(os.path.expanduser(p))
    return q if q.is_absolute() else REPO / q


def lecture_id(file: str) -> str:  # same rule as presenter_batch.lecture_id
    return f"L{int(re.findall(r'(\d+)', Path(file).stem)[-1]):02d}"


def run_one(job: dict, args) -> str:
    raw, out = job["raw"], job["out"]
    waited = 0
    while not raw.exists() or raw.with_suffix(".part").exists():
        if waited > args.max_wait_h * 3600:
            return f"GAVE UP waiting for {raw.name}"
        time.sleep(60)
        waited += 60
    out.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ | {"OMP_NUM_THREADS": str(args.threads), "MKL_NUM_THREADS": str(args.threads)}
    with out.with_suffix(".log").open("w") as log:
        r = subprocess.run(["nice", "-n", "10", str(SHOTS_PY), str(REPO / "tools/presenter_shots.py"), str(raw),
                            "--out", str(out), "--sheet", str(out.with_suffix(".jpg"))],
                           stdout=log, stderr=subprocess.STDOUT, env=env)
    last = out.with_suffix(".log").read_text().strip().splitlines()[-1:] or [""]
    return f"{'ok  ' if r.returncode == 0 else 'FAIL'} {job['speaker']} {raw.name}: {last[0][:160]}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=3, help="lectures at once")
    ap.add_argument("--threads", type=int, default=6, help="torch / OpenMP threads per lecture")
    ap.add_argument("--max-wait-h", type=float, default=12.0, help="give up on a lecture not downloaded by then")
    args = ap.parse_args()
    spec = tomllib.loads(args.spec.read_text())
    data_dir = expand(spec["data_dir"])
    jobs = []
    for sp in spec["speaker"]:
        for lec in sp["lectures"]:
            out = data_dir / "shots" / sp["course"] / f"{lecture_id(lec)}.json"
            if not out.exists():
                jobs.append(dict(speaker=sp["id"], raw=data_dir / "raw" / sp["course"] / lec, out=out))
    print(f"[shots] {len(jobs)} lecture(s) to filter, {args.workers} at a time", flush=True)
    with ThreadPoolExecutor(args.workers) as ex:
        for msg in ex.map(lambda j: run_one(j, args), jobs):
            print(msg, flush=True)
    print("[shots] all done", flush=True)


if __name__ == "__main__":
    main()
