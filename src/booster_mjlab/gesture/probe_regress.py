"""Words probe without clusters (motion-vocabulary plan, M2 follow-up, 2026-11-15).

The cluster probe (``probe``) asks whether the inputs predict a unit's motion word; if k-means cut gestures along
lines unrelated to meaning, words could look useless when they aren't. This predicts the unit's **continuous**
description instead, so no clustering choice is involved:

- ``movement``: the movement vector (``probe.movement_vectors``: each hand path relative to its start, 7 x 3 per hand,
  plus energy; 44 numbers);
- readable descriptors one by one: speed (mean / peak), reach, size, height, which hand (left share), symmetry, held
  share. Duration and stroke count are left out (they follow the cut, not the gesture).

Same inputs, split and controls as ``probe`` (speaker + emotion always in; audio; words; shuffled words; previous
unit's end arm pose). Model: ridge regression (linear, closed form), penalty picked on the val takes. Reported on the
test takes: R^2, the share of the variation explained (0 = no better than each target's training mean, 1 = perfect);
for ``movement``, the mean over its 44 numbers. The deciding numbers are the gaps: words vs shuffled words.

``uv run vocab probe-regress [--library ...]``
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DATA = Path.home() / "robotics/data/gesture"
READABLE_TARGETS = ("speed_mean", "speed_peak", "reach_m", "size_m", "height_m", "left_share", "symmetry", "held_frac")


@dataclass
class RegressCfg:
    library: Path = DATA / "library_v1.npz"
    word_dims: int = 64
    alphas: tuple[float, ...] = (0.1, 1.0, 10.0, 100.0, 1000.0, 10000.0)
    kept_only: bool = True
    """Only units the quality gate keeps (``vocab quality``), as the vocabulary."""
    seed: int = 0
    out: Path = Path("logs/gesture/vocab/probe")


def _ridge(X: np.ndarray, Y: np.ndarray, split, alphas) -> dict:
    """Standardize on train; fit per alpha; pick by mean val R^2; report test R^2 per target column."""
    tr, va, te = split
    mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-6
    Xs = np.column_stack([np.ones(len(X)), (X - mu) / sd])
    ym, ys = Y[tr].mean(0), Y[tr].std(0) + 1e-9
    Ys = (Y - ym) / ys
    A = Xs[tr].T @ Xs[tr]
    B = Xs[tr].T @ Ys[tr]
    I = np.eye(A.shape[0])
    I[0, 0] = 0  # don't shrink the intercept

    def r2(W, idx):
        res = Ys[idx] - Xs[idx] @ W
        tot = Ys[idx] - Ys[tr].mean(0)
        return 1 - (res ** 2).sum(0) / (tot ** 2).sum(0)

    best = None
    for a in alphas:
        W = np.linalg.solve(A + a * I, B)
        v = float(r2(W, va).mean())
        if best is None or v > best[0]:
            best = (v, a, W)
    return {"r2": r2(best[2], te), "alpha": best[1], "val_r2": best[0]}


def probe_regress(cfg: RegressCfg) -> Path:
    from booster_mjlab.gesture.labels import labels_path
    from booster_mjlab.gesture.probe import _audio_windows, _end_pose, _onehot, movement_vectors
    from booster_mjlab.gesture.quality import quality_path
    from booster_mjlab.gesture.wordvec import WordVectors

    t0 = time.time()
    L = np.load(cfg.library)
    dz = np.load(cfg.library.with_name(cfg.library.stem + "_descriptors.npz"))
    lab = np.load(labels_path(cfg.library))
    uc = L["unit_clip"].astype(int)
    take, spk = L["clip_take"][uc], L["clip_speaker"][uc]
    n = len(uc)
    rng = np.random.default_rng(cfg.seed)  # same take split as ``probe``
    takes = rng.permutation(np.unique(take))
    k1, k2 = int(0.70 * len(takes)), int(0.85 * len(takes))
    part = {t: i for i, ts in enumerate((takes[:k1], takes[k1:k2], takes[k2:])) for t in ts}
    which = np.array([part[t] for t in take])
    keep = np.load(quality_path(cfg.library))["keep"] if cfg.kept_only else np.ones(n, bool)
    split = tuple(np.flatnonzero((which == i) & keep) for i in range(3))

    Z = dz["shape_z"].astype(np.float64)
    names = [str(x) for x in dz["readable_names"]]
    targets = {"movement": movement_vectors(Z)}
    for d in READABLE_TARGETS:
        targets[d] = dz["readable"][:, names.index(d)].astype(np.float64)[:, None]

    base = np.hstack([_onehot(spk), _onehot(lab["emotion"])])
    audio = _audio_windows(cfg.library)
    wv = WordVectors()
    now_w, next_w = lab["words"], lab["next_words"]
    W = np.zeros((n, 2 * wv.dim), np.float32)
    cnt = np.zeros((n, 2), np.float32)
    for u in range(n):
        W[u, :wv.dim], cnt[u, 0] = wv.mean(str(now_w[u]), content_only=True)
        W[u, wv.dim:], cnt[u, 1] = wv.mean(str(next_w[u]), content_only=True)
    words = []
    for half in (slice(0, wv.dim), slice(wv.dim, 2 * wv.dim)):
        Wh = W[:, half]
        mu = Wh[split[0]].mean(0)
        _, _, vt = np.linalg.svd(Wh[split[0]] - mu, full_matrices=False)
        words.append((Wh - mu) @ vt[: cfg.word_dims].T)
    words = np.hstack(words + [np.log1p(cnt)])
    shuffled = words[rng.permutation(n)]
    ua, ub = L["unit_start"], L["unit_end"]
    cont = np.r_[False, (uc[1:] == uc[:-1]) & (ua[1:] == ub[:-1])]
    prev_pose = np.zeros((n, 9))
    prev_pose[cont, :8] = _end_pose(Z)[np.flatnonzero(cont) - 1]
    prev_pose[~cont, 8] = 1

    sets = {
        "speaker+emotion": [base],
        "+ audio": [base, audio],
        "+ words": [base, words],
        "+ audio + words": [base, audio, words],
        "+ audio + shuffled words": [base, audio, shuffled],
        "+ audio + prev pose": [base, audio, prev_pose],
        "+ audio + prev pose + words": [base, audio, prev_pose, words],
        "+ audio + prev pose + shuffled words": [base, audio, prev_pose, shuffled],
    }
    print(f"[probe-regress] {sum(len(s) for s in split)} units ({'kept only' if cfg.kept_only else 'all'}; train / val "
          f"/ test {[len(s) for s in split]}), words known for {100 * np.mean(cnt[:, 0] > 0):.0f}% ({time.time() - t0:.0f} s)")
    res: dict[str, dict] = {}
    for name, parts in sets.items():
        X = np.hstack(parts).astype(np.float64)
        res[name] = {}
        for tname, Y in targets.items():
            r = _ridge(X, Y, split, cfg.alphas)
            res[name][tname] = {"r2": float(r["r2"].mean()), "alpha": r["alpha"]}

    cols = list(targets)
    print(f"\nTest takes ({len(split[2])} units). R^2 (share of variation explained; movement = mean of 44 numbers):")
    print(f"{'inputs':38}" + "".join(f"{c[:10]:>11}" for c in cols))
    for name in sets:
        print(f"{name:38}" + "".join(f"{res[name][c]['r2']:11.3f}" for c in cols))
    for a, b in (("+ audio + words", "+ audio + shuffled words"),
                 ("+ audio + prev pose + words", "+ audio + prev pose + shuffled words")):
        print(f"{'gain: ' + a[2:] + ' vs shuffled':38}" + "".join(f"{res[a][c]['r2'] - res[b][c]['r2']:+11.3f}" for c in cols))
    cfg.out.mkdir(parents=True, exist_ok=True)
    path = cfg.out / f"{time.strftime('%Y-%m-%d_%H-%M')}_{cfg.library.stem}_regress.json"
    path.write_text(json.dumps({"cfg": {k: str(v) for k, v in vars(cfg).items()}, "results": res}, indent=1))
    print(f"[probe-regress] {path} ({time.time() - t0:.0f} s)")
    return path
