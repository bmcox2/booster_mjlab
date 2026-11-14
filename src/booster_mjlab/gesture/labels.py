"""Per-unit labels from the take's annotations (motion-vocabulary plan, V2): a sidecar file next to the library.

``uv run vocab unit-labels [--library ...]`` -> ``<library>_labels.npz``, rows in the library's unit order:

- ``words``: the words spoken in the unit's **audio window** (its frames shifted 0.44 s later, ``LEAD_S``: hands lead
  the voice), from the take's TextGrid; a word counts if its middle falls in the window. Space-joined, lowercase.
- ``next_words``: the same for the following 1.3 s (what the speaker is about to say: gestures anticipate words).
- ``emotion``: the take's recorded emotion (``context.take_emotion``).
- ``sem_kind`` / ``sem_level`` / ``sem_word`` / ``sem_overlap``: the BEAT2 ``sem/`` gesture annotation overlapping the
  unit's **motion window** most (annotations mark gesture time spans): kind beat / deictic / iconic / metaphoric /
  other / none, level l / m / h, its trigger word, and the share of the unit it covers.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.context import load_sem, take_emotion
from booster_mjlab.gesture.textgrid import read_words

DATA = Path.home() / "robotics/data"
TEXTGRID = DATA / "BEAT2/beat_english_v2.0.0/textgrid"
LEAD_S = 0.44  # = generate.LEAD_S (not imported: keeps this module light)
NEXT_S = 1.3


def labels_path(library: Path) -> Path:
    return library.with_name(library.stem + "_labels.npz")


@dataclass
class LabelsCfg:
    library: Path = DATA / "gesture/library_v1.npz"


def _words_in(words, t0: float, t1: float) -> str:
    return " ".join(w.lower() for w, a, b in words if t0 <= (a + b) / 2 < t1)


def unit_labels(cfg: LabelsCfg) -> Path:
    t_start = time.time()
    L = np.load(cfg.library)
    fps = float(L["fps"])
    take, start = L["clip_take"], L["clip_start_s"].astype(float)
    uc, ua, ub = (L[k].astype(int) for k in ("unit_clip", "unit_start", "unit_end"))
    n = len(uc)
    out = {k: np.empty(n, dtype=object) for k in ("words", "next_words", "emotion", "sem_kind", "sem_level", "sem_word")}
    overlap = np.zeros(n)
    cache: dict[str, tuple] = {}
    missing = set()
    for u in range(n):
        t = str(take[uc[u]])
        if t not in cache:
            tg = TEXTGRID / f"{t}.TextGrid"
            if not tg.exists():
                missing.add(t)
            cache = {t: (read_words(tg) if tg.exists() else [], load_sem(t), take_emotion(t))}  # units grouped by take
        words, sem, emo = cache[t]
        m0, m1 = start[uc[u]] + ua[u] / fps, start[uc[u]] + ub[u] / fps
        out["words"][u] = _words_in(words, m0 + LEAD_S, m1 + LEAD_S)
        out["next_words"][u] = _words_in(words, m1 + LEAD_S, m1 + LEAD_S + NEXT_S)
        out["emotion"][u] = emo
        best, best_ov = None, 0.0
        for r in sem:
            ov = min(m1, r["end"]) - max(m0, r["start"])
            if ov > best_ov:
                best, best_ov = r, ov
        out["sem_kind"][u] = best["kind"] if best else "none"
        out["sem_level"][u] = best["level"] if best else ""
        out["sem_word"][u] = best["word"] if best else ""
        overlap[u] = best_ov / max(m1 - m0, 1e-9)
    path = labels_path(cfg.library)
    np.savez(path, **{k: v.astype(str) for k, v in out.items()}, sem_overlap=overlap, lead_s=LEAD_S, next_s=NEXT_S)
    has_words = np.mean([bool(w) for w in out["words"]])
    kinds, counts = np.unique(out["sem_kind"].astype(str), return_counts=True)
    emos, ecounts = np.unique(out["emotion"].astype(str), return_counts=True)
    print(f"[labels] {n} units ({time.time() - t_start:.0f} s) -> {path}")
    print(f"[labels] units with words: {100 * has_words:.0f}%; median words per unit "
          f"{np.median([len(w.split()) for w in out['words']]):.0f}; takes without a TextGrid: {len(missing)}")
    print("[labels] sem kind: " + ", ".join(f"{k} {c}" for k, c in zip(kinds, counts)))
    print("[labels] emotion: " + ", ".join(f"{k} {c}" for k, c in zip(emos, ecounts)))
    return path
