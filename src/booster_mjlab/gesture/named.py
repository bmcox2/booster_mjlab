"""Named gestures: find them in the library, review them, pick the variants the robot uses
(notes/plans/context_gesture_plan.md step C3).

    uv run gesture mine                      # candidates per tag + review videos + provisional picks
    uv run gesture named-pick --tag point:me --ids 3 7 12    # your picks from the review video

**Mining.** BEAT2's semantic annotations (``sem/``) say where each speaker made a pointing, iconic or
metaphoric gesture and on which word. A tag's candidates are the annotated gestures on its trigger
words (``RULES``), inside a library clip, then ranked by a motion check measured on the K1's own
retargeted motion (hands in the trunk frame: x forward, y left, z up; shoulders at z = 0.18 m):

- ``point:me``: a hand comes in close to the chest centre;
- ``point:you``: a hand reaches far forward at chest height;
- ``big``: both hands far apart.

The stroke (where the meaning lands) is the frame where that measure peaks; the window runs from
the calmest moment 0.3-1.0 s before it to the calmest 0.3-1.2 s after it (preparation -> stroke ->
retraction). ``wave`` comes from the AMASS clips tracked in October (``~/robotics/data/k1_motions``):
relabelled to 30 fps (they are 29.93) and cut where the waving hand is up.

Output: ``logs/gesture/named/<tag>.mp4`` (a grid of the top candidates, numbered, kinematic: no
physics), ``candidates.json``, and ``named_gestures.json`` next to this file (what
``stream.MotionStream`` loads) with the ``pick`` best per tag until you choose.
"""

from __future__ import annotations

import json
import pickle
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.context import DATA, NAMED_FILE, load_sem

FPS = 50.0
RULES = {
    "point:me": ({"deictic"}, {"i", "me", "my", "myself", "mine", "i'm", "i've", "i'll", "i'd"}),
    "point:you": ({"deictic"}, {"you", "your", "yours", "yourself", "you're", "you've", "you'll", "u"}),
    "big": ({"iconic", "metaphoric"}, {"big", "bigger", "biggest", "huge", "large", "giant", "enormous", "massive",
                                       "whole", "everything", "everyone", "everybody", "all", "lot", "world",
                                       "wide", "everywhere", "tons", "so many", "a lot", "a lot of"}),
}
CHEST = np.array([0.10, 0.0, 0.10])  # trunk frame (m): in front of the K1's chest, below the shoulders
WAVES = ("wave_000508", "wave_001104", "wave_000113")
NAMED_DIR = DATA / "gesture/named"


@dataclass
class MineCfg:
    library: Path = DATA / "gesture/library_v0.npz"
    tags: tuple[str, ...] = ("point:me", "point:you", "big", "wave", "arms_up")
    """``wave`` also makes ``wave:long`` (the full AMASS waves; ``wave`` = the short ones cut from them)."""
    top: int = 20
    """Candidates per tag in the review video."""
    pick: int = 3
    """Provisional variants per tag written to named_gestures.json (best first, different takes)."""
    out_dir: Path = Path("logs/gesture/named")
    render: bool = True
    write: bool = True
    """Write the provisional picks to named_gestures.json (keeps tags you already picked by hand)."""
    max_side_shift: float = 0.08
    max_joint_speed: float = 7.0
    """rad/s, head and arm joints: faster candidates are skipped. A few library moments spike above 10 rad/s
    (retargeting, see log 'arm-joint speed'); the tracker survives them, but a showcase gesture shouldn't."""
    speakers: tuple[str, ...] = ()
    """Only these library speakers (default: all)."""


def _window(speed: np.ndarray, stroke: int, n: int) -> tuple[int, int]:
    lo = max(0, stroke - round(1.0 * FPS))
    hi = max(lo + 1, stroke - round(0.3 * FPS))
    a = lo + int(np.argmin(speed[lo:hi])) if hi > lo else 0
    lo2 = min(n - 1, stroke + round(0.3 * FPS))
    hi2 = min(n, stroke + round(1.2 * FPS))
    b = (lo2 + int(np.argmin(speed[lo2:hi2])) + 1) if hi2 > lo2 else n
    return a, max(b, stroke + 5)


def _measure(tag: str, hands: np.ndarray) -> np.ndarray:
    """Per frame: how strongly the hands show ``tag`` (higher = clearer)."""
    l, r = hands[:, 0:3], hands[:, 3:6]
    if tag == "point:me":
        return -np.minimum(np.linalg.norm(l - CHEST, axis=1), np.linalg.norm(r - CHEST, axis=1))
    if tag == "point:you":
        def fwd(h):
            return h[:, 0] + 0.5 * np.clip(h[:, 2], -0.1, 0.2) - 0.5 * np.abs(h[:, 1]) * (np.abs(h[:, 1]) > 0.25)
        return np.maximum(fwd(l), fwd(r))
    if tag == "big":
        return (l[:, 1] - r[:, 1]) + 0.3 * np.clip(np.minimum(l[:, 2], r[:, 2]), -0.2, 0.15)
    if tag == "arms_up":  # the lower of the two hands, as high as possible
        return np.minimum(l[:, 2], r[:, 2])
    raise KeyError(tag)


def mine_motion(cfg: MineCfg, tag: str = "arms_up", threshold: float = 0.28, min_s: float = 0.25) -> list[dict]:
    """Candidates found by motion alone (no trigger word in BEAT for a commanded pose): stretches of at
    least ``min_s`` where ``_measure(tag)`` stays above ``threshold``; the stroke is its peak."""
    L = np.load(cfg.library)
    names, takes, spk = L["clip_name"], L["clip_take"], L["clip_speaker"]
    off, ln = L["clip_offset"].astype(int), L["clip_length"].astype(int)
    mf = list(L["motion_features"])
    motion = L["motion"].astype(np.float64)
    hands_all = motion[:, [mf.index(k) for k in ("lx", "ly", "lz", "rx", "ry", "rz")]]
    speed_all = motion[:, mf.index("speed")]
    side_all = np.abs(L["trunk_over_feet"][:, 1]).astype(np.float64)
    upper = L["joint_pos"][:, :10].astype(np.float64)
    out = []
    for ci in range(len(names)):
        if cfg.speakers and spk[ci] not in cfg.speakers:
            continue
        o, n = off[ci], ln[ci]
        m = _measure(tag, hands_all[o:o + n])
        on = np.concatenate([[0], (m > threshold).astype(int), [0]])
        d = np.diff(on)
        for ra, rb in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
            if rb - ra < round(min_s * FPS) or ra < round(0.5 * FPS) or rb > n - round(0.5 * FPS):
                continue
            stroke = ra + int(np.argmax(m[ra:rb]))
            a, b = _window(speed_all[o:o + n], stroke, n)
            b = max(b, rb + 5)  # keep the whole hold up, then the way down
            b = min(n, b + int(np.argmin(speed_all[o + b:o + min(n, b + round(1.0 * FPS))])) if b < n else n)
            if side_all[o + a:o + b].max() > cfg.max_side_shift:
                continue
            jspeed = float((np.abs(np.diff(upper[o + a:o + b], axis=0)) * FPS).max())
            if jspeed > cfg.max_joint_speed:
                continue
            out.append({"clip": str(names[ci]), "a": int(a), "b": int(b), "stroke": int(stroke - a),
                        "score": float(m[stroke]), "word": "(motion)", "label": f"held {(rb - ra) / FPS:.1f} s",
                        "speaker": str(spk[ci]), "take": str(takes[ci]), "source": str(L["clip_source"][ci]),
                        "max_joint_speed": round(jspeed, 2)})
    out.sort(key=lambda c: -c["score"])
    return out


def mine_library(cfg: MineCfg) -> dict[str, list[dict]]:
    L = np.load(cfg.library)
    names, takes, spk = L["clip_name"], L["clip_take"], L["clip_speaker"]
    off, ln, start = L["clip_offset"].astype(int), L["clip_length"].astype(int), L["clip_start_s"].astype(float)
    mf = list(L["motion_features"])
    motion = L["motion"].astype(np.float64)
    hands_all = motion[:, [mf.index(k) for k in ("lx", "ly", "lz", "rx", "ry", "rz")]]
    speed_all = motion[:, mf.index("speed")]
    side_all = np.abs(L["trunk_over_feet"][:, 1]).astype(np.float64)
    upper = L["joint_pos"][:, :10].astype(np.float64)  # head 2 + arms 8 (K1 order)
    by_take: dict[str, list[int]] = {}
    for i, t in enumerate(takes):
        if not cfg.speakers or spk[i] in cfg.speakers:
            by_take.setdefault(str(t), []).append(i)
    out: dict[str, list[dict]] = {t: [] for t in cfg.tags if t in RULES}
    for take, clips in by_take.items():
        rows = load_sem(take)
        for row in rows:
            words = set(row["word"].replace(",", " ").split()) | {row["word"]}
            for tag in out:
                kinds, trig = RULES[tag]
                if row["kind"] not in kinds or not (words & trig):
                    continue
                for ci in clips:
                    s0 = start[ci]
                    a_s, b_s = row["start"] - s0, row["end"] - s0
                    if a_s < 0.5 or b_s > ln[ci] / FPS - 0.5:  # the gesture and some context must be in the clip
                        continue
                    o, n = off[ci], ln[ci]
                    hands, speed = hands_all[o:o + n], speed_all[o:o + n]
                    fa, fb = int(a_s * FPS), max(int(b_s * FPS), int(a_s * FPS) + 5)
                    m = _measure(tag, hands)
                    stroke = fa + int(np.argmax(m[fa:fb]))
                    a, b = _window(speed, stroke, n)
                    if side_all[o + a:o + b].max() > cfg.max_side_shift:
                        continue
                    jspeed = float((np.abs(np.diff(upper[o + a:o + b], axis=0)) * FPS).max())
                    if jspeed > cfg.max_joint_speed:
                        continue
                    out[tag].append({"clip": str(names[ci]), "a": int(a), "b": int(b), "stroke": int(stroke - a),
                                     "score": float(m[stroke]), "word": row["word"], "label": row["label"],
                                     "speaker": str(spk[ci]), "take": take, "source": str(L["clip_source"][ci]),
                                     "max_joint_speed": round(jspeed, 2)})
    for tag in out:
        out[tag].sort(key=lambda c: -c["score"])
    return out


def wave_variants() -> list[dict]:
    """The AMASS waves as named units: 30 fps copies, cut to where the waving hand is up."""
    from booster_mjlab.gesture.generate import Units

    NAMED_DIR.mkdir(parents=True, exist_ok=True)
    res = []
    for name in WAVES:
        src = DATA / "k1_motions" / f"{name}_grounded.pkl"
        if not src.exists():
            continue
        with open(src, "rb") as f:
            d = pickle.load(f)
        d = {**d, "fps": 30}
        dst = NAMED_DIR / f"{name}.pkl"
        with open(dst, "wb") as f:
            pickle.dump(d, f)
        jp, hands, speed, tw, side = Units._measure_pkl(_Measurer(), str(dst))
        z = np.stack([hands[:, 2], hands[:, 5]], 1)
        h = int(np.argmax(z.max(0)))  # the waving hand
        up = z[:, h] >= z[:, h].min() + 0.6 * (z[:, h].max() - z[:, h].min())
        idx = np.flatnonzero(up)
        stroke = int(idx[0])
        a = max(0, stroke - round(0.8 * FPS))
        b = min(len(z), int(idx[-1]) + round(0.8 * FPS))
        jspeed = float((np.abs(np.diff(jp[a:b, :10], axis=0)) * FPS).max())
        res.append({"pkl": str(dst).replace(str(Path.home()), "~"), "a": a, "b": b, "stroke": stroke - a,
                    "max_joint_speed": round(jspeed, 2),
                    "score": float(z[:, h].max()), "word": "(AMASS)", "label": name, "speaker": "amass",
                    "side": "left" if h == 0 else "right", "source": str(dst)})
    return res


def short_waves(long: list[dict]) -> list[dict]:
    """A quick greeting wave from each long one: the rise and the first swing out, then (crossfaded, the
    arm in the same place) the clip's last swing out and the way down. ~2 s instead of 3-4: a "hi" in
    passing isn't a long wave (Boston's live test, 2026-11-14)."""
    from scipy.signal import find_peaks

    from booster_mjlab.gesture.generate import PKL_FPS, Units, _load_pkl, _sample, _slerp

    res = []
    for v in long:
        src = str(Path(v["pkl"]).expanduser())
        jp, hands, speed, tw, side = Units._measure_pkl(_Measurer(), src)
        h = 0 if v.get("side") == "left" else 1
        hy = hands[:, 1 + 3 * h]
        pk, _ = find_peaks(hy if np.median(hy) > 0 else -hy, distance=8, prominence=0.02)
        pk = pk[(pk > v["a"] + v["stroke"]) & (pk < v["b"])]
        if len(pk) < 2:
            continue
        clip = _load_pkl(src, {})
        dt = 1 / PKL_FPS
        t_a, t_cut, t_res, t_b = v["a"] / FPS, pk[0] / FPS, pk[-1] / FPS, v["b"] / FPS
        A = _sample(clip, np.arange(t_a, t_cut, dt))
        B = _sample(clip, np.arange(t_res, t_b, dt))
        k = 5  # crossfade frames (1/6 s): from "carry on after the first swing" into "the last swing"
        C = _sample(clip, t_cut + np.arange(k) * dt)
        w = ((np.arange(k) + 1) / (k + 1))[:, None]
        B[0][:k] = (1 - w) * C[0] + w * B[0][:k]
        B[2][:k] = (1 - w) * C[2] + w * B[2][:k]
        B[1][:k] = _slerp(C[1], B[1][:k], w[:, 0])
        d = {"fps": PKL_FPS, "root_pos": np.concatenate([A[0], B[0]]), "root_rot": np.concatenate([A[1], B[1]]),
             "dof_pos": np.concatenate([A[2], B[2]]), "local_body_pos": None, "link_body_list": None}
        dst = NAMED_DIR / f"{Path(src).stem}_short.pkl"
        with open(dst, "wb") as f:
            pickle.dump(d, f)
        n50 = int(len(d["dof_pos"]) / PKL_FPS * FPS)
        res.append({**v, "pkl": str(dst).replace(str(Path.home()), "~"), "source": str(dst), "a": 0, "b": n50,
                    "stroke": int(round((t_cut - t_a) * FPS)), "label": f"{v['label']} short"})
    return res


class _Measurer:
    """Minimal stand-in so ``Units._measure_pkl`` can run without loading the library."""

    _grounder = None


# ------------------------------------------------------------------------------------------- review video


def _render(tag: str, cands: list[dict], out: Path, tile: int = 240, cols: int = 5) -> Path:
    """Grid video of candidates, numbered as in candidates.json, kinematic (no physics)."""
    import mujoco
    from PIL import Image, ImageDraw

    from booster_mjlab.gesture.generate import _load_pkl, _sample, _tool, _yaw

    gc = _tool("ground_clip")
    g = gc.Grounder(gc.DEFAULT_GMR_XML, gc.DEFAULT_ROBOT_XML)
    renderer = mujoco.Renderer(g.rob, tile, tile)
    cam = mujoco.MjvCamera()
    cam.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam.distance, cam.elevation = 1.6, -8.0
    cache: dict = {}
    clips = []
    for c in cands:
        clip = _load_pkl(str(Path(c["source"]).expanduser()), cache)
        t = np.arange(c["a"], c["b"]) / FPS
        clips.append((_sample(clip, t), c["stroke"]))
    n = max(len(p[0]) for p, _ in clips) + 10
    rows = (len(clips) + cols - 1) // cols
    W, H = cols * tile, rows * tile
    path = out / f"{tag.replace(':', '_')}.mp4"
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(int(FPS / 2)), "-i", "-", "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE)
    for f in range(0, n, 2):  # 25 fps output: half the frames, real time
        canvas = Image.new("RGB", (W, H))
        for k, ((pos, rot, dof), stroke) in enumerate(clips):
            i = min(f, len(pos) - 1)
            g.set_pose(pos[i], rot[i], dof[i])
            cam.lookat[:] = g.data.xpos[1] + np.array([0, 0, -0.05])
            cam.azimuth = np.degrees(_yaw(rot[0])) + 160.0
            renderer.update_scene(g.data, cam)
            img = Image.fromarray(renderer.render())
            dr = ImageDraw.Draw(img)
            near = abs(i - stroke) <= 4
            dr.text((6, 4), f"{k}" + ("  STROKE" if near else ""), fill=(255, 60, 60) if near else (255, 255, 255))
            canvas.paste(img, ((k % cols) * tile, (k // cols) * tile))
        ff.stdin.write(canvas.tobytes())
    ff.stdin.close()
    ff.wait()
    renderer.close()
    return path


def _diverse(cands: list[dict], k: int) -> list[dict]:
    """Best ``k`` with different takes (variety: a viewer notices the same gesture twice)."""
    out, seen = [], set()
    for c in cands:
        if c.get("take") in seen and c.get("take"):
            continue
        out.append(c)
        seen.add(c.get("take"))
        if len(out) == k:
            break
    return out


def _variant(c: dict) -> dict:
    keys = ("pkl", "a", "b", "stroke", "side") if "pkl" in c else ("clip", "a", "b", "stroke")
    return {k: c[k] for k in keys if k in c} | {"note": f"{c.get('speaker')} '{c.get('word')}' ({c.get('label')})"}


def mine(cfg: MineCfg) -> Path:
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    found = mine_library(cfg)
    if "wave" in cfg.tags:
        found["wave:long"] = wave_variants()
        found["wave"] = short_waves(found["wave:long"])
    if "arms_up" in cfg.tags:
        found["arms_up"] = mine_motion(cfg, "arms_up")
    top = {t: c[: cfg.top] for t, c in found.items()}
    (cfg.out_dir / "candidates.json").write_text(json.dumps(top, indent=1))
    for t, c in found.items():
        print(f"[mine] {t}: {len(c)} candidates" + (f", best score {c[0]['score']:.3f} ('{c[0]['word']}', {c[0]['speaker']})" if c else ""))
    if cfg.render:
        for t, c in top.items():
            if c:
                print(f"[mine] {t}: review video {_render(t, c, cfg.out_dir)}")
    if cfg.write:
        cur = json.loads(NAMED_FILE.read_text()) if NAMED_FILE.exists() else {}
        gestures = cur.get("gestures", {})
        picked = cur.get("picked_by_hand", [])
        for t, c in top.items():
            if t not in picked and c:
                gestures[t] = [_variant(x) for x in _diverse(c, cfg.pick)]
        NAMED_FILE.write_text(json.dumps({
            "about": "Named gestures for context tags (notes/plans/context_gesture_plan.md). Written by `uv run gesture mine` "
                     "(provisional: best-scoring per tag) and `uv run gesture named-pick` (chosen by eye). Frames are 50 fps "
                     "in the library clip (or the external GMR clip, pkl); stroke counts from a.",
            "picked_by_hand": picked, "gestures": gestures}, indent=1))
        print(f"[mine] wrote {NAMED_FILE} ({ {t: len(v) for t, v in gestures.items()} }; picked by hand: {picked})")
    return cfg.out_dir


@dataclass
class PickCfg:
    tag: str
    ids: tuple[int, ...] = field(default_factory=tuple)
    """Numbers shown in the review video (``logs/gesture/named/<tag>.mp4``)."""
    candidates: Path = Path("logs/gesture/named/candidates.json")


def named_pick(cfg: PickCfg) -> None:
    cands = json.loads(cfg.candidates.read_text())[cfg.tag]
    cur = json.loads(NAMED_FILE.read_text())
    cur["gestures"][cfg.tag] = [_variant(cands[i]) for i in cfg.ids]
    cur["picked_by_hand"] = sorted(set(cur.get("picked_by_hand", [])) | {cfg.tag})
    NAMED_FILE.write_text(json.dumps(cur, indent=1))
    print(f"[named-pick] {cfg.tag}: {list(cfg.ids)} -> {NAMED_FILE}")
