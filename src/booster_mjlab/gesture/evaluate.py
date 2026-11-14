"""E1: compare gesture selectors on held-out speakers (motion-vocabulary plan, steps E1 / M5 / the gates).

``uv run vocab eval [--set heldout-val] [--selectors real v0 random]``

Queries are the held-out speakers' Tier A clips (people the vocabulary never saw): their audio (``wave16k``, sliced to
the clip) and words (``textgrid``). Each selector turns a query into K1 motion; ``real`` is the speaker's own motion
(retargeted to the K1, the training-data pipeline), the reference everything is read against.

Selectors: ``real``; ``v0`` = retrieval as ``gesture generate`` does it (segment, candidates, Viterbi search, stitch
with crossfades; no foot lock, which only moves the legs); ``random`` = the same with the audio terms off
(``GenCfg.random_baseline``). A learned selector (M4) plugs in as another name.

Metrics (per selector, pooled over clips):
- **beat**: strong audio accents with a stroke end within 0.14 s (as ``gesture check``), and the same strokes against
  accents moved to random times (chance). Motion leads audio by 0.44 s in retrieval output (``LEAD_S``); real motion
  is on its audio's own clock.
- **diversity**: the output re-cut into units (``motion.cut_units``) and each assigned to a motion word (pilot k-means
  on the library's shape vectors until V5's clusters exist): distinct words per minute; and for retrieval, how often
  the same library unit is reused across the whole eval.
- **FD**: Fréchet distance between the shape vectors (``descriptors``) of the output's units and those of the real
  held-out units (the "FGD" idea on our descriptors; lower = more like real gesturing). ``real`` gets a split-half
  value (half the clips vs the other half): the floor to read the others against.
- **energy**: mean hand speed (m/s, both hands), vs real.
- **select ms / s**: selection time (segment + candidates + search) per second of audio.
- **semantic hits**: needs BEAT2 ``sem`` labels per unit (V2): not yet.

Output: ``logs/gesture/vocab/eval/<name>.json`` (summary + per clip) and a table.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import linalg

from booster_mjlab.gesture import audio as A
from booster_mjlab.gesture import descriptors as D
from booster_mjlab.gesture import motion as M
from booster_mjlab.gesture.analysis import recording_features, stroke_ends, strong_accents
from booster_mjlab.gesture.textgrid import read_words, words_between

DATA = Path.home() / "robotics/data"
BEAT2 = DATA / "BEAT2/beat_english_v2.0.0"
COMBINED = DATA / "beat2_full_torso/combined"
SEGMENTS = DATA / "beat2_full_torso/segments.json"
GESTURE_DATA = DATA / "gesture"
FPS = 50.0
HIT_FRAMES = 7  # 0.14 s, as gesture check


@dataclass
class EvalCfg:
    library: Path = GESTURE_DATA / "library_v0.npz"
    set: str = "heldout-val"
    """Combined motion file of the queries (beat2-full-torso-<set>.npz). heldout-test only at the gates."""
    selectors: tuple[str, ...] = ("real", "v0", "random")
    max_clips: int | None = None
    """Fewer clips for a quick run (taken round-robin over speakers)."""
    speaker: str | None = None
    """Persona for the retrieval selectors (None: all library speakers)."""
    clips: Path = GESTURE_DATA / "clips_v0"
    """Clip pack v1 folder (``vocab build-units``) for stitching."""
    clusters: int = 128
    """Pilot motion words (k-means on the library's shape vectors) until V5's clusters exist."""
    seed: int = 0
    out: Path = Path("logs/gesture/vocab/eval")
    name: str | None = None


# ------------------------------------------------------------------------------------------------ queries


@dataclass
class Query:
    clip: str
    take: str
    speaker: str
    reply: object  # generate.Reply
    real_motion: np.ndarray  # (n, 9) MOTION_FEATURES
    real_joints: np.ndarray  # (n, 22)


def _jaw_ok(take: str) -> bool:
    from booster_mjlab.gesture.sync import jaw_sync

    cache_path = GESTURE_DATA / "jaw_sync.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    if take not in cache:
        return jaw_sync(BEAT2 / "smplxflame_30" / f"{take}.npz", BEAT2 / "wave16k" / f"{take}.wav").passed
    return bool(cache[take]["passed"])


def load_queries(cfg: EvalCfg) -> tuple[list[Query], dict]:
    from booster_mjlab.gesture.generate import Reply
    from booster_mjlab.gesture.library import body_names

    segs = {c["name"]: c for t in json.loads(SEGMENTS.read_text())["takes"] for c in t["clips"]}
    z = np.load(COMBINED / f"beat2-full-torso-{cfg.set}.npz")
    names = [str(n) for n in z["clip_names"]]
    starts = np.concatenate([[0], np.cumsum(z["clip_lengths"])]).astype(int)
    skipped = {"tier_b": 0, "no_audio": 0, "no_words": 0, "jaw": 0}
    pool: dict[str, list[int]] = {}
    for i, n in enumerate(names):
        c = segs.get(n)
        if c is None or c["tier"] != "A":
            skipped["tier_b"] += 1
            continue
        if not (BEAT2 / "wave16k" / f"{c['take']}.wav").exists():
            skipped["no_audio"] += 1
            continue
        if not (BEAT2 / "textgrid" / f"{c['take']}.TextGrid").exists():
            skipped["no_words"] += 1
            continue
        pool.setdefault(c["speaker"], []).append(i)
    order = []  # round-robin over speakers, so a short run still covers everyone
    lists = [list(v) for _, v in sorted(pool.items())]
    while any(lists):
        for v in lists:
            if v:
                order.append(v.pop(0))
    bp, bq, jp = z["body_pos_w"], z["body_quat_w"], z["joint_pos"]
    bn = body_names()
    out, jaw = [], {}
    for i in order:
        if cfg.max_clips and len(out) >= cfg.max_clips:
            break
        c = segs[names[i]]
        if c["take"] not in jaw:
            jaw[c["take"]] = _jaw_ok(c["take"])
        if not jaw[c["take"]]:
            skipped["jaw"] += 1
            continue
        a, b = starts[i], starts[i + 1]
        x, rate = A.load_audio(BEAT2 / "wave16k" / f"{c['take']}.wav")
        n = b - a
        seg_audio = x[int(round(c["start"] * rate)): int(round(c["start"] * rate)) + int(n / FPS * rate)]
        feats, voiced, pitch = recording_features(A.speech_features(seg_audio, rate, FPS))
        m = min(n, len(feats))
        feats, voiced, pitch = feats[:m], voiced[:m], pitch[:m]
        words = words_between(read_words(BEAT2 / "textgrid" / f"{c['take']}.TextGrid"), c["start"], c["start"] + m / FPS)
        reply = Reply(Path(names[i]), feats, voiced, pitch, strong_accents(feats, FPS), words, m / FPS, audio=seg_audio)
        mot = M.hand_features(bp[a:a + m], bq[a:a + m], bn, FPS)
        out.append(Query(names[i], c["take"], c["speaker"], reply, mot, jp[a:a + m]))
    return out, skipped


# ------------------------------------------------------------------------------------------------ selectors


class Retrieval:
    """``gesture generate``'s selection + stitch, then forward kinematics for the hand features."""

    def __init__(self, cfg: EvalCfg, random_baseline: bool):
        from booster_mjlab.gesture.generate import GenCfg, Units, _tool

        self.units = Units(cfg.library)
        self.gen = GenCfg(reply=Path("."), library=cfg.library, speaker=cfg.speaker, seed=cfg.seed,
                          random_baseline=random_baseline)
        gc = _tool("ground_clip")
        self.g = gc.Grounder(gc.DEFAULT_GMR_XML, gc.DEFAULT_ROBOT_XML)
        self.names = [self.g.rob.body(b).name for b in range(1, self.g.rob.nbody)]
        self.rng = np.random.default_rng(cfg.seed)

    def __call__(self, q: Query) -> dict:
        from booster_mjlab.gesture.generate import LEAD_S, _sample, candidates, search, segment, stitch

        t0 = time.perf_counter()
        segs = segment(q.reply, self.gen)
        cands, costs = [], []
        for s in segs:
            c, k, _ = candidates(self.units, q.reply, s, self.gen, self.rng)
            cands.append(c)
            costs.append(k)
        chosen = search(self.units, cands, costs, self.gen, [a / FPS for a, _ in segs])
        t_sel = time.perf_counter() - t0
        motion = stitch(self.units, segs, chosen, self.gen)
        n = len(q.reply.feats)
        pos, rot, dof = _sample(motion, np.arange(n) / FPS)
        bp, bq, jp = np.zeros((n, len(self.names), 3)), np.zeros((n, len(self.names), 4)), np.zeros((n, 22))
        for t in range(n):
            self.g.set_pose(pos[t], rot[t], dof[t])
            bp[t], bq[t] = self.g.data.xpos[1:], self.g.data.xquat[1:]
            jp[t] = self.g.data.qpos[7:29]
        return {"motion": M.hand_features(bp, bq, self.names, FPS), "joints": jp, "lead": round(LEAD_S * FPS),
                "units": [int(u) for u in chosen], "select_s": t_sel}


# ------------------------------------------------------------------------------------------------ metrics


def frechet(a: np.ndarray, b: np.ndarray) -> float:
    """Fréchet distance between Gaussians fitted to two sets of vectors."""
    mu1, mu2 = a.mean(0), b.mean(0)
    s1, s2 = np.cov(a, rowvar=False), np.cov(b, rowvar=False)
    covmean, _ = linalg.sqrtm(s1 @ s2, disp=False)
    covmean = covmean.real
    return float(((mu1 - mu2) ** 2).sum() + np.trace(s1 + s2 - 2 * covmean))


def clip_metrics(q: Query, out: dict, norm: D.Normalizer, centroids: np.ndarray, rng) -> dict:
    mot, jp, lead = out["motion"], out["joints"], out["lead"]
    speed = mot[:, 2]
    acc = q.reply.accents + lead
    acc = acc[acc < len(speed)]
    ends = stroke_ends(speed, FPS)
    hits = sum(bool(len(ends) and np.min(np.abs(ends - a)) <= HIT_FRAMES) for a in acc)
    fake = rng.integers(lead, len(speed), size=(200, max(len(acc), 1)))
    chance = float(np.mean(np.min(np.abs(ends[None, None, :] - fake[..., None]), axis=-1) <= HIT_FRAMES)) if len(ends) else 0.0
    bounds = M.cut_units(speed, FPS)
    shapes = np.array([D.unit_descriptors(mot[a:b], jp[a:b], FPS)[0] for a, b in zip(bounds[:-1], bounds[1:])])
    sz = norm(shapes)
    words = np.argmin(((sz[:, None, :] - centroids[None]) ** 2).sum(-1), axis=1)
    # Hits with the accents shifted by each lag in +-0.5 s (positive: strokes end after the heard accent), to find
    # each selector's own timing: real people's stroke ends aren't on the accent itself.
    lags = np.arange(-25, 26, 2)
    hits_by_lag = [sum(bool(len(ends) and np.min(np.abs(ends - (a + L))) <= HIT_FRAMES) for a in acc) for L in lags]
    return {"clip": q.clip, "speaker": q.speaker, "seconds": len(speed) / FPS, "accents": int(len(acc)), "hits": int(hits),
            "hits_by_lag": hits_by_lag,
            "chance": chance, "hand_speed": float(speed.mean()), "units_cut": int(len(sz)),
            "words": words.tolist(), "shape_z": sz, "lib_units": out.get("units"), "select_s": out.get("select_s")}


def summarize(rows: list[dict], real_z: np.ndarray | None) -> dict:
    secs = sum(r["seconds"] for r in rows)
    acc = sum(r["accents"] for r in rows)
    Z = np.concatenate([r["shape_z"] for r in rows])
    s = {"clips": len(rows), "minutes": secs / 60, "accents": acc,
         "beat_hit": sum(r["hits"] for r in rows) / max(acc, 1),
         "beat_chance": sum(r["chance"] * r["accents"] for r in rows) / max(acc, 1),
         "beat_best_lag_s": 0.0, "beat_hit_best": 0.0,
         "words_per_min": float(np.mean([len(set(r["words"])) / (r["seconds"] / 60) for r in rows])),
         "hand_speed": float(np.mean([r["hand_speed"] for r in rows]))}
    by_lag = np.sum([r["hits_by_lag"] for r in rows], axis=0) / max(acc, 1)
    s["beat_best_lag_s"], s["beat_hit_best"] = float(np.arange(-25, 26, 2)[np.argmax(by_lag)] / FPS), float(by_lag.max())
    if real_z is not None:
        s["fd_vs_real"] = frechet(Z, real_z)
    lib = [u for r in rows for u in (r["lib_units"] or [])]
    if lib:
        s["unit_reuse"] = 1 - len(set(lib)) / len(lib)  # share of picks that repeat an earlier pick
        s["select_ms_per_s"] = 1000 * sum(r["select_s"] for r in rows) / secs
    return s


def evaluate(cfg: EvalCfg) -> Path:
    from scipy.cluster.vq import kmeans2

    from booster_mjlab.gesture.units_file import use_clip_pack

    t0 = time.time()
    use_clip_pack(cfg.clips)
    dz = np.load(cfg.library.with_name(cfg.library.stem + "_descriptors.npz"))
    norm = D.Normalizer.from_dict(dz)
    centroids, _ = kmeans2(dz["shape_z"].astype(np.float64), cfg.clusters, seed=cfg.seed, minit="++")
    queries, skipped = load_queries(cfg)
    spk = sorted({q.speaker for q in queries})
    print(f"[eval] {len(queries)} clips ({sum(len(q.reply.feats) for q in queries) / FPS / 60:.1f} min) of {spk} from "
          f"{cfg.set}; skipped {skipped} ({time.time() - t0:.0f} s)")
    rng = np.random.default_rng(cfg.seed)
    rows: dict[str, list[dict]] = {}
    for sel in cfg.selectors:
        t1 = time.time()
        if sel == "real":
            run = lambda q: {"motion": q.real_motion, "joints": q.real_joints, "lead": 0}  # noqa: E731
        elif sel in ("v0", "random"):
            run = Retrieval(cfg, random_baseline=sel == "random")
        else:
            raise SystemExit(f"unknown selector {sel}")
        rows[sel] = [clip_metrics(q, run(q), norm, centroids, rng) for q in queries]
        print(f"[eval] {sel}: {time.time() - t1:.0f} s")
    real_z = np.concatenate([r["shape_z"] for r in rows["real"]]) if "real" in rows else None
    summary = {}
    for sel, R in rows.items():
        summary[sel] = summarize(R, real_z if sel != "real" else None)
    if "real" in rows:  # split half: odd vs even clips, the floor for FD
        R = rows["real"]
        summary["real"]["fd_vs_real"] = frechet(np.concatenate([r["shape_z"] for r in R[0::2]]),
                                                np.concatenate([r["shape_z"] for r in R[1::2]]))
    print(f"\n{'selector':9} {'clips':>5} {'min':>5} {'beat hit':>8} {'chance':>6} {'best (lag s)':>13} {'words/min':>9} {'FD':>6} "
          f"{'hands m/s':>9} {'reuse':>6} {'sel ms/s':>8}")
    for sel, s in summary.items():
        print(f"{sel:9} {s['clips']:5} {s['minutes']:5.1f} {100 * s['beat_hit']:7.0f}% {100 * s['beat_chance']:5.0f}% "
              f"{100 * s['beat_hit_best']:6.0f}% ({s['beat_best_lag_s']:+.2f}) {s['words_per_min']:9.1f} {s.get('fd_vs_real', float('nan')):6.2f} {s['hand_speed']:9.2f} "
              f"{100 * s['unit_reuse'] if 'unit_reuse' in s else float('nan'):5.0f}% "
              f"{s.get('select_ms_per_s', float('nan')):8.1f}")
    print("(real FD = split half: the floor. beat chance = same strokes vs random accent times.)")
    cfg.out.mkdir(parents=True, exist_ok=True)
    name = cfg.name or f"{time.strftime('%Y-%m-%d_%H-%M')}_{cfg.set}_{cfg.library.stem}"
    path = cfg.out / f"{name}.json"
    per_clip = {sel: [{k: v for k, v in r.items() if k != "shape_z"} for r in R] for sel, R in rows.items()}
    path.write_text(json.dumps({"cfg": {k: str(v) for k, v in vars(cfg).items()}, "skipped": skipped,
                                "summary": summary, "clips": per_clip}, indent=1))
    print(f"[eval] {path} ({time.time() - t0:.0f} s)")
    return path
