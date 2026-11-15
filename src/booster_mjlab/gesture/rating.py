"""E2: videos for the gesture rating page (motion-vocabulary plan, E2 / gate 1).

``uv run vocab rating-clips`` picks held-out clips from ``heldout-test`` (V8 was tuned on ``heldout-val``; the plan
keeps test for the gates), two per speaker from different takes, and renders each under four versions with the
speaker's real voice:

- ``real``: the held-out speaker's own motion, retargeted to the K1 (the reference people compare against);
- ``v0``: what the robot runs today (library v0, persona 9_miranda, default ``GenCfg``);
- ``v1_calm``: library v1, all 19 speakers, quality gate, ``activity_bias=-0.6 w_transition=2``;
- ``v1_cont``: ``v1_calm`` + ``continuations`` (bonus 1, 30% stretch).

The generated versions go through ``MotionStream`` (the robot's path) as one session, as ``vocab eval`` does. Videos are
kinematic renders of the reference (what the tracker is asked to follow), the same camera for every version of a
clip, trimmed at the first word end after ``clip_s``.

Output (``out``): ``videos/<clip>_<code>.mp4``, ``manifest.json`` (what the page loads: clips, transcripts, video
paths, by opaque version codes) and ``key.json`` (code -> version; not published, used to analyse the ratings).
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
VERSIONS = {
    "v0": {"library": V0, "speaker": "9_miranda", "quality": False, "gen": ()},
    "v1_calm": {"library": V1, "speaker": None, "quality": True, "gen": CALM},
    "v1_cont": {"library": V1, "speaker": None, "quality": True,
                "gen": CALM + ("continuations=True", "w_continue=1.0", "continue_stretch=0.30")},
}


@dataclass
class RatingClipsCfg:
    set: str = "heldout-test"
    per_speaker: int = 2
    clip_s: float = 12.0
    """Target length: each video ends at the first word end after this (or the clip's end)."""
    min_s: float = 9.0
    tile: int = 400
    out: Path = Path("logs/gesture/rating/e2")
    seed: int = 0


def _pick(queries, per_speaker: int, min_s: float) -> list:
    """``per_speaker`` clips per speaker, from different takes, long enough, with the most words."""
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
            out.append(q)
            seen.add(q.take)
            if len(seen) == per_speaker:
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


def rating_clips(cfg: RatingClipsCfg) -> Path:
    import mujoco

    from booster_mjlab.gesture import evaluate as E
    from booster_mjlab.gesture.generate import _tool
    from booster_mjlab.gesture.units_file import use_clip_pack

    t0 = time.time()
    rng = np.random.default_rng(cfg.seed)
    base = E.EvalCfg(set=cfg.set, library=V1)
    queries, skipped = E.load_queries(base)
    picked = _pick(queries, cfg.per_speaker, cfg.min_s)
    print(f"[rating] {len(picked)} clips from {len(queries)} {cfg.set} clips: "
          + ", ".join(f"{q.speaker} {q.clip}" for q in picked))
    z = np.load(E.COMBINED / f"beat2-full-torso-{cfg.set}.npz")
    names = [str(n) for n in z["clip_names"]]
    starts = np.concatenate([[0], np.cumsum(z["clip_lengths"])]).astype(int)
    cut = {q.clip: _cut(q, cfg.clip_s) for q in picked}
    poses: dict[str, dict[str, np.ndarray]] = {"real": {q.clip: _qpos_real(z, starts[names.index(q.clip)], cut[q.clip])
                                                        for q in picked}}
    for ver, v in VERSIONS.items():
        t1 = time.time()
        ecfg = E.EvalCfg(set=cfg.set, library=v["library"], speaker=v["speaker"], quality=v["quality"], gen=v["gen"],
                         seed=cfg.seed)
        clips = v["library"].with_name("clips_" + v["library"].stem.replace("library_", ""))
        if clips.exists():
            use_clip_pack(clips)
        run = E.StreamRun(ecfg, random_baseline=False)
        run.run(picked)
        poses[ver] = {q.clip: _qpos_stream(run, f0, cut[q.clip]) for q, (f0, _) in zip(picked, run.spans)}
        print(f"[rating] {ver}: {time.time() - t1:.0f} s")

    codes = {ver: secrets.token_hex(3) for ver in poses}
    out = cfg.out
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
           "versions": {k: {kk: str(vv) for kk, vv in v.items()} for k, v in VERSIONS.items()}, "skipped": skipped}
    (out / "key.json").write_text(json.dumps(key, indent=1))
    size = sum(p.stat().st_size for p in (out / "videos").glob("*.mp4")) / 1e6
    print(f"[rating] {len(picked) * len(codes)} videos, {size:.1f} MB -> {out} ({time.time() - t0:.0f} s)")
    return out / "manifest.json"
