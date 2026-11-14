"""Word timings from BEAT2's Praat TextGrids (``textgrid/<take>.TextGrid``, tiers ``words`` and ``phones``)."""

from __future__ import annotations

import re
from pathlib import Path

_INTERVAL = re.compile(r'xmin = ([\d.]+)\s*xmax = ([\d.]+)\s*text = "(.*?)"', re.S)


def read_words(path: Path, tier: str = "words") -> list[tuple[str, float, float]]:
    """(word, start s, end s) for every non-empty interval of ``tier``, in time order."""
    text = Path(path).read_text(errors="replace")
    m = re.search(rf'name = "{tier}"(.*?)(?=\n\s*item \[\d+\]:|\Z)', text, re.S)
    if not m:
        raise ValueError(f"{path}: no tier {tier!r}")
    return [(w.strip(), float(a), float(b)) for a, b, w in _INTERVAL.findall(m.group(1)) if w.strip()]


def words_between(words: list[tuple[str, float, float]], t0: float, t1: float,
                  shift: float = 0.0) -> list[tuple[str, float, float]]:
    """Words starting in [t0, t1), times relative to t0 (+ ``shift``)."""
    return [(w, a - t0 + shift, b - t0 + shift) for w, a, b in words if t0 <= a < t1]
