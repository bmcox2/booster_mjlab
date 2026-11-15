"""Motion words: k-means clusters of the units' shape vectors (motion-vocabulary plan, V5).

``uv run vocab clusters [--library ...] [--ks 256 512 1024]`` -> per K ``<library>_clusters_k<K>.npz``: centroids,
each unit's word (-1 = dropped by the quality gate), a name per word from its members' readable descriptors, and a table:
within-word spread (mean distance to the centre; random pairs of units are ~2.3 apart), word sizes, the share of
words with >= 20 members (enough real variants per word), and how many speakers share a word.

``uv run vocab cluster-grids --k 512 [--n 30]``: review videos for the "same kind of motion?" check (V5.4): 5 videos,
each 6 random words as rows of 6 random members (``logs/gesture/vocab/k<K>/grid_<i>.mp4`` + ``grids.json`` naming
the rows).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture import descriptors as D

DATA = Path.home() / "robotics/data/gesture"


def clusters_path(library: Path, k: int) -> Path:
    return library.with_name(f"{library.stem}_clusters_k{k}.npz")


@dataclass
class ClustersCfg:
    library: Path = DATA / "library_v1.npz"
    ks: tuple[int, ...] = (256, 512, 1024)
    min_members: int = 20
    seed: int = 0
    iters: int = 30


def _kmeans(X: np.ndarray, k: int, seed: int, iters: int) -> tuple[np.ndarray, np.ndarray]:
    from scipy.cluster.vq import kmeans2, vq

    cent, _ = kmeans2(X, k, iter=iters, seed=seed, minit="++")
    lab, _ = vq(X, cent)
    for c in np.flatnonzero(np.bincount(lab, minlength=k) == 0):  # empty words: re-seed at the worst-fit unit
        d = np.linalg.norm(X - cent[lab], axis=1)
        cent[c] = X[int(np.argmax(d))]
        lab, _ = vq(X, cent)
    return cent, lab


def name_word(readable: np.ndarray, arms: np.ndarray) -> str:
    """Name from the members: median readable descriptors, most common arms label."""
    return D.describe(np.median(readable, axis=0), int(np.bincount(arms, minlength=4).argmax()))


def clusters(cfg: ClustersCfg) -> list[Path]:
    t0 = time.time()
    L = np.load(cfg.library)
    dz = np.load(cfg.library.with_name(cfg.library.stem + "_descriptors.npz"))
    from booster_mjlab.gesture.quality import quality_path

    keep = np.load(quality_path(cfg.library))["keep"] if quality_path(cfg.library).exists() else np.ones(len(dz["arms"]), bool)
    X = dz["shape_z"].astype(np.float64)
    spk = L["clip_speaker"][L["unit_clip"]]
    rng = np.random.default_rng(cfg.seed)
    i, j = rng.integers(0, len(X), 5000), rng.integers(0, len(X), 5000)
    rand = float(np.median(np.linalg.norm(X[i] - X[j], axis=1)))
    idx = np.flatnonzero(keep)
    out = []
    print(f"[clusters] {len(idx)} kept units of {len(X)}; random pairs {rand:.2f} apart")
    print(f"{'K':>5} {'spread':>6} {'size min / median / max':>24} {'>= ' + str(cfg.min_members):>6} "
          f"{'speakers / word':>15} {'top speaker share':>17}")
    for k in cfg.ks:
        cent, lab = _kmeans(X[idx], k, cfg.seed, cfg.iters)
        word = np.full(len(X), -1)
        word[idx] = lab
        size = np.bincount(lab, minlength=k)
        spread = np.array([np.linalg.norm(X[idx][lab == c] - cent[c], axis=1).mean() if size[c] else 0 for c in range(k)])
        n_spk = np.array([len(set(spk[idx][lab == c])) for c in range(k)])
        top = np.array([np.bincount(np.unique(spk[idx][lab == c], return_inverse=True)[1]).max() / size[c]
                        if size[c] else 0 for c in range(k)])
        names = [name_word(dz["readable"][idx][lab == c], dz["arms"][idx][lab == c]) if size[c] else "" for c in range(k)]
        path = clusters_path(cfg.library, k)
        np.savez(path, centroids=cent, word=word, names=np.array(names), size=size, spread=spread)
        print(f"{k:5} {np.average(spread, weights=size):6.2f} {size.min():8} / {int(np.median(size)):6} / {size.max():5} "
              f"{100 * np.mean(size >= cfg.min_members):5.0f}% {np.median(n_spk):15.0f} {np.median(top):16.0%}")
        out.append(path)
    print(f"[clusters] ({time.time() - t0:.0f} s) -> {[p.name for p in out]}")
    return out


@dataclass
class GridsCfg:
    library: Path = DATA / "library_v1.npz"
    k: int = 512
    n: int = 30
    """Words to review (rows), 6 per video."""
    members: int = 6
    seed: int = 0
    out: Path = Path("logs/gesture/vocab")
    tile: int = 160


def cluster_grids(cfg: GridsCfg) -> Path:
    from booster_mjlab.gesture.named import _render

    z = np.load(clusters_path(cfg.library, cfg.k))
    L = np.load(cfg.library)
    src, take = L["clip_source"], L["clip_take"]
    uc, ua, ub = L["unit_clip"], L["unit_start"], L["unit_end"]
    rng = np.random.default_rng(cfg.seed)
    words = rng.choice(np.flatnonzero(z["size"] >= cfg.members), cfg.n, replace=False)
    out = cfg.out / f"k{cfg.k}"
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for v in range(0, cfg.n, 6):
        cands, rows = [], []
        for w in words[v:v + 6]:
            members = np.flatnonzero(z["word"] == w)
            pick, seen = [], set()  # different takes where possible
            for u in rng.permutation(members):
                if take[uc[u]] not in seen or len(members) < 3 * cfg.members:
                    pick.append(int(u))
                    seen.add(take[uc[u]])
                if len(pick) == cfg.members:
                    break
            rows.append({"word": int(w), "name": str(z["names"][w]), "size": int(z["size"][w]), "units": pick})
            cands += [{"source": str(src[uc[u]]), "a": int(ua[u]), "b": int(ub[u]), "stroke": -100} for u in pick]
        path = _render(f"grid_{v // 6}", cands, out, tile=cfg.tile, cols=cfg.members)
        index.append({"video": str(path), "rows": rows})
        print(f"[grids] {path}: " + "; ".join(f"row {r + 1} = word {x['word']} ({x['name']}, {x['size']} units)"
                                            for r, x in enumerate(rows)))
    (out / "grids.json").write_text(json.dumps(index, indent=1))
    return out / "grids.json"
