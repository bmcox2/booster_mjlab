"""E1: compare gesture selectors on held-out speakers (motion-vocabulary plan, steps E1 / M5 / the gates).

``uv run vocab eval [--set heldout-val] [--selectors real stream stream-random v0 random] [--speaker 9_miranda]``

Queries are the held-out speakers' Tier A clips (people the vocabulary never saw): their audio (``wave16k``, sliced to
the clip) and words (``textgrid``). Each selector turns a query into K1 motion; ``real`` is the speaker's own motion
(retargeted to the K1, the training-data pipeline), the reference everything is read against.

Selectors:
- ``real``: the reference.
- ``stream``: **what the robot runs**: all queries played as one session through ``MotionStream`` (``stream_replay``),
  each clip one reply, cut into speech-loop-like pieces at word boundaries (~3 s), with pre-start, idle between replies,
  foot lock and context modulation; the published joint positions are measured. ``stream-random``: the same with the
  audio terms off (``GenCfg.random_baseline``).
- ``v0`` / ``random``: the offline path (``gesture generate``: whole clip at once, no foot lock), kept for comparison.
- ``--library`` switches the vocabulary (v0, v1); ``--speaker`` the persona (None = all its speakers). A learned
  selector (M4) plugs in as another name.

Metrics (per selector, pooled over clips):
- **beat**: strong audio accents with a stroke end within 0.14 s (as ``gesture check``), and the same strokes against
  accents moved to random times (chance). Motion leads audio by 0.44 s in retrieval output (``LEAD_S``); real motion
  is on its audio's own clock.
- **beat at best lag**: the same with accents shifted by -0.5..+0.5 s; real people's strokes end ~0.2 s after.
- **diversity**: from what was picked: the share of picks repeating a pick from the previous 60 s of the session
  (clips laid end to end for the offline path) and across the whole eval; and from the output re-cut into units
  (``motion.cut_units``), each assigned to a motion word (**frozen** k-means centroids fit once on v0's shape vectors,
  ``eval_centroids_k<K>.npz``, so every library is measured with the same words): entropy of the word distribution
  (bits; higher = more varied) and distinct words per minute.
- **FD**: Fréchet distance between the shape vectors (``descriptors``) of the output's units and those of the real
  held-out units (the "FGD" idea on our descriptors; lower = more like real gesturing). ``real`` gets a split-half
  value (half the clips vs the other half): the floor to read the others against.
- **energy**: mean hand speed (m/s, both hands), vs real.
- **select ms / s**: selection time (segment + candidates + search) per second of audio (offline path); for
  ``stream``, planning ms per piece (median / max, all stages).
- **semantic hits**: not yet (V2 labels exist; needs a definition that works for real motion too).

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
    selectors: tuple[str, ...] = ("real", "stream", "stream-random")
    max_clips: int | None = None
    """Fewer clips for a quick run (taken round-robin over speakers)."""
    speaker: str | None = None
    """Persona for the retrieval selectors (None: all library speakers)."""
    clips: Path | None = None
    """Clip pack v1 folder for stitching (default clips_<version>/ next to the library if it exists, else the .pkl files)."""
    quality: bool = True
    """Drop units the quality gate rejects (``<library>_quality.npz``, ``vocab quality``) if that file exists."""
    max_side_shift: float | None = None
    """Override ``GenCfg.max_side_shift`` (0.08 m today; the V4 sweep supports 0.12)."""
    clusters: int = 128
    """Motion words for the diversity numbers: frozen k-means centroids fit once on v0's shape vectors."""
    gen: tuple[str, ...] = ()
    """Generator overrides for the retrieval selectors, ``key=value`` (``GenCfg`` fields), e.g. ``--gen w_transition=2
    idle_seg_s=4``: the V8 sweeps."""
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


def _units(cfg: EvalCfg):
    """Units of the library; with ``cfg.quality``, units the gate drops are marked like named gestures, which beat
    retrieval never picks."""
    from booster_mjlab.gesture.generate import Units
    from booster_mjlab.gesture.quality import quality_path

    units = Units(cfg.library)
    qp = quality_path(cfg.library)
    if cfg.quality and qp.exists():
        keep = np.load(qp)["keep"]
        units.named = units.named | ~keep
        print(f"[eval] quality gate: {int((~keep).sum())} of {len(keep)} units left out")
    return units


def _gen(cfg: EvalCfg, random_baseline: bool):
    from booster_mjlab.gesture.generate import GenCfg

    gen = GenCfg(reply=Path("."), library=cfg.library, speaker=cfg.speaker, seed=cfg.seed, random_baseline=random_baseline)
    if cfg.max_side_shift is not None:
        gen.max_side_shift = cfg.max_side_shift
    for kv in cfg.gen:
        key, val = kv.split("=", 1)
        if not hasattr(gen, key):
            raise SystemExit(f"--gen: GenCfg has no field {key}")
        old = getattr(gen, key)
        if isinstance(old, tuple):
            setattr(gen, key, tuple(v for v in val.split(",") if v))
        else:
            setattr(gen, key, val if isinstance(old, str) or old is None else type(old)(val == "True" if isinstance(old, bool) else val))
    return gen


class Retrieval:
    """``gesture generate``'s selection + stitch, then forward kinematics for the hand features."""

    def __init__(self, cfg: EvalCfg, random_baseline: bool):
        from booster_mjlab.gesture.generate import GenCfg, Units, _tool

        self.units = _units(cfg)
        self.gen = _gen(cfg, random_baseline)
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


def _pieces(q: Query, target_s: float = 3.0, max_s: float = 6.0, min_s: float = 0.8) -> list[tuple[int, int]]:
    """Frame ranges like the speech loop's pieces: cut between words once a piece is ``target_s`` long and the next
    word comes after a short gap (or at the first word end past ``max_s`` regardless)."""
    n = len(q.reply.feats)
    words = q.reply.words
    cuts = [0]
    for (w, a, b), (_, a2, _) in zip(words[:-1], words[1:]):
        piece = b - cuts[-1] / FPS
        if (piece >= target_s and a2 - b >= 0.15) or piece >= max_s:
            c = int(round((b + a2) / 2 * FPS))
            if min_s * FPS <= c - cuts[-1] and n - c >= min_s * FPS:
                cuts.append(c)
    return list(zip(cuts, cuts[1:] + [n]))


class StreamRun:
    """All queries as one session through ``MotionStream`` (what ``gesture live`` and the robot run)."""

    def __init__(self, cfg: EvalCfg, random_baseline: bool):
        from booster_mjlab.deploy import TrackingPolicy
        from booster_mjlab.gesture.generate import GenCfg, Units
        from booster_mjlab.gesture.stream import MotionStream, StreamCfg
        from booster_mjlab.gesture.units_file import POLICY

        self.units = _units(cfg)
        gen = _gen(cfg, random_baseline)
        self.st = MotionStream(self.units, TrackingPolicy(POLICY).joint_names, gen, StreamCfg(), seed=cfg.seed)

    def run(self, queries: list[Query], gap_s: float = 2.0) -> tuple[list[dict], dict]:
        from booster_mjlab.gesture.stream_replay import run_events, summarize

        events, spans, t = [], [], 3.0
        for qi, q in enumerate(queries):
            pieces, play0, turn = _pieces(q), t, f"q{qi}"
            text = lambda a, b: " ".join(w for w, s0, _ in q.reply.words if a / FPS <= s0 < b / FPS)  # noqa: E731
            events.append({"at": play0 - 0.8, "path": "/begin",
                           "body": {"turn": turn, "text": text(*pieces[0]), "mood": None, "tags": []}})
            prev = play0 - 0.8
            for i, (a, b) in enumerate(pieces):  # first piece just before its voice; later ones ~1 s ahead
                at = play0 - 0.2 if i == 0 else max(prev + 0.05, play0 + a / FPS - 1.0)
                prev = at
                events.append({"at": at, "path": "/piece", "play_at": play0 + a / FPS, "body": {
                    "turn": turn, "index": i, "text": text(a, b), "tags": [],
                    "pcm": q.reply.audio[int(a / FPS * 16000):int(b / FPS * 16000)],
                    "words": [{"word": w, "start": s0 - a / FPS, "end": s1 - a / FPS}
                              for w, s0, s1 in q.reply.words if a / FPS <= s0 < b / FPS]}})
            end = play0 + len(q.reply.feats) / FPS
            events.append({"at": end, "path": "/end", "body": {"turn": turn}})
            spans.append((round(play0 * FPS), len(q.reply.feats)))
            t = end + gap_s
        events.sort(key=lambda e: e["at"])
        self.spans = spans  # (first frame, frames) of each query on the session timeline (E2 videos read them)
        stats = run_events(self.st, events)
        st = self.st
        snap = st.snapshot(st.n_pub)
        g = st.g
        names = [g.rob.body(b).name for b in range(1, g.rob.nbody)]
        unit_track = snap["unit"]
        outs = []
        for f0, n in spans:
            jp = snap["joint_pos"][f0:f0 + n]
            dof = np.zeros((n, 22))
            dof[:, st.to_policy] = jp
            pos, rot = st._a["out_pos"][f0:f0 + n], st._a["out_rot"][f0:f0 + n]
            bp, bq, jq = np.zeros((n, len(names), 3)), np.zeros((n, len(names), 4)), np.zeros((n, 22))
            for k in range(n):
                g.set_pose(pos[k], rot[k], dof[k])
                bp[k], bq[k] = g.data.xpos[1:], g.data.xquat[1:]
                jq[k] = g.data.qpos[7:29]
            ut = unit_track[f0:f0 + n]
            starts = np.flatnonzero((ut >= 0) & np.r_[True, ut[1:] != ut[:-1]])
            outs.append({"motion": M.hand_features(bp, bq, names, FPS), "joints": jq, "lead": 0,
                         "units": ut[starts].astype(int).tolist(), "unit_t": ((f0 + starts) / FPS).tolist(),
                         "unit_f": starts[1:].tolist()})
        # Every pick of the session (idle included), with its time: for repeats within 60 s.
        allstarts = np.flatnonzero((unit_track >= 0) & np.r_[True, unit_track[1:] != unit_track[:-1]])
        picks = unit_track[allstarts].astype(int)
        nxt = self.units.next
        cont = [bool(0 <= a < len(nxt) and nxt[a] == b) for a, b in zip(picks[:-1], picks[1:])]
        session = {"picks": picks.tolist(), "pick_t": (allstarts / FPS).tolist(),
                   "continued": float(np.mean(cont)) if cont else 0.0,
                   "planner": summarize(stats), "session_min": st.n_pub / FPS / 60}
        return outs, session


def _repeat_share(units: list[int], times: list[float], window_s: float = 60.0) -> float:
    last: dict[int, float] = {}
    rep = 0
    for u, t in zip(units, times):
        if u in last and t - last[u] < window_s:
            rep += 1
        last[u] = t
    return rep / max(len(units), 1)


def _centroids(k: int, seed: int) -> np.ndarray:
    """Frozen motion words for the diversity numbers: k-means on v0's shape vectors, fit once and saved."""
    from scipy.cluster.vq import kmeans2

    path = GESTURE_DATA / f"eval_centroids_k{k}.npz"
    if path.exists():
        return np.load(path)["centroids"]
    z = np.load(GESTURE_DATA / "library_v0_descriptors.npz")["shape_z"].astype(np.float64)
    cent, _ = kmeans2(z, k, seed=seed, minit="++")
    np.savez(path, centroids=cent, source="library_v0_descriptors.npz", seed=seed)
    return cent


# ------------------------------------------------------------------------------------------------ metrics


def frechet(a: np.ndarray, b: np.ndarray) -> float:
    """Fréchet distance between Gaussians fitted to two sets of vectors."""
    mu1, mu2 = a.mean(0), b.mean(0)
    s1, s2 = np.cov(a, rowvar=False), np.cov(b, rowvar=False)
    covmean = np.real(linalg.sqrtm(s1 @ s2))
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
            **_seam_speed(speed, out.get("unit_f")),
            "words": words.tolist(), "shape_z": sz, "lib_units": out.get("units"), "unit_t": out.get("unit_t"),
            "select_s": out.get("select_s")}


SEAM_FRAMES = 12  # a frame within this many frames (0.24 s) of a join between units counts as "near a join"


def _seam_speed(speed: np.ndarray, joins: list[int] | None) -> dict:
    """Hand speed near joins between placed units vs inside units (stream selectors). Units are cut where the hands
    pause, so in real motion these moments are the slowest; a fast join is the crossfade swinging between poses."""
    if not joins:
        return {}
    f = np.arange(len(speed))
    near = np.min(np.abs(f[:, None] - np.asarray(joins)[None, :]), axis=1) <= SEAM_FRAMES
    return {"seam_frames": int(near.sum()), "seam_speed_sum": float(speed[near].sum()),
            "inner_frames": int((~near).sum()), "inner_speed_sum": float(speed[~near].sum()), "joins": len(joins)}


def summarize(rows: list[dict], real_z: np.ndarray | None) -> dict:
    secs = sum(r["seconds"] for r in rows)
    acc = sum(r["accents"] for r in rows)
    Z = np.concatenate([r["shape_z"] for r in rows])
    s = {"clips": len(rows), "minutes": secs / 60, "accents": acc,
         "beat_hit": sum(r["hits"] for r in rows) / max(acc, 1),
         "beat_chance": sum(r["chance"] * r["accents"] for r in rows) / max(acc, 1),
         "beat_best_lag_s": 0.0, "beat_hit_best": 0.0,
         "words_per_min": float(np.mean([len(set(r["words"])) / (r["seconds"] / 60) for r in rows])),
         "units_per_min": sum(r["units_cut"] for r in rows) / (secs / 60),
         "hand_speed": float(np.mean([r["hand_speed"] for r in rows]))}
    by_lag = np.sum([r["hits_by_lag"] for r in rows], axis=0) / max(acc, 1)
    s["beat_best_lag_s"], s["beat_hit_best"] = float(np.arange(-25, 26, 2)[np.argmax(by_lag)] / FPS), float(by_lag.max())
    if real_z is not None:
        s["fd_vs_real"] = frechet(Z, real_z)
    w = np.concatenate([r["words"] for r in rows])
    pw = np.bincount(w) / len(w)
    s["word_entropy_bits"] = float(-(pw[pw > 0] * np.log2(pw[pw > 0])).sum())
    lib = [u for r in rows for u in (r["lib_units"] or [])]
    if lib:
        s["unit_reuse"] = 1 - len(set(lib)) / len(lib)  # share of picks that repeat an earlier pick
        if rows[0].get("unit_t") is None:  # offline path: clips laid end to end
            t, times = 0.0, []
            for r in rows:
                n = len(r["lib_units"])
                times += list(t + np.arange(n) * r["seconds"] / max(n, 1))
                t += r["seconds"]
            s["repeat_60s"] = _repeat_share(lib, times)
        if rows[0].get("select_s") is not None:
            s["select_ms_per_s"] = 1000 * sum(r["select_s"] for r in rows) / secs
    if "seam_frames" in rows[0]:
        sf, inner = sum(r.get("seam_frames", 0) for r in rows), sum(r.get("inner_frames", 0) for r in rows)
        s["seam_speed"] = sum(r.get("seam_speed_sum", 0) for r in rows) / max(sf, 1)
        s["inner_speed"] = sum(r.get("inner_speed_sum", 0) for r in rows) / max(inner, 1)
        s["joins_per_min"] = sum(r.get("joins", 0) for r in rows) / (secs / 60)
    return s


def evaluate(cfg: EvalCfg) -> Path:
    from booster_mjlab.gesture.units_file import use_clip_pack

    t0 = time.time()
    clips = cfg.clips or cfg.library.with_name("clips_" + cfg.library.stem.replace("library_", ""))
    if clips.exists():
        use_clip_pack(clips)
    norm = D.Normalizer.from_dict(np.load(GESTURE_DATA / "library_v0_descriptors.npz"))  # frozen scaling
    centroids = _centroids(cfg.clusters, cfg.seed)
    queries, skipped = load_queries(cfg)
    spk = sorted({q.speaker for q in queries})
    print(f"[eval] {len(queries)} clips ({sum(len(q.reply.feats) for q in queries) / FPS / 60:.1f} min) of {spk} from "
          f"{cfg.set}; skipped {skipped} ({time.time() - t0:.0f} s)")
    rng = np.random.default_rng(cfg.seed)
    rows: dict[str, list[dict]] = {}
    sessions: dict[str, dict] = {}
    for sel in cfg.selectors:
        t1 = time.time()
        if sel == "real":
            outs = [{"motion": q.real_motion, "joints": q.real_joints, "lead": 0} for q in queries]
        elif sel in ("v0", "random"):
            run = Retrieval(cfg, random_baseline=sel == "random")
            outs = [run(q) for q in queries]
        elif sel in ("stream", "stream-random"):
            outs, sessions[sel] = StreamRun(cfg, random_baseline=sel == "stream-random").run(queries)
        else:
            raise SystemExit(f"unknown selector {sel}")
        rows[sel] = [clip_metrics(q, o, norm, centroids, rng) for q, o in zip(queries, outs)]
        print(f"[eval] {sel}: {time.time() - t1:.0f} s")
    real_z = np.concatenate([r["shape_z"] for r in rows["real"]]) if "real" in rows else None
    summary = {}
    for sel, R in rows.items():
        summary[sel] = summarize(R, real_z if sel != "real" else None)
        if sel in sessions:
            ss = sessions[sel]
            summary[sel]["repeat_60s"] = _repeat_share(ss["picks"], ss["pick_t"])
            summary[sel]["session_unit_reuse"] = 1 - len(set(ss["picks"])) / max(len(ss["picks"]), 1)
            summary[sel]["piece_ms"] = ss["planner"].get("piece", {})
            summary[sel]["continued"] = ss.get("continued", 0.0)
    if "real" in rows:  # split half: odd vs even clips, the floor for FD
        R = rows["real"]
        summary["real"]["fd_vs_real"] = frechet(np.concatenate([r["shape_z"] for r in R[0::2]]),
                                                np.concatenate([r["shape_z"] for r in R[1::2]]))
    nan = float("nan")
    print(f"\n{'selector':14} {'clips':>5} {'min':>5} {'beat hit':>8} {'chance':>6} {'best (lag s)':>13} {'FD':>6} "
          f"{'hands m/s':>9} {'word bits':>9} {'units/min':>9} {'rep 60s':>7} {'reuse':>6}")
    for sel, s in summary.items():
        print(f"{sel:14} {s['clips']:5} {s['minutes']:5.1f} {100 * s['beat_hit']:7.0f}% {100 * s['beat_chance']:5.0f}% "
              f"{100 * s['beat_hit_best']:6.0f}% ({s['beat_best_lag_s']:+.2f}) {s.get('fd_vs_real', nan):6.2f} "
              f"{s['hand_speed']:9.2f} {s['word_entropy_bits']:9.2f} {s['units_per_min']:9.1f} "
              f"{100 * s.get('repeat_60s', nan):6.0f}% {100 * s.get('unit_reuse', nan):5.0f}%")
    for sel, s in summary.items():
        if "piece_ms" in s:
            print(f"{sel}: planning per piece {s['piece_ms'].get('median_ms', nan):.0f} ms median, "
                  f"{s['piece_ms'].get('max_ms', nan):.0f} max; session unit reuse {100 * s['session_unit_reuse']:.0f}%; "
                  f"hands near joins {s.get('seam_speed', nan):.2f} m/s, inside units {s.get('inner_speed', nan):.2f}, "
                  f"{s.get('joins_per_min', nan):.0f} joins / min, {100 * s.get('continued', nan):.0f}% real continuations")
    print("(real FD = split half: the floor. beat chance = same strokes vs random accent times. word bits: entropy of the "
          "output's motion words, frozen v0 centroids. rep 60s: picks repeating a pick of the last 60 s.)")
    cfg.out.mkdir(parents=True, exist_ok=True)
    name = cfg.name or f"{time.strftime('%Y-%m-%d_%H-%M')}_{cfg.set}_{cfg.library.stem}"
    path = cfg.out / f"{name}.json"
    per_clip = {sel: [{k: v for k, v in r.items() if k != "shape_z"} for r in R] for sel, R in rows.items()}
    path.write_text(json.dumps({"cfg": {k: str(v) for k, v in vars(cfg).items()}, "skipped": skipped,
                                "summary": summary, "clips": per_clip}, indent=1))
    print(f"[eval] {path} ({time.time() - t0:.0f} s)")
    return path
