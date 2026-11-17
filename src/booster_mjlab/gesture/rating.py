"""E2: videos for the gesture rating page (motion-vocabulary plan, E2 / gate 1).

``uv run vocab rating-clips [--versions v0 v0_smooth v1_persona] [--out logs/gesture/rating/<round>]`` picks held-out
clips from ``heldout-test`` (V8 was tuned on ``heldout-val``; the plan keeps test for the gates), two per speaker from
different takes, and renders each under ``real`` plus the chosen versions (``PRESETS``) with the speaker's real voice:

- ``real``: the held-out speaker's own motion, retargeted to the K1 (the reference people compare against);
- ``v0``: what the robot runs today (library v0, persona 9_miranda, default ``GenCfg``);
- ``v1_calm``: library v1, all 19 speakers, quality gate, ``activity_bias=-0.6 w_transition=2`` (round 1);
- ``v1_cont``: ``v1_calm`` + ``continuations`` (bonus 1, 30% stretch) (round 1);
- ``v0_smooth``: v0 + smoother joins (``w_transition=2`` + continuations, no ``activity_bias``) (round 2);
- ``v0_lp``: ``v0_smooth`` with the source clips' head / arm joints low-passed at 6 Hz (hand-jitter test);
- ``v1_persona``: library v1, only speakers who stand and move like Miranda (``PERSONA``), gate, smoother joins
  (round 2).

One folder per round (``--out``), so earlier rounds' videos, keys and ratings stay as they were.

The generated versions go through ``MotionStream`` (the robot's path) as one session, as ``vocab eval`` does. Videos are
kinematic renders of the reference (what the tracker is asked to follow), the same camera for every version of a
clip, trimmed at the first word end after ``clip_s``.

Output (``out``): ``videos/<clip>_<code>.mp4``, ``manifest.json`` (what the page loads: clips, transcripts, video
paths, by opaque version codes), ``key.json`` (code -> version; not published, used to analyse the ratings) and
``poses.npz`` (``<version>/<clip id>``: the rendered frames as MuJoCo qpos at 50 fps, what ``vocab rating-metrics``
measures). ``--no-render`` writes only ``poses.npz`` (codes and videos of an existing round are left alone).
"""

from __future__ import annotations

import json
import secrets
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.generate import FPS

DATA = Path.home() / "robotics/data"
V1 = DATA / "gesture/library_v1.npz"
V0 = DATA / "gesture/library_v0.npz"
CALM = ("activity_bias=-0.6", "w_transition=2")
CONT = ("continuations=True", "w_continue=1.0", "continue_stretch=0.30")
SMOOTH = ("w_transition=2",) + CONT
PERSONA: tuple[str, ...] = ("3_solomon", "9_miranda", "23_hailing")
"""Speakers of the ``v1_persona`` version, from ``vocab persona`` (2026-11-17): a stance as steady as Miranda's and
hands not parked in front; 5.7 h of the gated library's 18.5."""
PRESETS = {
    "v0": {"library": V0, "speaker": "9_miranda", "quality": False, "gen": ()},
    "v1_calm": {"library": V1, "speaker": None, "quality": True, "gen": CALM},
    "v1_cont": {"library": V1, "speaker": None, "quality": True, "gen": CALM + CONT},
    "v0_smooth": {"library": V0, "speaker": "9_miranda", "quality": False, "gen": SMOOTH},
    "v1_persona": {"library": V1, "speaker": None, "quality": True, "gen": SMOOTH + ("speakers=" + ",".join(PERSONA),)},
    "v1_smooth": {"library": V1, "speaker": None, "quality": True, "gen": SMOOTH},
    # v0_smooth on a clip pack whose head / arm joints are low-passed at 6 Hz (tools/clip_pack_lowpass.py): jitter test.
    "v0_lp": {"library": V0, "speaker": "9_miranda", "quality": False, "gen": SMOOTH, "clips": DATA / "gesture/clips_v0_lp6"},
}


@dataclass
class RatingClipsCfg:
    set: str = "heldout-test"
    per_speaker: int = 2
    skip: int = 0
    """Skip each speaker's first ``skip`` picks (round 1 used picks 1-2; ``--skip 2`` gives new clips from other
    takes)."""
    clip_s: float = 12.0
    """Target length: each video ends at the first word end after this (or the clip's end)."""
    min_s: float = 9.0
    tile: int = 400
    out: Path = Path("logs/gesture/rating/e2")
    """One folder per round (round 1 = ``e2``)."""
    versions: tuple[str, ...] = ("v0", "v1_calm", "v1_cont")
    """Generated versions (``PRESETS``); ``real`` is always added. The default is round 1's set."""
    render: bool = True
    """Off: only ``poses.npz`` (for ``vocab rating-metrics``); videos, manifest and key are not touched."""
    seed: int = 0


def _pick(queries, per_speaker: int, min_s: float, skip: int = 0) -> list:
    """``per_speaker`` clips per speaker, from different takes, long enough, with the most words (after the first
    ``skip`` such clips)."""
    by: dict[str, list] = {}
    for q in queries:
        if len(q.reply.feats) / FPS < min_s:
            continue
        by.setdefault(q.speaker, []).append(q)
    out = []
    for spk in sorted(by):
        seen = set()
        for q in sorted(by[spk], key=lambda q: -len(q.reply.words)):
            if q.take in seen:
                continue
            seen.add(q.take)
            if len(seen) > skip:
                out.append(q)
            if len(seen) == skip + per_speaker:
                break
    return out


def _cut(q, clip_s: float) -> int:
    """Frames to keep: up to the first word end after ``clip_s`` (+0.3 s), or the whole clip."""
    n = len(q.reply.feats)
    ends = [e for _, _, e in q.reply.words if e >= clip_s]
    return min(n, int(round((ends[0] + 0.3) * FPS))) if ends else n


def _qpos_real(z, start: int, n: int) -> np.ndarray:
    q = np.zeros((n, 29))
    q[:, 0:3] = z["body_pos_w"][start:start + n, 0]
    q[:, 3:7] = z["body_quat_w"][start:start + n, 0]
    q[:, 7:29] = z["joint_pos"][start:start + n]
    return q


def _qpos_stream(run, f0: int, n: int) -> np.ndarray:
    st, g = run.st, run.st.g
    snap = st.snapshot(st.n_pub)
    jp = snap["joint_pos"][f0:f0 + n]
    dof = np.zeros((n, 22))
    dof[:, st.to_policy] = jp
    pos, rot = st._a["out_pos"][f0:f0 + n], st._a["out_rot"][f0:f0 + n]
    out = np.zeros((n, 29))
    for k in range(n):
        g.set_pose(pos[k], rot[k], dof[k])
        out[k] = g.data.qpos[:29]
    return out


def _render(qpos: np.ndarray, audio: np.ndarray, path: Path, tile: int, g, renderer) -> None:
    """Kinematic render at 25 fps, fixed camera in front of the robot (from its average trunk position and first
    heading), with the voice (16 kHz, loudness-normalized) as AAC."""
    import mujoco
    from scipy.io import wavfile

    cam = mujoco.MjvCamera()
    cam.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam.distance, cam.elevation = 1.75, -5.0
    w, x, y, zq = qpos[0, 3:7]
    heading = np.arctan2(2 * (w * zq + x * y), 1 - 2 * (y * y + zq * zq))
    cam.azimuth = np.degrees(heading) + 180.0 - 15.0  # front, slightly to the robot's left
    cam.lookat[:] = qpos[:, 0:3].mean(0) + np.array([0, 0, -0.04])
    d = g.data
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        a = np.asarray(audio, np.float64)
        rms = np.sqrt(np.mean(a ** 2)) + 1e-9
        a = np.clip(a * (0.1 / rms), -0.98, 0.98)  # ~-20 dBFS
        wavfile.write(wav, 16000, (a * 32767).astype(np.int16))
        ff = subprocess.Popen(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{tile}x{tile}",
             "-r", str(int(FPS / 2)), "-i", "-", "-i", str(wav), "-c:v", "libx264", "-preset", "slow", "-crf", "27",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-shortest", "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE)
        for k in range(0, len(qpos), 2):
            d.qpos[:] = g.rob.qpos0
            d.qpos[:29] = qpos[k]
            mujoco.mj_kinematics(g.rob, d)
            renderer.update_scene(d, cam)
            ff.stdin.write(renderer.render().tobytes())
        ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError(f"ffmpeg failed for {path}")


def build_poses(cfg: RatingClipsCfg) -> tuple[list, dict[str, int], dict[str, dict[str, np.ndarray]], dict]:
    """The picked clips, frames kept per clip, and qpos per version and clip (``real`` first)."""
    from booster_mjlab.gesture import evaluate as E
    from booster_mjlab.gesture import generate as G
    from booster_mjlab.gesture.units_file import use_clip_pack

    unknown = [v for v in cfg.versions if v not in PRESETS]
    if unknown:
        raise SystemExit(f"unknown versions {unknown}; known: {sorted(PRESETS)}")
    if "v1_persona" in cfg.versions and not PERSONA:
        raise SystemExit("v1_persona: rating.PERSONA is empty (pick the speakers with `vocab persona` first)")
    base = E.EvalCfg(set=cfg.set, library=V1)
    queries, skipped = E.load_queries(base)
    picked = _pick(queries, cfg.per_speaker, cfg.min_s, cfg.skip)
    print(f"[rating] {len(picked)} clips from {len(queries)} {cfg.set} clips: "
          + ", ".join(f"{q.speaker} {q.clip}" for q in picked))
    z = np.load(E.COMBINED / f"beat2-full-torso-{cfg.set}.npz")
    names = [str(n) for n in z["clip_names"]]
    starts = np.concatenate([[0], np.cumsum(z["clip_lengths"])]).astype(int)
    cut = {q.clip: _cut(q, cfg.clip_s) for q in picked}
    poses: dict[str, dict[str, np.ndarray]] = {"real": {q.clip: _qpos_real(z, starts[names.index(q.clip)], cut[q.clip])
                                                        for q in picked}}
    for ver in cfg.versions:
        v = PRESETS[ver]
        t1 = time.time()
        ecfg = E.EvalCfg(set=cfg.set, library=v["library"], speaker=v["speaker"], quality=v["quality"], gen=v["gen"],
                         seed=cfg.seed)
        clips = v.get("clips") or v["library"].with_name("clips_" + v["library"].stem.replace("library_", ""))
        if clips.exists():
            use_clip_pack(clips)
        else:  # don't carry the previous version's pack over (same clips, but v0_lp's are filtered)
            G._PACK = None
        run = E.StreamRun(ecfg, random_baseline=False)
        run.run(picked)
        poses[ver] = {q.clip: _qpos_stream(run, f0, cut[q.clip]) for q, (f0, _) in zip(picked, run.spans)}
        print(f"[rating] {ver}: {time.time() - t1:.0f} s")
    return picked, cut, poses, skipped


def rating_clips(cfg: RatingClipsCfg) -> Path:
    import mujoco

    from booster_mjlab.gesture.generate import _tool

    t0 = time.time()
    picked, cut, poses, skipped = build_poses(cfg)
    out = cfg.out
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "poses.npz", fps=FPS, clips=np.array([q.clip for q in picked]),
                        **{f"{ver}/c{i + 1:02d}": poses[ver][q.clip] for ver in poses for i, q in enumerate(picked)})
    if not cfg.render:
        print(f"[rating] {out / 'poses.npz'} ({time.time() - t0:.0f} s; no videos)")
        return out / "poses.npz"
    if (out / "key.json").exists():
        raise SystemExit(f"{out} already holds a round (key.json): use a new --out, or --no-render for poses only")

    codes = {ver: secrets.token_hex(3) for ver in poses}
    (out / "videos").mkdir(parents=True, exist_ok=True)
    gc = _tool("ground_clip")
    g = gc.Grounder(gc.DEFAULT_GMR_XML, gc.DEFAULT_ROBOT_XML)
    renderer = mujoco.Renderer(g.rob, cfg.tile, cfg.tile)
    manifest = {"made": time.strftime("%Y-%m-%d"), "set": cfg.set, "versions": sorted(codes.values()), "clips": []}
    for i, q in enumerate(picked):
        cid = f"c{i + 1:02d}"
        n = cut[q.clip]
        audio = q.reply.audio[: int(n / FPS * 16000)]
        vids = {}
        for ver, code in codes.items():
            path = out / "videos" / f"{cid}_{code}.mp4"
            _render(poses[ver][q.clip], audio, path, cfg.tile, g, renderer)
            vids[code] = f"videos/{path.name}"
        text = " ".join(w for w, s, _ in q.reply.words if s < n / FPS)
        manifest["clips"].append({"id": cid, "seconds": round(n / FPS, 1), "transcript": text, "videos": vids})
        print(f"[rating] {cid} {q.speaker} {n / FPS:.1f} s: {text[:70]}")
    renderer.close()
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    key = {"codes": {c: v for v, c in codes.items()}, "clips": {f"c{i + 1:02d}": {"clip": q.clip, "speaker": q.speaker,
                                                                                    "take": q.take}
                                                               for i, q in enumerate(picked)},
           "versions": {k: {kk: str(vv) for kk, vv in PRESETS[k].items()} for k in cfg.versions}, "skipped": skipped}
    (out / "key.json").write_text(json.dumps(key, indent=1))
    size = sum(p.stat().st_size for p in (out / "videos").glob("*.mp4")) / 1e6
    print(f"[rating] {len(picked) * len(codes)} videos, {size:.1f} MB -> {out} ({time.time() - t0:.0f} s)")
    return out / "manifest.json"
