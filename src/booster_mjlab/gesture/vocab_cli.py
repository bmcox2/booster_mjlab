"""``uv run vocab <command>``: motion-vocabulary tools (notes/plans/motion_tokens_plan.md).

Kept apart from ``uv run gesture`` until the robot day (2026-11-19) so nothing the robot runs changes; folded into
``gesture`` afterwards.

    uv run vocab descriptors [--library ...]           # V3: unit descriptors -> <library>_descriptors.npz
    uv run vocab neighbours [--n 10] [--k 5]            # V3 check: random units next to their nearest neighbours
    uv run vocab build-units [--library ...]            # V6: robot-side units file (no frame-level arrays)
    uv run vocab units-check [--units ...]              # V6 check: same replay from the units file as from the library
    uv run vocab eval [--selectors v0 random real]      # E1: metrics on held-out speakers
    uv run vocab unit-labels [--library ...]            # V2: words / emotion / sem label per unit (sidecar file)
    uv run vocab wordvec                                # GloVe 300-d lookup table (50k words, float16)
    uv run vocab probe [--library ...]                  # M2 step 0: do words help predict the motion word?
    uv run vocab probe --target movement                # sequence-only test: movement-only words, prev pose control
    uv run vocab word-check                             # do particular words move the hands as expected?
    uv run vocab probe-regress                          # words probe without clusters (continuous targets, ridge)
    uv run vocab rating-clips [--versions ...] [--out]  # E2: rating videos (real + versions from rating.PRESETS)
    uv run vocab named-mine                             # V9: named-gesture candidates from all 19 speakers (review grids)
    uv run vocab persona [--anchor 9_miranda]           # V8: speakers who stand and move like the anchor
    uv run vocab rating-metrics [--ratings <json>]      # E2: trunk sway, hand jitter, rest / gesture contrast per version
    uv run vocab quality [--library ...]                # V4: quality gate per unit
    uv run vocab clusters [--ks 256 512 1024]           # V5: motion words (k-means), stats per K
    uv run vocab cluster-grids --k 512                  # V5 check: review videos of random words
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import tyro

from booster_mjlab.gesture import descriptors as D

GESTURE_DATA = Path.home() / "robotics/data/gesture"
LIB_V0 = GESTURE_DATA / "library_v0.npz"


def descriptors_path(library: Path) -> Path:
    return library.with_name(library.stem + "_descriptors.npz")


@dataclass
class DescriptorsCfg:
    library: Path = LIB_V0
    normalizer_from: Path | None = GESTURE_DATA / "library_v0_descriptors.npz"
    """Frozen scaling: reuse this file's normalizer (v0's), so distances and FD mean the same for every library
    version. Fit afresh when the file is missing or is this library's own."""


def descriptors(cfg: DescriptorsCfg) -> Path:
    """Shape vectors + readable descriptors of every unit (training speakers only)."""
    from booster_mjlab.gesture.generate import Units

    t0 = time.time()
    units = Units(cfg.library)  # for stroke counts with the clip around each unit
    d = D.library_descriptors(cfg.library, units.strokes)
    frozen = cfg.normalizer_from and cfg.normalizer_from.exists() and cfg.normalizer_from != descriptors_path(cfg.library)
    norm = D.Normalizer.from_dict(np.load(cfg.normalizer_from)) if frozen else D.Normalizer.fit(d["shape"])
    print(f"[descriptors] normalizer: {cfg.normalizer_from if frozen else 'fit on this library'}")
    out = descriptors_path(cfg.library)
    np.savez(out, **d, shape_z=norm(d["shape"]).astype(np.float32), readable_names=np.array(D.READABLE),
             unit_clip=units.clip, unit_start=units.a, unit_end=units.b, **norm.to_dict())
    r = d["readable"]
    print(f"[descriptors] {len(r)} units in {time.time() - t0:.0f} s -> {out}")
    print(f"{'descriptor':12} {'p5':>7} {'p25':>7} {'median':>7} {'p75':>7} {'p95':>7}")
    for i, n in enumerate(D.READABLE):
        print(f"{n:12} " + " ".join(f"{v:7.3f}" for v in np.percentile(r[:, i], [5, 25, 50, 75, 95])))
    print("arms: " + ", ".join(f"{lab} {c}" for lab, c in zip(D.ARM_LABELS, np.bincount(d["arms"], minlength=4))))
    return out


@dataclass
class NeighboursCfg:
    library: Path = LIB_V0
    n: int = 10
    """Random units (rows)."""
    k: int = 5
    """Nearest neighbours per unit (columns after the first), each from another take."""
    seed: int = 0
    out: Path = Path("logs/gesture/vocab/neighbours")
    tile: int = 160


def neighbours(cfg: NeighboursCfg) -> Path:
    """Grid video: each row = a random moving unit (column 0) and its k nearest units by shape vector from other
    takes. If the descriptor works, each row looks like one kind of gesture."""
    import json

    from booster_mjlab.gesture.named import _render

    z = np.load(descriptors_path(cfg.library))
    L = np.load(cfg.library)
    take, src, spk = L["clip_take"], L["clip_source"], L["clip_speaker"]
    X = z["shape_z"].astype(np.float64)
    uc, ua, ub = z["unit_clip"], z["unit_start"], z["unit_end"]
    rng = np.random.default_rng(cfg.seed)
    pool = np.flatnonzero(z["arms"] > 0)
    rows, cands = [], []
    for q in rng.choice(pool, cfg.n, replace=False):
        d = np.linalg.norm(X - X[q], axis=1)
        d[take[uc] == take[uc[q]]] = np.inf
        nn = np.argsort(d)[: cfg.k]
        row = [int(q), *map(int, nn)]
        rows.append({"units": row, "dist": [0.0, *map(float, d[nn])],
                     "describe": [D.describe(z["readable"][u], int(z["arms"][u])) for u in row],
                     "speaker": [str(spk[uc[u]]) for u in row]})
        cands += [{"source": str(src[uc[u]]), "a": int(ua[u]), "b": int(ub[u]), "stroke": -100} for u in row]
    cfg.out.mkdir(parents=True, exist_ok=True)
    tag = f"{cfg.library.stem}_seed{cfg.seed}"
    path = _render(tag, cands, cfg.out, tile=cfg.tile, cols=cfg.k + 1)
    # Median distance between random pairs, to read the neighbour distances against.
    i, j = rng.integers(0, len(X), 5000), rng.integers(0, len(X), 5000)
    rand = float(np.median(np.linalg.norm(X[i] - X[j], axis=1)))
    (cfg.out / f"{tag}.json").write_text(json.dumps({"random_pair_median": rand, "rows": rows}, indent=1))
    for r in rows:
        print(f"unit {r['units'][0]:6} ({r['describe'][0]}): nn dist {np.round(r['dist'][1:], 2).tolist()} "
              f"(random pairs {rand:.2f})")
    print(f"[neighbours] {path}: column 0 = a random unit, columns 1-{cfg.k} = its nearest units from other takes")
    return path


@dataclass
class WordvecCfg:
    n_words: int = 50_000
    """Keep the most frequent words (GloVe is ordered by frequency)."""


def main() -> None:
    import sys

    from booster_mjlab.gesture import clusters as C
    from booster_mjlab.gesture import labels as LB
    from booster_mjlab.gesture import probe as P
    from booster_mjlab.gesture import quality as Q
    from booster_mjlab.gesture import units_file as U
    from booster_mjlab.gesture import word_check as WC
    from booster_mjlab.gesture import probe_regress as PR
    from booster_mjlab.gesture import rating as RT
    from booster_mjlab.gesture import rating_metrics as RM
    from booster_mjlab.gesture import persona as PS
    from booster_mjlab.gesture import named_pool as NP

    cmds = {
        "descriptors": (DescriptorsCfg, descriptors),
        "neighbours": (NeighboursCfg, neighbours),
        "build-units": (U.BuildUnitsCfg, U.build_units),
        "units-check": (U.UnitsCheckCfg, U.units_check),
        "unit-labels": (LB.LabelsCfg, LB.unit_labels),
        "probe": (P.ProbeCfg, P.probe),
        "word-check": (WC.WordCheckCfg, WC.word_check),
        "probe-regress": (PR.RegressCfg, PR.probe_regress),
        "rating-clips": (RT.RatingClipsCfg, RT.rating_clips),
        "rating-metrics": (RM.RatingMetricsCfg, RM.rating_metrics),
        "persona": (PS.PersonaCfg, PS.persona),
        "named-mine": (NP.NamedMineCfg, NP.named_mine),
        "quality": (Q.QualityCfg, Q.quality),
        "foot-lock-sweep": (Q.SweepCfg, Q.foot_lock_sweep),
        "clusters": (C.ClustersCfg, C.clusters),
        "cluster-grids": (C.GridsCfg, C.cluster_grids),
        "wordvec": (WordvecCfg, lambda c: __import__("booster_mjlab.gesture.wordvec", fromlist=["build"]).build(c.n_words)),
    }
    if len(sys.argv) < 2 or sys.argv[1] in ("eval", "-h", "--help"):  # the eval harness pulls in more; load on demand
        from booster_mjlab.gesture import evaluate as E

        cmds["eval"] = (E.EvalCfg, E.evaluate)
    cmd = tyro.extras.subcommand_cli_from_dict({k: c for k, (c, _) in cmds.items()})
    next(fn for c, fn in cmds.values() if isinstance(cmd, c))(cmd)


if __name__ == "__main__":
    main()
