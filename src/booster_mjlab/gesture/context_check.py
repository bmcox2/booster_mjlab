"""``uv run gesture context-check --run logs/gesture/live/<time>``: did the context tags land?
(notes/plans/context_gesture_plan.md checks C2.3, C3.4, M1.2)

Measured on the reference that was actually sent (``timeline.npz``: joint angles + trunk orientation),
by forward kinematics of the K1: hands in the trunk frame, as in the library.

- **Every tag:** kept or dropped, and why (``tags.jsonl``, written by ``gesture live``).
- **Named gestures:** where the planned stroke sits relative to its word (target: on the word or up to
  ~0.25 s before it), and where the motion's own peak of that gesture's measure (``named._measure``)
  really is relative to the planned stroke (crossfades can move it).
- **Emphasis:** distance from the tagged accent to the nearest stroke end of the reply's motion, and
  peak hand speed within +-0.3 s of it vs the reply's median speed while speaking.
- **Mood:** per reply, mean hand speed, hand height and head pitch, by mood.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FPS = 50.0


@dataclass
class ContextCheckCfg:
    run: Path
    """A ``gesture live`` output folder (has tags.jsonl, timeline.npz, pieces.jsonl)."""


def hands_from_timeline(jp: np.ndarray, aq: np.ndarray) -> np.ndarray:
    """(T, 9) ``motion.MOTION_FEATURES`` of a reference (joint angles in K1 order, trunk quaternion
    w x y z), by forward kinematics with the trunk at the origin."""
    import mujoco

    from booster_mjlab.gesture import motion as M
    from booster_mjlab.gesture.library import K1_XML

    m = mujoco.MjModel.from_xml_path(str(K1_XML))
    d = mujoco.MjData(m)
    names = [m.body(b).name for b in range(1, m.nbody)]
    T = len(jp)
    bp, bq = np.zeros((T, len(names), 3)), np.zeros((T, len(names), 4))
    for t in range(T):
        d.qpos[:3] = 0
        d.qpos[3:7] = aq[t]
        d.qpos[7:7 + jp.shape[1]] = jp[t]
        mujoco.mj_kinematics(m, d)
        bp[t], bq[t] = d.xpos[1:], d.xquat[1:]
    return M.hand_features(bp, bq, names, FPS)


def _runs(kind: np.ndarray) -> list[tuple[int, int]]:
    """Frame ranges where the robot is speaking (or pre-starting): one per reply."""
    on = np.concatenate([[0], (kind > 0).astype(int), [0]])
    d = np.diff(on)
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def context_check(cfg: ContextCheckCfg) -> dict:
    from booster_mjlab.gesture.named import _measure

    tags = [json.loads(x) for x in (cfg.run / "tags.jsonl").read_text().splitlines()] if (cfg.run / "tags.jsonl").exists() else []
    pieces = [json.loads(x) for x in (cfg.run / "pieces.jsonl").read_text().splitlines()] if (cfg.run / "pieces.jsonl").exists() else []
    tl = np.load(cfg.run / "timeline.npz")
    jp, aq, kind = tl["joint_pos"], tl["anchor_quat"], tl["kind"]
    t0 = float(tl["t0_monotonic"])
    feats = hands_from_timeline(jp, aq)
    speed, hands = feats[:, 2], feats[:, 3:9]
    runs = _runs(kind)

    def run_of(f: int):
        return next(((a, b) for a, b in runs if a <= f < b), None)

    out: dict = {"tags": dict(Counter(t["tag"] for t in tags)),
                 "kept": dict(Counter(t["tag"] for t in tags if t.get("kept"))),
                 "dropped": dict(Counter(f"{t['tag']}:{t['dropped']}" for t in tags if "dropped" in t))}
    print(f"[context-check] {cfg.run}: {len(tags)} tags, kept {out['kept']}, dropped {out['dropped']}")
    named, emph = [], []
    for t in tags:
        if not t.get("kept") or "target_frame" not in t:
            continue
        f = int(t["target_frame"])
        if f >= len(jp):
            continue
        if t["tag"] in ("point:me", "point:you", "big", "arms_up"):
            lo, hi = max(0, f - 20), min(len(jp), f + 21)
            peak = lo + int(np.argmax(_measure(t["tag"], hands[lo:hi])))
            row = {"tag": t["tag"], "text": t.get("text"), "peak_vs_planned_s": (peak - f) / FPS}
            if "word_frame" in t:
                row["stroke_vs_word_s"] = (f - int(t["word_frame"])) / FPS
            named.append(row)
        elif t["tag"] in ("wave", "wave:long"):
            named.append({"tag": t["tag"], "text": t.get("text"),
                          "stroke_vs_word_s": (f - int(t["word_frame"])) / FPS if "word_frame" in t else None})
        elif t["tag"] == "emph":
            r = run_of(f)
            if r is None:
                continue
            a, b = r
            med = np.median(speed[a:b]) + 1e-9
            before = speed[max(a, f - 20):f + 5]  # the stroke: fast movement ending on the accent
            after = speed[f + 5:min(b, f + 25)]  # then a hold
            ps = t.get("planned_stroke_frame")
            emph.append({"text": t.get("text"), "planned_stroke_s": None if ps is None else (ps - f) / FPS,
                         "peak_speed_ratio": float(before.max() / med) if len(before) else None,
                         "hold_ratio": float(after.mean() / before.max()) if len(after) and len(before) else None})
    for r in named:
        sw = r.get("stroke_vs_word_s")
        print(f"  {r['tag']:9s} '{r.get('text')}': " + ("started at /begin" if sw is None else f"stroke {sw:+.2f} s vs word start")
              + (f", motion peak {r['peak_vs_planned_s']:+.2f} s vs planned" if "peak_vs_planned_s" in r else ""))
    for r in emph:
        ps = r["planned_stroke_s"]
        print(f"  emph      '{r.get('text')}': planned stroke end {'n/a' if ps is None else f'{ps:+.2f} s'} vs accent, "
              f"peak speed before it {r['peak_speed_ratio']:.2f}x reply median, after it {r['hold_ratio']:.2f}x the peak")
    if named:
        timed = [r for r in named if r.get("stroke_vs_word_s") is not None]  # pre-start ones have no word time yet
        ok = [r for r in timed if -0.3 <= r["stroke_vs_word_s"] <= 0.05]
        out["named_on_word"] = f"{len(ok)}/{len(timed)}"
        print(f"  named: stroke on its word (-0.30..+0.05 s) {out['named_on_word']}"
              + (f" (+{len(named) - len(timed)} started at /begin, before word times exist)" if len(named) > len(timed) else ""))
    if emph:
        hit = [r for r in emph if r["planned_stroke_s"] is not None and abs(r["planned_stroke_s"]) <= 0.15]
        big = [r for r in emph if (r["peak_speed_ratio"] or 0) >= 1.3]
        out["emph_stroke_within_0.15s"] = f"{len(hit)}/{len(emph)}"
        out["emph_peak_ge_1.3x"] = f"{len(big)}/{len(emph)}"
        print(f"  emphasis: stroke end within 0.15 s {out['emph_stroke_within_0.15s']}, peak >= 1.3x median {out['emph_peak_ge_1.3x']}")
    # Mood: per reply (first piece's play time decides which run is which turn)
    turn_mood, turn_frame = {}, {}
    for p in pieces:
        if p.get("index") == 0 and "play" in p:
            turn_mood[p["turn"]] = p.get("mood", "neutral")
            turn_frame[p["turn"]] = int(round((p["play"] - t0) * FPS))
    by = defaultdict(list)
    for turn, f in turn_frame.items():
        r = run_of(f) or run_of(f - 25)
        if r is None:
            continue
        a, b = r
        by[turn_mood[turn]].append((speed[a:b].mean(), hands[a:b][:, [2, 5]].mean(), jp[a:b, 1].mean()))
    if by:
        out["mood"] = {}
        print("  mood       replies  hand speed (m/s)  hand height (m)  head pitch (rad, + down)")
        for mood, rows in sorted(by.items()):
            x = np.array(rows)
            out["mood"][mood] = {"replies": len(rows), "speed": float(x[:, 0].mean()), "hand_z": float(x[:, 1].mean()),
                                 "head_pitch": float(x[:, 2].mean())}
            print(f"  {mood:9s} {len(rows):8d}  {x[:, 0].mean():16.3f}  {x[:, 1].mean():15.3f}  {x[:, 2].mean():+.3f}")
    out["named"], out["emph"] = named, emph
    (cfg.run / "context_check.json").write_text(json.dumps(out, indent=1, default=float))
    return out
