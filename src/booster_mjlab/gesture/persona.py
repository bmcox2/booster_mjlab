"""Persona lists: which library speakers stand and move like an anchor speaker (motion-vocabulary plan, V8 item 1).

``uv run vocab persona [--anchor 9_miranda]`` prints, per speaker of the library (units the quality gate keeps):

- ``hours``; ``rest``: share of frames with the hands held (below ``descriptors.HELD_SPEED``);
- ``down``: both hands low (within 10 cm of the library's lowest hand height); ``front_still``: hands held but not
  low. E2 round 1: "fits the speech" fell with ``front_still`` (r -0.51) and people liked hands at the sides, then a
  gesture;
- ``p90``: 90th percentile of hand speed (m/s): how big the big moments are (r +0.56 with fit in round 1);
- ``side_sd`` (cm) / ``twist_sd`` (deg): how much the trunk wanders sideways over the feet / turns against them.
  Units from a speaker who wanders are joined at different trunk positions, and a locked stance turns that into the
  torso moving at joins.

The pick is a rule, not a distance (no speaker is close to Miranda on everything): a stance as steady as the
anchor's (``side_sd`` and ``twist_sd`` within ``stance_factor`` x the anchor's) and hands not parked in front
(``front_still`` below ``max_front_still``). The result goes into ``rating.PERSONA`` by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.descriptors import HELD_SPEED

GESTURE_DATA = Path.home() / "robotics/data/gesture"
DOWN_M = 0.10
COLS = ("hours", "rest", "down", "front_still", "p90", "side_sd", "twist_sd")


@dataclass
class PersonaCfg:
    library: Path = GESTURE_DATA / "library_v1.npz"
    anchor: str = "9_miranda"
    stance_factor: float = 1.6
    max_front_still: float = 0.45
    min_hours: float = 0.0


def speaker_stats(library: Path) -> dict[str, dict[str, float]]:
    from booster_mjlab.gesture.quality import quality_path

    L = np.load(library)
    uc, ua, ub = L["unit_clip"], L["unit_start"], L["unit_end"]
    qp = quality_path(library)
    keep = np.load(qp)["keep"] if qp.exists() else np.ones(len(uc), bool)
    mot, tof, tw, off = L["motion"], L["trunk_over_feet"], L["twist"], L["clip_offset"]
    fps = float(L["fps"])
    used = np.zeros(len(mot), bool)
    for c, a, b, k in zip(uc, ua, ub, keep):
        if k:
            used[off[c] + a:off[c] + b] = True
    frame_speaker = np.repeat(L["clip_speaker"], L["clip_length"])
    floor = np.percentile(np.minimum(mot[used, 5], mot[used, 8]), 5)
    out = {}
    for s in sorted(set(L["clip_speaker"]), key=lambda x: int(x.split("_")[0])):
        m = used & (frame_speaker == s)
        speed = mot[m, 2]
        held = speed < HELD_SPEED
        low = (mot[m, 5] < floor + DOWN_M) & (mot[m, 8] < floor + DOWN_M)
        out[str(s)] = {"hours": m.sum() / fps / 3600, "rest": float(held.mean()), "down": float(low.mean()),
                       "front_still": float((held & ~low).mean()), "p90": float(np.percentile(speed, 90)),
                       "side_sd": float(tof[m, 1].std() * 100), "twist_sd": float(np.degrees(tw[m].std()))}
    return out


def persona(cfg: PersonaCfg) -> list[str]:
    stats = speaker_stats(cfg.library)
    a = stats[cfg.anchor]
    pick = [s for s, r in stats.items()
            if r["side_sd"] <= cfg.stance_factor * a["side_sd"] and r["twist_sd"] <= cfg.stance_factor * a["twist_sd"]
            and r["front_still"] <= cfg.max_front_still and r["hours"] >= cfg.min_hours]
    print(f"{'speaker':12}" + "".join(f"{c:>12}" for c in COLS) + "  persona")
    for s, r in stats.items():
        print(f"{s:12}" + "".join(f"{r[c]:12.2f}" for c in COLS) + ("  yes" if s in pick else ""))
    print(f"[persona] like {cfg.anchor}: {','.join(pick)} ({sum(stats[s]['hours'] for s in pick):.2f} h of "
          f"{sum(r['hours'] for r in stats.values()):.2f})")
    return pick
