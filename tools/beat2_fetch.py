"""Download BEAT2 audio (``wave16k/``) and word timings (``textgrid/``) for the takes the gesture work needs.

Motion-vocabulary plan, step V1 (notes/plans/motion_tokens_plan.md). Same Hugging Face repo as ``sem/`` and the motion
(``H-Liu1997/BEAT2``), into the same local folder (``~/robotics/data/BEAT2``).

Which takes (from the full-BEAT2 build's ``segments.json``, so the lists match the tracker's datasets):
- ``train-a``: training speakers' train / additional takes with at least one Tier A clip (the vocabulary);
- ``val``: training speakers' val takes (model validation);
- ``heldout``: the 6 held-out speakers' takes in heldout-val / heldout-test / heldout-conv (evaluation only).

Resumable: a file already present with the right size is skipped (``--verify`` also re-hashes it). Every download is
checked against the repo's checksum (sha256 for the LFS wavs, the git blob id for TextGrids); a mismatch is deleted
and reported. Run it again to retry failures.

    uv run python tools/beat2_fetch.py                       # all three sets, both kinds
    uv run python tools/beat2_fetch.py --check               # only report what is missing
    uv run python tools/beat2_fetch.py --sets heldout --kinds textgrid --verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = "H-Liu1997/BEAT2"
ROOT = Path.home() / "robotics/data/BEAT2"
SUB = "beat_english_v2.0.0"
SEGMENTS = Path.home() / "robotics/data/beat2_full_torso/segments.json"
EXT = {"wave16k": ".wav", "textgrid": ".TextGrid"}
SETS = ("train-a", "val", "heldout")


def takes_by_set(segments: Path) -> dict[str, list[str]]:
    out: dict[str, set[str]] = {s: set() for s in SETS}
    for t in json.loads(segments.read_text())["takes"]:
        if t["group"] == "train" and t["type"] in ("train", "additional") and any(c["tier"] == "A" for c in t["clips"]):
            out["train-a"].add(t["take"])
        elif t["group"] == "train" and t["type"] == "val":
            out["val"].add(t["take"])
        elif t["group"] == "heldout":
            out["heldout"].add(t["take"])
    return {k: sorted(v) for k, v in out.items()}


def listing(kind: str) -> dict[str, dict]:
    """Repo files of one folder: name -> {size, sha256 (wavs) or blob_id (TextGrids)}."""
    from huggingface_hub import HfApi

    files = HfApi().list_repo_tree(REPO, repo_type="dataset", path_in_repo=f"{SUB}/{kind}", expand=True)
    out = {}
    for f in files:
        if not hasattr(f, "size"):
            continue
        out[Path(f.path).name] = {"size": f.size, "sha256": f.lfs.sha256 if f.lfs else None, "blob_id": f.blob_id}
    return out


def matches(path: Path, meta: dict, hash_it: bool) -> bool:
    if not path.exists() or path.stat().st_size != meta["size"]:
        return False
    if not hash_it:
        return True
    data = path.read_bytes()
    if meta["sha256"]:
        return hashlib.sha256(data).hexdigest() == meta["sha256"]
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == meta["blob_id"]


def fetch_one(kind: str, name: str, meta: dict) -> tuple[str, str]:
    """Download one file and check it; returns (name, '' or an error)."""
    from huggingface_hub import hf_hub_download

    path = ROOT / SUB / kind / name
    for attempt in range(3):
        try:
            hf_hub_download(REPO, f"{SUB}/{kind}/{name}", repo_type="dataset", local_dir=ROOT, force_download=attempt > 0)
        except Exception as e:  # network errors: retry, then report
            err = f"{type(e).__name__}: {e}"
            time.sleep(2 * (attempt + 1))
            continue
        if matches(path, meta, hash_it=True):
            return name, ""
        path.unlink(missing_ok=True)
        err = "checksum mismatch (deleted)"
    return name, err


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sets", nargs="+", default=list(SETS), choices=SETS)
    ap.add_argument("--kinds", nargs="+", default=list(EXT), choices=list(EXT))
    ap.add_argument("--segments", type=Path, default=SEGMENTS)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--check", action="store_true", help="report what is missing, download nothing")
    ap.add_argument("--verify", action="store_true", help="re-hash files already present (slow for wavs)")
    args = ap.parse_args()

    sets = takes_by_set(args.segments)
    takes = sorted({t for s in args.sets for t in sets[s]})
    print(f"[fetch] takes: " + ", ".join(f"{s} {len(sets[s])}" for s in args.sets) + f" ({len(takes)} distinct)")
    failed: dict[str, str] = {}
    for kind in args.kinds:
        repo = listing(kind)
        names = [t + EXT[kind] for t in takes]
        absent = [n for n in names if n not in repo]
        todo = [n for n in names if n in repo and not matches(ROOT / SUB / kind / n, repo[n], args.verify)]
        gb = sum(repo[n]["size"] for n in todo) / 1e9
        print(f"[fetch] {kind}: {len(names) - len(todo) - len(absent)} present, {len(todo)} to download ({gb:.2f} GB), "
              f"{len(absent)} not in the repo{' e.g. ' + ', '.join(absent[:3]) if absent else ''}")
        if args.check or not todo:
            continue
        t0, done, nbytes = time.time(), 0, 0
        with ThreadPoolExecutor(args.workers) as pool:
            jobs = [pool.submit(fetch_one, kind, n, repo[n]) for n in todo]
            for job in as_completed(jobs):
                name, err = job.result()
                done += 1
                if err:
                    failed[f"{kind}/{name}"] = err
                else:
                    nbytes += repo[name]["size"]
                if done % 50 == 0 or done == len(todo):
                    dt = time.time() - t0
                    print(f"[fetch] {kind}: {done}/{len(todo)}, {nbytes / 1e9:.2f} GB in {dt:.0f} s "
                          f"({nbytes / 1e6 / max(dt, 1e-9):.1f} MB/s), {len(failed)} failed", flush=True)

    # Coverage per set after this run (what the plan's check asks for: >= 98% of train-a takes).
    for s in args.sets:
        have = {k: sum((ROOT / SUB / k / (t + EXT[k])).exists() for t in sets[s]) for k in args.kinds}
        print(f"[fetch] {s}: " + ", ".join(f"{k} {have[k]}/{len(sets[s])} ({100 * have[k] / len(sets[s]):.1f}%)"
                                            for k in args.kinds))
    if failed:
        print(f"[fetch] {len(failed)} failed: {dict(Counter(failed.values()))}; e.g. {list(failed)[:5]}. Run again to retry.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
