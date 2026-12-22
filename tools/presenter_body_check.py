"""Can the tracker hold the presenter's body? (notes/plans/presentation_plan.md C2.5)

    uv run python tools/presenter_body_check.py --session speech/runs/<a talk> [--minutes 10] [--out logs/gesture/presenter/body_check]

Plays a recorded talk's lines over and over through the generator and the tracker in plain MuJoCo, faster than real time
(no HTTP, no clock), with a {point:screen} about every 15 s and the audience sweep on. Conditions run in parallel, one
process each: the conversation style as the baseline, presenter plain, and presenter with pushes + 40 ms delay (2 seeds).

Measured on the robot in sim, against the reference: falls, hand error in the trunk's frame (all / while a point is held),
the forearm's angle off the screen's centre during holds and how often its line really meets the screen (2 x 1.1 m; from
where the robot has drifted to, with its real heading), head error, heading drift,
arm or hand touching the body or the other arm.
"""

import argparse
import base64
import json
import multiprocessing as mp
import os
import time
from pathlib import Path

import numpy as np

CONDITIONS = {  # style, pushes, delay steps, seed
    "conversation": ("conversation", False, 0, 0),
    "presenter": ("presenter", False, 0, 0),
    "presenter push 40ms": ("presenter", True, 2, 0),
    "presenter push 40ms, seed 1": ("presenter", True, 2, 1),
}


def pieces_of(session: Path) -> list[dict]:
    from booster_mjlab.gesture.live import replay_events

    out = []
    for e in replay_events(session, 0.0):
        if e["path"] != "/piece":
            continue
        b = e["body"]
        pcm = np.frombuffer(base64.b64decode(b["audio"]), "<i2").astype(np.float64) / 32767
        from scipy.signal import resample_poly

        g = np.gcd(int(b["sample_rate"]), 16000)
        out.append({"pcm": resample_poly(pcm, 16000 // g, b["sample_rate"] // g), "tags": b.get("tags") or [],
                    "words": [(w["word"], w["start"], w["end"]) for w in b["words"]]})
    return out


def run(args) -> dict:
    name, session, minutes, policy_path, point_every, arm_gain, presenter = args
    style, push, delay, seed = CONDITIONS[name]
    style = presenter if style == "presenter" else style
    import mujoco

    import booster_mjlab.tasks  # noqa: F401
    from booster_mjlab.deploy import TrackingPolicy
    from booster_mjlab.gesture.generate import FPS, GenCfg, Units
    from booster_mjlab.gesture.live import LiveCfg, Tracker
    from booster_mjlab.gesture.stage import SHOULDER_Z
    from booster_mjlab.gesture.stream import MotionStream, StreamCfg
    from booster_mjlab.scripts.sim2sim import build_sim

    n = round(minutes * 60 * FPS)
    policy = TrackingPolicy(policy_path)
    sim = build_sim(LiveCfg.task, policy)
    st = MotionStream(Units(LiveCfg.library), policy.joint_names,
                      GenCfg(reply=Path("."), library=LiveCfg.library, speaker=LiveCfg.speaker, seed=seed), StreamCfg(), seed)
    while st.n < 300:
        st.extend_idle()
    st.set_style(style, 0, arm_gain if style == presenter else None)
    tracker = Tracker(policy, sim, push, delay, seed)
    m, d = sim.model, sim.data
    ref = mujoco.MjData(m)
    bid = {n: mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n) for n in
           [m.body(i).name for i in range(m.nbody)]}

    def body(suffix):
        return next(i for n, i in bid.items() if n.split("/")[-1] == suffix)

    hands = [body("left_hand_end_ball"), body("right_hand_end_ball")]
    point_hand, sign = body(f"{st.point_side}_hand_link"), 1.0 if st.point_side == "left" else -1.0
    arm_bodies = {s: {i for n, i in bid.items() if n.split("/")[-1].lower().startswith((f"{s}_arm_2", f"{s}_arm_3", f"{s}_hand"))}
                  for s in ("left", "right")}
    all_arms = arm_bodies["left"] | arm_bodies["right"]
    world = 0
    target = None
    if st.gaze.on:
        yaw, up = st.gaze.stage.direction(st.gaze.stage.screen, SHOULDER_Z)
        up = min(up, np.radians(20))
        target = np.array([np.cos(up) * np.cos(yaw), np.cos(up) * np.sin(yaw), np.sin(up)])

        stage = st.gaze.stage
        x0, y0, h0 = stage.marks[stage.mark]
        c, s_ = np.cos(-np.radians(h0)), np.sin(-np.radians(h0))
        to_world = np.array([[c, -s_, 0], [s_, c, 0], [0, 0, 1]])  # stage -> sim: Talos starts at the origin, facing +x
        centre = to_world @ (np.array(stage.screen) - [x0, y0, 0])
    on_screen = np.zeros(n, bool)

    def meets_screen(origin, v) -> bool:
        """The line origin + t v against the screen: a panel facing the mark."""
        normal = centre * [1, 1, 0] / np.linalg.norm(centre[:2])
        across = np.array([-normal[1], normal[0], 0])
        if v @ normal < 1e-3:
            return False
        hit = origin + v * ((centre - origin) @ normal) / (v @ normal) - centre
        return abs(hit @ across) < 1.0 and abs(hit[2]) < 0.55

    pieces = pieces_of(session)
    hold = np.zeros(n + 2000, bool)
    play, i, last_point, points, dropped = 100, 0, -10 ** 9, 0, {}
    ref_aim, into = np.full(n, np.nan), np.full(n + 2000, -1)
    err, aim, head, yaws, touch = np.zeros((n, 2)), np.full(n, np.nan), np.zeros((n, 2)), np.zeros(n), np.zeros(n, bool)
    speed = speed_sum = ref_sum = 0.0
    for k in range(n):
        if k % 5 == 0:  # lines are planned a few seconds ahead, as in a talk
            while play - k < 200:
                p = pieces[i % len(pieces)]
                i += 1
                tags = [t for t in p["tags"] if t["tag"] != "point:screen" and "start" in t]
                if play - last_point > point_every * FPS and len(p["words"]) > 3:
                    w = p["words"][3]
                    tags = [t for t in tags if t["tag"] not in st.named_units] + [
                        {"tag": "point:screen", "word": 3, "text": w[0], "start": w[1], "end": w[2]}]
                    last_point = play
                if i % 10 == 1:
                    st.begin_reply(None, k)
                info = st.speak(p["pcm"], p["words"], play, k, tags)
                for t in (info or {}).get("tags", []):
                    if t["tag"] == "point:screen" and t.get("kept"):
                        points += 1
                        hold[t["hold"][0]:t["hold"][1]] = True
                        into[t["hold"][0]:t["hold"][1]] = np.arange(t["hold"][1] - t["hold"][0])
                    elif "dropped" in t:
                        key = f"{t['tag']}:{t['dropped']}"
                        dropped[key] = dropped.get(key, 0) + 1
                play += round(len(p["pcm"]) / 16000 * FPS) + (30 if i % 10 == 0 else 0)
            if st.n - k < 150:
                st.extend_idle(k + 5)
        jp, jv, aq = st.frame(k)
        speed_sum += float(np.abs(d.qvel[[m.jnt_dofadr[m.dof_jntid[a - 1]] for a in np.array(sim.qadr)[st.arm_idx]]]).mean())
        ref_sum += float(np.abs(jv[st.arm_idx]).mean())
        speed = max(speed, float(np.abs(jv).max()))
        tracker.step(k, jp, jv, aq)
        mujoco.mj_kinematics(m, d)
        ref.qpos[:] = m.qpos0
        ref.qpos[3:7] = aq
        ref.qpos[sim.qadr] = jp
        mujoco.mj_kinematics(m, ref)
        local = [[x.xmat[sim.trunk].reshape(3, 3).T @ (x.xpos[h] - x.xpos[sim.trunk]) for h in hands] for x in (d, ref)]
        err[k] = np.linalg.norm(np.array(local[0]) - np.array(local[1]), axis=1)
        head[k] = np.abs(d.qpos[sim.qadr][st.head_idx] - jp[st.head_idx])
        R = d.xmat[sim.trunk].reshape(3, 3)
        yaws[k] = np.arctan2(R[1, 0], R[0, 0]) - np.arctan2(2 * (aq[0] * aq[3] + aq[1] * aq[2]), 1 - 2 * (aq[2] ** 2 + aq[3] ** 2))
        if hold[k] and target is not None:
            for x, out in ((d, aim), (ref, ref_aim)):
                v = x.xmat[point_hand].reshape(3, 3) @ np.array([0, sign, 0])
                out[k] = np.degrees(np.arccos(np.clip(v @ target, -1, 1)))
                if x is d:
                    on_screen[k] = meets_screen(d.xpos[point_hand] - [*tracker.start_xy, 0], v)
        for c in range(d.ncon):
            a, b = (int(m.geom_bodyid[g]) for g in d.contact[c].geom)
            if world not in (a, b) and (a in all_arms or b in all_arms):
                touch[k] = True
    yaws = np.degrees(np.unwrap(yaws))
    s = slice(150, n)
    h = hold[:n]
    side = 0 if st.point_side == "left" else 1
    return {"condition": name, "minutes": minutes, "falls": tracker.falls, "points": points, "dropped": dropped,
            "hand_cm": round(100 * err[s].mean(), 2), "hand_p95_cm": round(100 * np.percentile(err[s], 95), 2),
            "hold_hand_cm": round(100 * err[h, side].mean(), 2) if h.any() else None,
            "arm_speed_rad_s": round(speed_sum / n, 3), "ref_arm_speed_rad_s": round(ref_sum / n, 3),
            "aim_off_deg": round(float(np.nanmean(aim)), 1) if h.any() else None,
            "aim_off_max_deg": round(float(np.nanmax(aim)), 1) if h.any() else None,
            "points_at_screen_share": round(float(on_screen[h].mean()), 3) if h.any() else None,
            "aim_off_ref_deg": round(float(np.nanmean(ref_aim)), 1) if h.any() else None,
            "aim_off_by_quarter_second_deg": [round(float(np.nanmean(aim[h & (into[:n] // 13 == q)])), 1) for q in range(5)] if h.any() else None,
            "head_deg": np.degrees(head[s].mean(0)).round(1).tolist(), "heading_drift_end_deg": round(float(yaws[-1]), 1),
            "heading_drift_max_deg": round(float(np.abs(yaws).max()), 1), "drift_cm": round(100 * tracker.drift, 1),
            "touch_share": round(float(touch[s].mean()), 4), "touch_share_holds": round(float(touch[h].mean()), 4) if h.any() else None,
            "ref_speed_max": round(speed, 1), "lock_fails": st.lock_fails}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--session", type=Path, required=True)
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--point-every", type=float, default=15.0)
    ap.add_argument("--arm-gain", type=float, help="instead of the presenter style's own")
    ap.add_argument("--policy", type=Path, default=Path("logs/sim2sim/rx07jnc3/policy.onnx"))
    ap.add_argument("--style", default="presenter", help="the presenter style to check (gesture/stage.py STYLES)")
    ap.add_argument("--only", nargs="*", help="conditions to run (default: all)")
    ap.add_argument("--out", type=Path, default=Path("logs/gesture/presenter/body_check"))
    a = ap.parse_args()
    t0 = time.time()
    jobs = [(c, a.session, a.minutes, a.policy, a.point_every, a.arm_gain, a.style) for c in CONDITIONS if not a.only or c in a.only]
    with mp.get_context("spawn").Pool(min(len(jobs), 4)) as pool:
        rows = []
        for r in pool.imap(run, jobs):
            rows.append(r)
            print(json.dumps(r), flush=True)
    a.out.mkdir(parents=True, exist_ok=True)
    path = a.out / time.strftime("%Y-%m-%d_%H-%M-%S.json")
    path.write_text(json.dumps({"policy": str(a.policy), "session": str(a.session), "arm_gain": a.arm_gain, "style": a.style, "rows": rows}, indent=1))
    print(f"-> {path} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ.setdefault(v, "2")
    main()
