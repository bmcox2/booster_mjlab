"""E6 rating clips: the same talk in two styles, side by side (presentation_plan.md C2.6).

    uv run python tools/presenter_rating_clips.py --out logs/gesture/presenter/rating/<name> --session speech/runs/<a talk> --simulate
    uv run python tools/presenter_rating_clips.py --out logs/gesture/presenter/rating/<name> [--clips 6]    # then: cut and render

Runs the whole recorded talk twice through the generator and the tracker in plain MuJoCo (both with the same tracker,
offline, with the talk's own timing; ~40 s), saves that (runs.pkl), then cuts clips at sentence starts, stretches with a {point:screen} first. Each
video shows both versions, left and right at random. Output: clip_N.mp4, ratings.md (the sheet to fill in), key.json (which
side is which: don't look before rating). The grey panel is the talk's screen.
"""

import argparse
import base64
import json
import multiprocessing as mp
import os
import pickle
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

FPS, TILE, RATE = 50, 480, 16000


def simulate(args) -> tuple[str, np.ndarray, list, dict]:
    style, session, policy_path = args
    from scipy.signal import resample_poly

    import booster_mjlab.tasks  # noqa: F401
    from booster_mjlab.deploy import TrackingPolicy
    from booster_mjlab.gesture.generate import GenCfg, Units
    from booster_mjlab.gesture.live import LiveCfg, Tracker, replay_events
    from booster_mjlab.gesture.stage import Stage
    from booster_mjlab.gesture.stream import MotionStream, StreamCfg
    from booster_mjlab.scripts.sim2sim import build_sim

    policy = TrackingPolicy(policy_path)
    sim = build_sim(LiveCfg.task, policy)
    st = MotionStream(Units(LiveCfg.library), policy.joint_names,
                      GenCfg(reply=Path("."), library=LiveCfg.library, speaker=LiveCfg.speaker), StreamCfg())
    while st.n < 300:
        st.extend_idle()
    sent = json.loads((session / "style.json").read_text()) if (session / "style.json").exists() else {}
    if style != "conversation":
        st.set_style(style, 0, sent.get("arm_gain") if style == sent.get("name") else None, Stage.parse(sent.get("stage")))
    events = [e for e in replay_events(session, 0.0) if e["path"] in ("/begin", "/piece")]
    tracker, qpos, pieces, i = Tracker(policy, sim), [], [], 0
    n = round((max(e["play_at"] for e in events if "play_at" in e) + 8) * FPS)
    for k in range(n):
        while i < len(events) and events[i]["at"] * FPS <= k:
            e, b = events[i], events[i]["body"]
            i += 1
            if e["path"] == "/begin":
                st.begin_reply(b.get("mood"), k)
                continue
            g = np.gcd(int(b["sample_rate"]), RATE)
            pcm = resample_poly(np.frombuffer(base64.b64decode(b["audio"]), "<i2") / 32767, RATE // g, b["sample_rate"] // g)
            info = st.speak(pcm, [(w["word"], w["start"], w["end"]) for w in b["words"]], round(e["play_at"] * FPS), k, b["tags"])
            pieces.append({"start": e["play_at"], "seconds": len(pcm) / RATE, "text": b["text"], "pcm": pcm,
                           "tags": [t["tag"] for t in (info or {}).get("tags", []) if t.get("kept")]})
        if st.n - k < 150:
            st.extend_idle(k + 5)
        tracker.step(k, *st.frame(k))
        qpos.append(sim.data.qpos.copy())
    return style, np.array(qpos), pieces, {"falls": tracker.falls}


def cut(pieces: list[dict], clips: int, seconds: float) -> list[tuple[float, float, str]]:
    """Stretches of whole sentences, spread over the talk: around each kept point first."""
    windows = []
    for i, p in enumerate(pieces):
        j = i
        while j + 1 < len(pieces) and pieces[j]["start"] + pieces[j]["seconds"] - p["start"] < seconds:
            j += 1
        end = pieces[j]["start"] + pieces[j]["seconds"]
        if end - p["start"] >= 0.8 * seconds:
            windows.append((p["start"] - 0.4, end + 0.3, " ".join(x["text"] for x in pieces[i:j + 1]),
                            any("point:screen" in x["tags"] for x in pieces[i + 1:j + 1])))
    picked = []
    for w in [w for w in windows if w[3]] + [w for w in windows if not w[3]]:
        if len(picked) < clips and all(w[1] < q[0] or w[0] > q[1] for q in picked):
            picked.append(w)
    return [w[:3] for w in sorted(picked)]


def render(args) -> str:
    path, qposes, audio, stage = args
    import mujoco
    from scipy.io import wavfile

    import booster_mjlab.tasks  # noqa: F401
    from booster_mjlab.deploy import TrackingPolicy
    from booster_mjlab.gesture.live import LiveCfg
    from booster_mjlab.gesture.stage import Stage
    from booster_mjlab.scripts.sim2sim import build_sim

    m = build_sim(LiveCfg.task, TrackingPolicy(Path("logs/sim2sim/rx07jnc3/policy.onnx"))).model
    m.vis.global_.offwidth, m.vis.global_.offheight = max(m.vis.global_.offwidth, TILE), max(m.vis.global_.offheight, TILE)
    m.vis.quality.offsamples = 2
    m.vis.headlight.ambient[:], m.vis.headlight.diffuse[:] = 0.45, 0.6  # the training scene is dark
    d, renderer = mujoco.MjData(m), mujoco.Renderer(m, TILE, TILE)
    st = Stage.parse(stage)
    x, y, heading = st.marks[st.mark]
    dx, dy = st.screen[0] - x, st.screen[1] - y
    a = np.arctan2(dy, dx) - np.radians(heading)
    center = np.array([np.hypot(dx, dy) * np.cos(a), np.hypot(dx, dy) * np.sin(a), st.screen[2]])
    turn = -np.radians(heading)  # the screen faces the audience
    R = np.array([[np.cos(turn), -np.sin(turn), 0], [np.sin(turn), np.cos(turn), 0], [0, 0, 1.0]])
    cam = mujoco.MjvCamera()
    cam.distance, cam.elevation, cam.azimuth = 2.3, -4.0, 180.0 + np.degrees(turn)  # from the middle of the audience
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "a.wav"
        wavfile.write(wav, RATE, (np.clip(audio * 0.1 / (np.sqrt(np.mean(audio ** 2)) + 1e-9), -0.98, 0.98) * 32767).astype(np.int16))
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{2 * TILE}x{TILE}",
                               "-r", "25", "-i", "-", "-i", str(wav), "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p",
                               "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)
        for k in range(0, len(qposes[0]), 2):
            tiles = []
            for q in qposes:
                d.qpos[:] = q[k]
                mujoco.mj_kinematics(m, d)
                cam.lookat[:] = np.array([0, 0, 0.62]) + 0.35 * R @ np.array([0, np.sign(a), 0])
                renderer.update_scene(d, cam)
                sc = renderer.scene
                sc.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = sc.flags[mujoco.mjtRndFlag.mjRND_REFLECTION] = 0  # slow without a GPU
                mujoco.mjv_initGeom(sc.geoms[sc.ngeom], mujoco.mjtGeom.mjGEOM_BOX, np.array([0.01, 0.8, 0.45]), center, R.flatten(),
                                    np.array([0.75, 0.78, 0.82, 1], np.float32))
                sc.ngeom += 1
                tiles.append(renderer.render().copy())
            ff.stdin.write(np.concatenate(tiles, 1).tobytes())
        ff.stdin.close()
        if ff.wait():
            raise RuntimeError(f"ffmpeg failed for {path}")
    return str(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--simulate", action="store_true", help="the first step (needs --session)")
    ap.add_argument("--session", type=Path)
    ap.add_argument("--policy", type=Path, default=Path("logs/sim2sim/rx07jnc3/policy.onnx"))
    ap.add_argument("--styles", nargs=2, default=["conversation", "presenter"], help="the two versions (gesture/stage.py STYLES)")
    ap.add_argument("--clips", type=int, default=6)
    ap.add_argument("--seconds", type=float, default=12.0)
    a = ap.parse_args()
    if (a.out / "key.json").exists():
        raise SystemExit(f"{a.out} already holds a round: use a new --out")
    t0, ctx = time.time(), mp.get_context("spawn")
    if a.simulate:
        a.out.mkdir(parents=True, exist_ok=True)
        with ctx.Pool(2) as pool:
            runs = {s: (q, p, info) for s, q, p, info in pool.imap(simulate, [(s, a.session, a.policy) for s in a.styles])}
        sent = a.session / "style.json"
        stage = json.loads(sent.read_text()).get("stage", {}) if sent.exists() else {}
        (a.out / "runs.pkl").write_bytes(pickle.dumps({"runs": runs, "stage": stage, "session": str(a.session), "policy": str(a.policy)}))
        print({s: r[2] for s, r in runs.items()}, f"-> {a.out / 'runs.pkl'} ({time.time() - t0:.0f} s)")
        return
    saved = pickle.loads((a.out / "runs.pkl").read_bytes())
    runs, stage = saved["runs"], saved["stage"]
    styles = list(runs)
    pieces = runs[styles[-1]][1]
    jobs, key, sheet = [], {}, ["# Which one? (left / right / same)", "", "| clip | bigger / livelier | anything look wrong? (side + time) | better presenter |",
                                "|---|---|---|---|"]
    for i, (t_a, t_b, text) in enumerate(cut(pieces, a.clips, a.seconds), 1):
        order = styles if secrets.randbelow(2) else styles[::-1]
        audio = np.zeros(round((t_b - t_a) * RATE))
        for p in pieces:
            s = round((p["start"] - t_a) * RATE)
            if 0 <= s < len(audio):
                x = p["pcm"][:len(audio) - s]
                audio[s:s + len(x)] += x
        f = slice(round(t_a * FPS), round(t_b * FPS))
        jobs.append((a.out / f"clip_{i}.mp4", [runs[s][0][f] for s in order], audio, stage))
        key[f"clip_{i}"] = {"left": order[0], "right": order[1], "from_s": round(t_a, 2), "to_s": round(t_b, 2), "text": text}
        sheet.append(f"| {i} | | | |")
    with ctx.Pool(6) as pool:
        for path in pool.imap(render, jobs):
            print(path, flush=True)
    (a.out / "key.json").write_text(json.dumps(key, indent=1))
    (a.out / "ratings.md").write_text("\n".join(sheet) + "\n")
    print(f"-> {a.out} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    os.environ.setdefault("LP_NUM_THREADS", "3")  # software rendering: six videos at once share the cores
    main()
