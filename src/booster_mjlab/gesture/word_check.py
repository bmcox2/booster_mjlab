"""Do particular words move the hands the way you'd expect? (motion-vocabulary plan, M2 follow-up, 2026-11-15)

The words probe asks a broad question (do the words predict which of 256 motion words comes next, over all units)
and found almost nothing. This asks a narrow one, with the expected direction written down before looking:

| words | expected | measured as |
|---|---|---|
| me, my, myself, mine | hands toward the body | ``reach_m`` lower |
| you, your, yours, yourself | hands out toward the listener | ``reach_m`` higher |
| big, huge, large, whole, everything, ... | a bigger gesture | ``size_m`` higher |
| small, little, tiny, bit | a smaller gesture | ``size_m`` lower |
| up, high, above, top, rise | hands higher | ``height_m`` higher |
| down, low, below, bottom, fall | hands lower | ``height_m`` lower |

A unit "has" a word when the word is said in its audio window (the unit + 0.44 s, as retrieval matches;
``labels``). Each readable descriptor is first stripped of what isn't the word: per speaker, a linear fit on log
duration and the number of words in the window (longer units are bigger and hold more words), so the effect is "this
unit vs other units of the same speaker, length and wordiness". Effect = mean difference in the descriptor's units
(cm), with a 95% interval from resampling takes. Null: the same effect for every other word said in >= 50 units; the
"rank" column says how unusual the group's effect is among those (a z-score against the other words' spread).

``uv run vocab word-check [--library ...]``
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DATA = Path.home() / "robotics/data/gesture"

GROUPS = (  # name, words, descriptor, expected sign
    ("self (me, my)", ("me", "my", "myself", "mine"), "reach_m", -1),
    ("you, your", ("you", "your", "yours", "yourself", "you're", "you've", "you'll"), "reach_m", +1),
    ("big words", ("big", "huge", "large", "whole", "everything", "massive", "enormous", "giant", "wide", "entire",
                   "everywhere", "world"), "size_m", +1),
    ("small words", ("small", "little", "tiny", "bit"), "size_m", -1),
    ("up words", ("up", "high", "higher", "above", "top", "rise", "raise", "sky"), "height_m", +1),
    ("down words", ("down", "low", "lower", "below", "bottom", "fall", "drop"), "height_m", -1),
)
TOKEN = re.compile(r"[a-z']+")


@dataclass
class WordCheckCfg:
    library: Path = DATA / "library_v1.npz"
    min_units: int = 50
    """Null words: said in at least this many units."""
    boot: int = 1000
    seed: int = 0
    out: Path = Path("logs/gesture/vocab/word_check")


def _residual(y: np.ndarray, spk: np.ndarray, covars: np.ndarray) -> np.ndarray:
    out = np.zeros_like(y)
    for s in np.unique(spk):
        m = spk == s
        X = np.column_stack([np.ones(m.sum()), covars[m]])
        beta, *_ = np.linalg.lstsq(X, y[m], rcond=None)
        out[m] = y[m] - X @ beta
    return out


def word_check(cfg: WordCheckCfg) -> Path:
    from booster_mjlab.gesture.labels import labels_path
    from booster_mjlab.gesture.quality import quality_path

    t0 = time.time()
    L = np.load(cfg.library)
    dz = np.load(cfg.library.with_name(cfg.library.stem + "_descriptors.npz"))
    lab = np.load(labels_path(cfg.library))
    keep = np.load(quality_path(cfg.library))["keep"] if quality_path(cfg.library).exists() else np.ones(len(lab["words"]), bool)
    uc = L["unit_clip"].astype(int)
    spk, take = L["clip_speaker"][uc][keep], L["clip_take"][uc][keep]
    names = [str(x) for x in dz["readable_names"]]
    R = dz["readable"][keep].astype(np.float64)
    toks = [set(TOKEN.findall(str(w).lower())) for w in lab["words"][keep]]
    n_words = np.array([len(TOKEN.findall(str(w).lower())) for w in lab["words"][keep]])
    sem = lab["sem_kind"][keep]
    covars = np.column_stack([np.log(R[:, names.index("duration_s")]), np.log1p(n_words)])
    resid = {d: _residual(R[:, names.index(d)], spk, covars) for d in ("reach_m", "size_m", "height_m")}
    has_words = n_words > 0

    vocab: dict[str, list[int]] = {}
    for u, ts in enumerate(toks):
        for t in ts:
            vocab.setdefault(t, []).append(u)
    rng = np.random.default_rng(cfg.seed)
    takes, tinv = np.unique(take, return_inverse=True)

    def effect(mask: np.ndarray, y: np.ndarray) -> float:
        return float(y[mask].mean() - y[has_words & ~mask].mean())

    def boot_ci(mask: np.ndarray, y: np.ndarray) -> tuple[float, float]:
        # resample takes; per take: sums of y with / without the word
        w_s = np.bincount(tinv, weights=y * mask, minlength=len(takes))
        w_n = np.bincount(tinv, weights=mask.astype(float), minlength=len(takes))
        o = has_words & ~mask
        o_s = np.bincount(tinv, weights=y * o, minlength=len(takes))
        o_n = np.bincount(tinv, weights=o.astype(float), minlength=len(takes))
        idx = rng.integers(0, len(takes), (cfg.boot, len(takes)))
        e = w_s[idx].sum(1) / np.maximum(w_n[idx].sum(1), 1) - o_s[idx].sum(1) / np.maximum(o_n[idx].sum(1), 1)
        return float(np.percentile(e, 2.5)), float(np.percentile(e, 97.5))

    group_words = {w for _, ws, _, _ in GROUPS for w in ws}
    null_words = [w for w, us in vocab.items() if len(us) >= cfg.min_units and w not in group_words]
    rows = []
    print(f"[word-check] {keep.sum()} kept units, {has_words.sum()} with words; null: {len(null_words)} other words "
          f"in >= {cfg.min_units} units")
    print(f"\n{'words':16} {'units':>6} {'measure':>9} {'expected':>8} {'effect cm':>9} {'95% interval':>15} "
          f"{'vs other words (z)':>18} {'BEAT semantic':>13}")
    for name, ws, desc, sign in GROUPS:
        mask = np.array([bool(t & set(ws)) for t in toks])
        y = resid[desc]
        e = effect(mask, y)
        lo, hi = boot_ci(mask, y)
        null = np.array([effect(np.isin(np.arange(len(y)), vocab[w]), y) for w in null_words])
        z = (e - null.mean()) / null.std()
        sem_share = float(np.isin(sem[mask], ["deictic", "iconic", "metaphoric"]).mean())
        rows.append({"group": name, "words": ws, "units": int(mask.sum()), "descriptor": desc, "expected": sign,
                     "effect_cm": 100 * e, "ci_cm": [100 * lo, 100 * hi], "z_vs_other_words": float(z),
                     "null_sd_cm": 100 * float(null.std()), "beat_semantic_share": sem_share,
                     "per_word": {w: {"units": len(vocab.get(w, [])),
                                      "effect_cm": 100 * effect(np.isin(np.arange(len(y)), vocab[w]), y)}
                                  for w in ws if len(vocab.get(w, [])) >= 10}})
        print(f"{name:16} {mask.sum():6} {desc:>9} {'+' if sign > 0 else '-':>8} {100 * e:+9.2f} "
              f"{f'{100 * lo:+.2f} .. {100 * hi:+.2f}':>15} {z:+18.1f} {100 * sem_share:12.0f}%")
    base_sem = float(np.isin(sem, ["deictic", "iconic", "metaphoric"]).mean())
    print(f"(effect: the group's units minus other units with words, same speaker / length / wordiness removed; "
          f"z: how far out it is among {len(null_words)} other words, sd of their effects "
          f"{', '.join(f'{r['descriptor']} {r['null_sd_cm']:.2f} cm' for r in rows[::2])}; "
          f"BEAT semantic: share annotated deictic / iconic / metaphoric, all units {100 * base_sem:.0f}%)")
    for r in rows:
        print(f"  {r['group']:16} " + ", ".join(f"{w} {v['effect_cm']:+.1f} ({v['units']})" for w, v in r["per_word"].items()))
    cfg.out.mkdir(parents=True, exist_ok=True)
    path = cfg.out / f"{time.strftime('%Y-%m-%d_%H-%M')}_{cfg.library.stem}.json"
    path.write_text(json.dumps({"cfg": {k: str(v) for k, v in vars(cfg).items()}, "rows": rows}, indent=1))
    print(f"[word-check] {path} ({time.time() - t0:.0f} s)")
    return path
