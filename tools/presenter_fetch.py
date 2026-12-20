"""Download the lectures a presenter spec lists (track G, G1/G2 "fetch"; notes/plans/presentation_plan.md).

Each [[speaker]] in the spec that has a `source_url` pattern or a `sources` list gets its `lectures` downloaded
(archive.org / Stanford SEE) into <data_dir>/raw/<course>/, renamed to the pilot's convention
`<course>-lectureNN.mp4` (presenter_batch.lecture_id reads the lecture number from the last number in the name, so the
archive's own names such as `MIT15_S12F18_lec07_300k.mp4` would read as lecture 300). Already-downloaded files are
skipped; each folder gets SHA256SUMS and SOURCES.tsv (local name, archive file, URL, license) for the credits.

  uv run python tools/presenter_fetch.py --spec tools/datasets/presenter_v2.toml [--dry-run] [--workers 2]

Spec example:
  [[speaker]]
  id = "102_gensler"
  course = "MIT15.S12F18"
  source_url = "https://archive.org/download/MIT15.S12F18/MIT15_S12F18_lec{n:02d}_300k.mp4"  # {n} = lecture no.
  lectures = ["MIT15.S12F18-lecture03.mp4", ...]
  # or: sources = ["https://.../plsc114_02_091306.mp4", ...]   (one URL per lecture, same order)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def expand(p: str) -> Path:
    q = Path(os.path.expanduser(p))
    return q if q.is_absolute() else REPO / q


def lecture_number(local_name: str) -> int:
    return int(re.findall(r"(\d+)", Path(local_name).stem)[-1])


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def jobs_from_spec(spec: dict) -> list[dict]:
    """One job per lecture. A speaker gives its download URLs as `source_url` (a pattern with {n}, the lecture
    number) or `sources` (one URL per entry of `lectures`); speakers with neither were fetched by hand."""
    data_dir = expand(spec["data_dir"])
    jobs = []
    for sp in spec["speaker"]:
        if "sources" in sp:
            if len(sp["sources"]) != len(sp["lectures"]):
                raise SystemExit(f"{sp['id']}: `sources` and `lectures` differ in length")
            urls = list(sp["sources"])
        elif "source_url" in sp:
            urls = [sp["source_url"].format(n=lecture_number(lec)) for lec in sp["lectures"]]
        else:
            continue
        for lec, url in zip(sp["lectures"], urls):
            jobs.append(dict(speaker=sp["id"], course=sp["course"], local=lec, src=url.rsplit("/", 1)[-1],
                             url=url, license=sp.get("license", ""), dest=data_dir / "raw" / sp["course"] / lec))
    return jobs


def fetch(job: dict) -> str:
    dest: Path = job["dest"]
    if dest.exists() and dest.stat().st_size > 0:
        return f"have {dest.name}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    r = subprocess.run(["curl", "-sS", "-L", "--fail", "--retry", "5", "--retry-delay", "20", "-C", "-",
                        "-o", str(part), job["url"]], capture_output=True, text=True)
    if r.returncode != 0:
        return f"FAIL {dest.name}: {r.stderr.strip()[-300:]}"
    part.rename(dest)
    return f"got  {dest.name} ({dest.stat().st_size / 1e6:.0f} MB)"


def write_index(jobs: list[dict]) -> None:
    for folder in sorted({j["dest"].parent for j in jobs}):
        have = [j for j in jobs if j["dest"].parent == folder and j["dest"].exists()]
        old_sums = {}
        sums_file = folder / "SHA256SUMS"
        if sums_file.exists():
            for line in sums_file.read_text().splitlines():
                digest, name = line.split(maxsplit=1)
                old_sums[name.strip()] = digest
        for j in have:
            if j["local"] not in old_sums:
                old_sums[j["local"]] = sha256(j["dest"])
        sums_file.write_text("".join(f"{d}  {n}\n" for n, d in sorted(old_sums.items())))
        rows = {}
        src_file = folder / "SOURCES.tsv"
        if src_file.exists():
            for line in src_file.read_text().splitlines()[1:]:
                rows[line.split("\t")[0]] = line
        for j in have:
            rows[j["local"]] = "\t".join([j["local"], j["speaker"], j["src"], j["url"], j["license"]])
        src_file.write_text("local\tspeaker\tarchive_file\turl\tlicense\n" + "".join(rows[k] + "\n" for k in sorted(rows)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spec", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true", help="list what would be downloaded")
    ap.add_argument("--workers", type=int, default=2, help="parallel downloads (be kind to archive.org)")
    args = ap.parse_args()
    spec = tomllib.loads(args.spec.read_text())
    jobs = jobs_from_spec(spec)
    if args.dry_run:
        for j in jobs:
            print(f"{'have' if j['dest'].exists() else 'get '} {j['speaker']:16s} {j['dest'].name:34s} <- {j['url']}")
        return
    with ThreadPoolExecutor(args.workers) as ex:
        for msg in ex.map(fetch, jobs):
            print(msg, flush=True)
    write_index(jobs)
    missing = [j["local"] for j in jobs if not j["dest"].exists()]
    print(f"[fetch] {len(jobs) - len(missing)}/{len(jobs)} lectures present" + (f"; missing {missing}" if missing else ""))


if __name__ == "__main__":
    main()
