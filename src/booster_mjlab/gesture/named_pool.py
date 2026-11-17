"""V9: named-gesture candidates from the whole vocabulary (library v1, 19 speakers) instead of v0's three.

``uv run vocab named-mine`` runs ``gesture mine``'s search (``named.mine_library`` / ``mine_motion``: BEAT2's
semantic labels on trigger words, ranked by a motion check) over library v1, drops candidates with a trunk jump
(the quality gate's rule, ``quality.QualityCfg.max_trunk_accel``), and writes numbered review grids and
``candidates.json`` to ``logs/gesture/named/v1/``. It never writes ``named_gestures.json`` (what the robot loads):
the veto pass on the grids comes first (plan V9 step 3), and clips of speakers outside library v0 need their source
clips in the robot's clip pack before v0 can play them.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.context import DATA


@dataclass
class NamedMineCfg:
    library: Path = DATA / "gesture/library_v1.npz"
    tags: tuple[str, ...] = ("point:me", "point:you", "big", "arms_up")
    top: int = 40
    """Candidates per tag in the review grid (at most ``per_speaker`` from one speaker, so the grid shows styles)."""
    per_speaker: int = 6
    max_trunk_accel: float = 4.0
    out_dir: Path = Path("logs/gesture/named/v1")
    render: bool = True


def named_mine(cfg: NamedMineCfg) -> Path:
    from booster_mjlab.gesture import named as N

    mc = N.MineCfg(library=cfg.library, tags=cfg.tags, write=False, render=False)
    found = N.mine_library(mc)
    if "arms_up" in cfg.tags:
        found["arms_up"] = N.mine_motion(mc, "arms_up")
    L = np.load(cfg.library)
    fps = float(L["fps"])
    tof = L["trunk_over_feet"].astype(np.float64)
    off = dict(zip((str(n) for n in L["clip_name"]), L["clip_offset"].astype(int)))
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    top = {}
    for tag, cands in found.items():
        kept, jumps, per = [], 0, {}
        for c in cands:
            x = tof[off[c["clip"]] + c["a"]:off[c["clip"]] + c["b"]]
            acc = float((np.linalg.norm(x[2:] - 2 * x[1:-1] + x[:-2], axis=1) * fps * fps).max()) if len(x) > 2 else 0.0
            if acc > cfg.max_trunk_accel:
                jumps += 1
                continue
            kept.append(c | {"trunk_accel": round(acc, 2)})
        speakers = sorted({c["speaker"] for c in kept})
        for c in kept:  # best first; cap per speaker so one person doesn't fill the grid
            if per.get(c["speaker"], 0) < cfg.per_speaker and len(top.setdefault(tag, [])) < cfg.top:
                top[tag].append(c)
                per[c["speaker"]] = per.get(c["speaker"], 0) + 1
        print(f"[named-mine] {tag}: {len(kept)} candidates from {len(speakers)} speakers ({jumps} dropped for trunk "
              f"jumps); grid: {len(top.get(tag, []))} from {len(per)} speakers")
    (cfg.out_dir / "candidates.json").write_text(json.dumps(top, indent=1))
    if cfg.render:
        for tag, c in top.items():
            if c:
                print(f"[named-mine] {tag}: review grid {N._render(tag, c, cfg.out_dir, cols=8, tile=200)}")
    return cfg.out_dir
