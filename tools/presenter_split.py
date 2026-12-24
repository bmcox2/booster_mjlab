"""Long lecture shots → pieces (track G). GVHMR holds a whole shot in RAM (~43 GB of raw frames for a 35 min one), so
shots longer than the spec's `max_shot_s` become several takes: s003 → s003p00, s003p01, ...
Plain Python: imported by presenter_batch.py (cut) and presenter_words.py (speech venv).
"""
from __future__ import annotations

import math


def split_shot(shot: dict, max_s: float | None) -> list[dict]:
    """The shot as equal back-to-back pieces of at most max_s seconds ([shot] itself if short enough or no limit)."""
    dur = shot["end"] - shot["start"]
    if not max_s or dur <= max_s:
        return [shot]
    n = math.ceil(dur / max_s)
    edges = [round(shot["start"] + dur * i / n, 3) for i in range(n)] + [shot["end"]]
    return [{**shot, "shot": f"{shot['shot']}p{i:02d}", "start": a, "end": b, "dur": round(b - a, 3)}
            for i, (a, b) in enumerate(zip(edges, edges[1:]))]
