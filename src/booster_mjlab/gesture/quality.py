"""Quality gate per unit (motion-vocabulary plan, V4): which units may enter the vocabulary.

``uv run vocab quality [--library ...]`` -> ``<library>_quality.npz`` (``keep`` + one column per reason) and a table
per speaker. A unit is dropped when:

- ``joint_speed``: a head or arm joint moves faster than 7 rad/s somewhere in it (as ``gesture mine``; the library has
  a few retargeting spikes above 10 rad/s, e.g. upper-arm twist flips);
- ``side_shift``: the trunk goes more than 12 cm sideways from between the feet (over one leg); foot lock's reach,
  measured by ``vocab foot-lock-sweep`` (retrieval in v0 still skips > 8 cm, ``GenCfg.max_side_shift``);
- ``trunk_jump``: the trunk jumps over the feet from one frame to the next (horizontal acceleration above 4 m/s²,
  i.e. a 1.6 mm kink in one frame; a real weight shift stays near 1 m/s²). Recording noise in the source clip that
  viewers see as the whole body glitching sideways (E2 round 1: every "side-to-side glitch" note was a unit from
  Sophie's ``_1_`` takes, where 62% of units have it; under 1% in her ``_0_`` takes; added 2026-11-17);
- ``foot_lock`` (second pass, not yet): leg IK onto the standard stance fails or needs leg joint speeds > ~3 rad/s.

Information only (not dropped): ``twist``: trunk turned > 0.35 rad (20 deg) from the feet at the unit's start or end
(a locked stance turns the trunk at the seam); ``clip_flags``: the clip had Gate 1 QC flags (``beat2_full_torso/
qc.json``). A speaker losing most units points at retargeting, to note, not to fix here.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DATA = Path.home() / "robotics/data"
HEAD_ARMS = slice(0, 10)  # K1 order: head 2, left arm 4, right arm 4
DROP = ("joint_speed", "side_shift", "trunk_jump")
INFO = ("twist", "clip_flags")


@dataclass
class QualityCfg:
    library: Path = DATA / "gesture/library_v1.npz"
    max_joint_speed: float = 7.0
    max_side_shift: float = 0.12
    """m. Was 0.08 (retrieval's ``GenCfg.max_side_shift``, from one Miranda clip held at 12 cm). ``vocab foot-lock-sweep``
    2026-11-14: between calm Miranda units, foot lock reached 199/200 units of 0-14 cm (leg joints > 3 rad/s in 3);
    above 14 cm 1/40 unreachable and 5/40 fast legs."""
    max_trunk_accel: float = 4.0
    """m/s²: largest frame-to-frame horizontal acceleration of the trunk over the feet. Round 1's visible glitches
    were 5-17 m/s²; the median unit has 1.1."""
    max_twist: float = 0.35
    qc_file: Path = DATA / "beat2_full_torso/qc.json"


def quality_path(library: Path) -> Path:
    return library.with_name(library.stem + "_quality.npz")


def quality(cfg: QualityCfg) -> Path:
    t0 = time.time()
    L = np.load(cfg.library)
    fps = float(L["fps"])
    jp, tw = L["joint_pos"][:, HEAD_ARMS].astype(np.float64), L["twist"].astype(np.float64)
    tof = L["trunk_over_feet"].astype(np.float64)
    side = np.abs(tof[:, 1])
    off = L["clip_offset"].astype(int)
    acc = np.zeros(len(tof))  # m/s², 0 at each clip's first and last frame
    for o, m in zip(off, L["clip_length"].astype(int)):
        x = tof[o:o + m]
        acc[o + 1:o + m - 1] = np.linalg.norm(x[2:] - 2 * x[1:-1] + x[:-2], axis=1) * fps * fps
    uc, ua, ub = (L[k].astype(int) for k in ("unit_clip", "unit_start", "unit_end"))
    n = len(uc)
    flags = {k: np.zeros(n, bool) for k in DROP + INFO}
    jspeed, sshift, tacc = np.zeros(n), np.zeros(n), np.zeros(n)
    qc = json.loads(cfg.qc_file.read_text()).get("clips", []) if cfg.qc_file.exists() else []
    flagged_clips = {r["name"] for r in qc if r.get("flags")}
    for u in range(n):
        o = off[uc[u]]
        sl = slice(o + ua[u], o + ub[u])
        jspeed[u] = (np.abs(np.diff(jp[sl], axis=0)) * fps).max() if ub[u] - ua[u] > 1 else 0.0
        sshift[u] = side[sl].max()
        tacc[u] = acc[sl].max()
        flags["twist"][u] = max(abs(tw[o + ua[u]]), abs(tw[o + ub[u] - 1])) > cfg.max_twist
    flags["joint_speed"] = jspeed > cfg.max_joint_speed
    flags["side_shift"] = sshift > cfg.max_side_shift
    flags["trunk_jump"] = tacc > cfg.max_trunk_accel
    names = L["clip_name"]
    flags["clip_flags"] = np.array([str(names[c]) in flagged_clips for c in uc])
    keep = ~np.any([flags[k] for k in DROP], axis=0)
    path = quality_path(cfg.library)
    np.savez(path, keep=keep, joint_speed=jspeed, side_shift=sshift, trunk_accel=tacc, **{f"flag_{k}": v for k, v in flags.items()},
             cfg=json.dumps({k: str(v) for k, v in vars(cfg).items()}))
    spk = L["clip_speaker"][uc]
    print(f"[quality] {n} units: keep {keep.sum()} ({100 * keep.mean():.1f}%); dropped for "
          + ", ".join(f"{k} {flags[k].sum()}" for k in DROP) + "; info: "
          + ", ".join(f"{k} {flags[k].sum()}" for k in INFO) + f" ({time.time() - t0:.0f} s) -> {path}")
    print(f"{'speaker':12} {'units':>6} {'kept':>6} {'joint speed':>11} {'side shift':>10} {'trunk jump':>10} {'twist (info)':>12}")
    for s in sorted(set(spk), key=lambda x: int(x.split("_")[0])):
        m = spk == s
        print(f"{s:12} {m.sum():6} {100 * keep[m].mean():5.1f}% {flags['joint_speed'][m].sum():11} "
              f"{flags['side_shift'][m].sum():10} {flags['trunk_jump'][m].sum():10} {flags['twist'][m].sum():12}")
    return path


@dataclass
class SweepCfg:
    library: Path = DATA / "gesture/library_v1.npz"
    per_bin: int = 40
    bins_cm: tuple[float, ...] = (0, 4, 8, 10, 12, 14, 30)
    anchor_speaker: str = "9_miranda"
    seed: int = 0
    out: Path = Path("logs/gesture/vocab/quality")


def foot_lock_sweep(cfg: SweepCfg) -> Path:
    """Can a locked stance reach units whose trunk goes over one leg? Per side-shift bin, ``per_bin`` random units, each
    stitched between two calm units of ``anchor_speaker`` (longer than it, so the median stance is the anchors', as in
    a session) and foot-locked (``generate.foot_lock``). Reports per bin: units with frames the legs couldn't reach,
    worst residual, fastest leg joint inside the unit. Sets the side-shift limit from data (it was 8 cm, from one
    Miranda clip that failed at 12 cm)."""
    from booster_mjlab.gesture.generate import FPS, PKL_FPS, GenCfg, Units, _tool, foot_lock, stitch

    t0 = time.time()
    q = np.load(quality_path(cfg.library))
    units = Units(cfg.library)
    gen = GenCfg(reply=Path("."), library=cfg.library, foot_lock=True)
    gc = _tool("ground_clip")
    g = gc.Grounder(gc.DEFAULT_GMR_XML, gc.DEFAULT_ROBOT_XML)
    rng = np.random.default_rng(cfg.seed)
    calm = np.flatnonzero((units.speaker == cfg.anchor_speaker) & (q["side_shift"] < 0.02) & (units.speed_mean < 0.15)
                          & (units.length >= 2.0 * FPS) & ~q["flag_joint_speed"])
    legs = slice(10, 22)
    rows = []
    for lo, hi in zip(cfg.bins_cm[:-1], cfg.bins_cm[1:]):
        pool = np.flatnonzero((q["side_shift"] * 100 >= lo) & (q["side_shift"] * 100 < hi) & ~q["flag_joint_speed"])
        for u in rng.choice(pool, min(cfg.per_bin, len(pool)), replace=False):
            a1, a2 = (int(x) for x in rng.choice(calm, 2, replace=False))
            lens = [int(units.length[a1]), int(units.length[u]), int(units.length[a2])]
            edges = np.concatenate([[0], np.cumsum(lens)])
            segs = list(zip(edges[:-1].tolist(), edges[1:].tolist()))
            motion = stitch(units, segs, [a1, int(u), a2], gen)
            motion.pop("_crossfade_s", None)
            locked = foot_lock(motion, g)
            info = locked["_foot_lock"]
            f0, f1 = round(edges[1] / FPS * PKL_FPS), round(edges[2] / FPS * PKL_FPS)
            held = [s for s in info["held_s"] if f0 / PKL_FPS <= s < f1 / PKL_FPS]
            leg_speed = float((np.abs(np.diff(locked["dof_pos"][f0:f1, legs], axis=0)) * PKL_FPS).max())
            rows.append({"unit": int(u), "speaker": str(units.speaker[u]), "side_cm": float(q["side_shift"][u] * 100),
                         "bin": f"{lo:g}-{hi:g}", "held_frames": len(held), "worst_mm": info["worst_residual_m"] * 1000,
                         "leg_speed": leg_speed})
    cfg.out.mkdir(parents=True, exist_ok=True)
    path = cfg.out / f"foot_lock_sweep_{cfg.library.stem}.json"
    path.write_text(json.dumps(rows, indent=1))
    print(f"\nFoot lock vs side shift ({cfg.per_bin} units per bin between calm {cfg.anchor_speaker} units; "
          f"{time.time() - t0:.0f} s):")
    print(f"{'side shift cm':>13} {'units':>5} {'unreachable':>11} {'legs > 3 rad/s':>14} {'worst mm (median)':>17}")
    for b in dict.fromkeys(r["bin"] for r in rows):
        R = [r for r in rows if r["bin"] == b]
        print(f"{b:>13} {len(R):5} {sum(r['held_frames'] > 0 for r in R):11} {sum(r['leg_speed'] > 3 for r in R):14} "
              f"{np.median([r['worst_mm'] for r in R]):17.2f}")
    return path
