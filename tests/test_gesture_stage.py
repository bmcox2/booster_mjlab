"""The presenter's body (notes/plans/presentation_plan.md C2): ``gesture/stage.py`` and the presenter style of
``gesture/stream.py``. The timeline tests need the gesture library and GMR's K1 model (skipped without them)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from booster_mjlab.gesture.context import ContextCfg, Modulation, RateLimiter
from booster_mjlab.gesture.generate import FPS, GenCfg
from booster_mjlab.gesture.live import replay_events
from booster_mjlab.gesture.stage import (
    HEAD_YAW_MAX,
    GazePlan,
    Moves,
    Stage,
    phrase_starts,
)
from booster_mjlab.gesture.stream import MotionStream, StreamCfg

RATE = 16000


def voice(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * 140 * h * t) / h for h in range(1, 6))
    return 0.2 * tone * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t) ** 2)


def words(seconds: float, step: float = 0.3) -> list[tuple[str, float, float]]:
    return [(f"w{i}", i * step, (i + 1) * step) for i in range(int(seconds / step))]


def test_stage_turns_places_into_angles():
    s = Stage(screen=(0.0, 2.0, 0.88), audience=(3.0, 0.0, 0.88), marks={"a": (0.0, 0.0, 0.0), "b": (0.0, 1.0, 90.0)})
    yaw, up = s.direction(s.screen, 0.88)
    assert yaw == pytest.approx(np.pi / 2) and up == pytest.approx(0)
    assert s.head(s.screen)[0] == HEAD_YAW_MAX  # further round than the neck goes
    s.mark = "b"  # turned to face the screen, one metre from it
    assert s.head(s.screen) == pytest.approx((0, 0), abs=1e-9)
    assert s.direction(s.audience, 0.88)[0] < -np.pi / 2  # the audience is now behind the right shoulder
    assert Stage.parse({"marks": {"A": [0, 0, 10]}, "mark": "A"}).marks == {"a": (0.0, 0.0, 10.0)}
    for bad in ({"scren": [0, 0, 0]}, {"screen": [0, 0]}, {"mark": "z"}):
        with pytest.raises(ValueError):
            Stage.parse(bad)


def test_moves_blend_without_jumps_and_forget_the_future():
    m = Moves(1)
    m.to(100, 25, 1.0)
    m.to(110, 25, -0.5)  # changes its mind half way
    x = m.at(np.arange(300))[:, 0]
    assert x[100] == 0 and x[200] == pytest.approx(-0.5)
    assert np.abs(np.diff(x, 2)).max() < 0.03  # no kink where the second move starts
    m.to(200, 25, 0.7)
    m.drop_from(150)
    assert m.target[0] == pytest.approx(-0.5)
    m.to(10_000, 25, 0.0)
    assert len(m.steps) == 1 and m.at([9_999])[0, 0] == pytest.approx(-0.5)  # old steps folded, same value


def test_limits_per_time():
    lim = RateLimiter(ContextCfg())
    lim.by_time = True
    lim.commit("wave", 0)
    assert lim.check("big", 7) == "too_soon" and lim.check("big", 8) is None
    lim.commit("point:screen", 8)
    assert lim.check("big", 15) == "too_soon"  # a point counts as a gesture
    assert lim.check("point:screen", 17) == "cooldown" and lim.check("point:screen", 18) is None
    for t in (0, 4, 8, 12):  # many in one reply are fine, only not close together
        assert lim.check("emph", t) is None
        lim.commit("emph", t)
    assert lim.check("emph", 14) == "too_soon"
    lim.commit("big", 30)
    lim.forget_after(20)  # cut off before it played
    assert lim.check("big", 31) is None


def test_gaze_sweeps_at_phrases_and_follows_the_script():
    g = GazePlan(Moves(3), seed=1)
    g.on = True
    phrases = list(np.arange(0, 3000, 40.0))
    g.fill(phrases, [], [])
    starts = np.array([p[0] for p in g.plan])
    assert set(starts) <= set(phrases)
    gaps = np.diff(starts) / FPS
    assert gaps.min() >= 2.0 and gaps.max() < 6.0 and np.ptp(gaps) > 0.5  # never periodic
    assert all(a[2] != b[2] for a, b in zip(g.plan, g.plan[1:]))
    g.drop_from(1000)
    g.fill(list(np.arange(1000, 1600, 40.0)), [], [(1010, "screen", None), (1100, "point", 1250), (1200, "audience", None)])
    kinds = {p[2]: p for p in g.plan}
    assert kinds["screen"][0] == 1010 and kinds["point"][:2] == (1100, 1250)
    after = next(p for p in g.plan if p[0] > 1100)
    assert after[0] == 1250 and after[2] not in ("screen", "point")  # back to the room only once the arm is done
    x = g.moves.at(np.arange(3000))
    assert np.abs(np.diff(x[:, 0])).max() * FPS < 4.5 and x[1240, 0] == pytest.approx(g.stage.head(g.stage.screen)[0])


def test_gaze_stays_with_the_asker_during_questions():
    g = GazePlan(Moves(3), seed=1)
    g.on = True
    g.look("0", 0, 2.0)
    g.hold = True
    g.sweep(100)
    phrases = list(np.arange(100, 3000, 40.0))
    g.fill(phrases, [], [(1010, "screen", None), (2000, "audience", None)])
    assert [p[2] for p in g.plan] == ["0", "2", "screen", "2"]  # a glance at the screen, then back, and no wandering
    assert g.moves.at([900])[0, :2] == pytest.approx(g.stage.head(g.stage.audience))


def test_phrase_starts():
    w = [("Well,", 0.0, 0.3), ("this", 0.3, 0.5), ("is", 0.5, 0.6), ("it", 0.9, 1.0)]
    assert phrase_starts(w) == [0.3, 0.9]


def test_a_cut_lowers_the_arm():
    m = Modulation()
    p = m.point["left"]
    p.to(100, 30, 1.0)
    p.to(200, 30, 0.0)
    m.drop_after(150)
    x = p.at(np.arange(300))[:, 0]
    assert x[149] == pytest.approx(1) and x[190] == pytest.approx(0) and p.target[0] == pytest.approx(0)
    p.to(400, 30, 1.0)
    m.drop_after(390)
    assert p.target[0] == pytest.approx(0) and p.at([450])[0, 0] == pytest.approx(0)


def test_replay_sends_the_style_first(tmp_path):
    assert replay_events(tmp_path, 1.0) == []
    (tmp_path / "style.json").write_text(json.dumps({"name": "presenter"}))
    assert replay_events(tmp_path, 1.0) == []  # nothing was said


def test_replay_changes_the_style_where_the_questions_began(tmp_path):
    from scipy.io import wavfile

    (tmp_path / "style.json").write_text(json.dumps({"name": "presenter"}))
    (tmp_path / "styles.json").write_text(json.dumps({"turn_002_question": {"name": "qa"}}))
    chunk = {"index": 0, "text": "Hi.", "start_sample": 0, "audio_seconds": 1.0, "ready_s": 0.1, "played_s": 0.2}
    for turn in ("turn_001_slide_01", "turn_002_question"):
        (tmp_path / turn).mkdir()
        (tmp_path / turn / "tts.json").write_text(json.dumps({"chunks": [chunk], "words": []}))
        (tmp_path / turn / "timing.json").write_text(json.dumps({"events": {}}))
        wavfile.write(tmp_path / turn / "reply.wav", RATE, np.zeros(RATE, np.int16))
    events = [(e["path"], e["body"].get("name")) for e in replay_events(tmp_path, 1.0)]
    turn = [("/begin", None), ("/piece", None), ("/end", None)]
    assert events == [("/style", "presenter"), *turn, ("/style", "qa"), *turn]


@pytest.fixture(scope="module")
def make_stream():
    from booster_mjlab.gesture.generate import Units, _tool

    gc = _tool("ground_clip")
    if not GenCfg.library.exists() or not Path(gc.DEFAULT_GMR_XML).exists():
        pytest.skip("needs the gesture library and GMR's K1 model")
    import mujoco

    m = mujoco.MjModel.from_xml_path(str(gc.DEFAULT_GMR_XML))
    names = [gc.RENAME.get(n, n) for n in gc.hinge_names(m)]

    def make() -> MotionStream:
        s = MotionStream(Units(GenCfg.library), names, GenCfg(reply=Path("."), speaker="9_miranda"), StreamCfg())
        while s.n < 400:
            s.extend_idle()
        return s

    return make


def forearm(s: MotionStream, jp: np.ndarray, side: str) -> np.ndarray:
    dof = np.zeros(22)
    dof[s.to_policy] = jp
    s.g.set_pose(np.zeros(3), np.array([0.0, 0, 0, 1]), dof)
    import mujoco
    b = mujoco.mj_name2id(s.g.rob, mujoco.mjtObj.mjOBJ_BODY, f"{side}_hand_link")
    return s.g.data.xmat[b].reshape(3, 3) @ np.array([0, 1.0 if side == "left" else -1.0, 0])


@pytest.mark.parametrize("side", ["left", "right"])
def test_presenter_points_at_the_screen_and_goes_back(make_stream, side):
    s = make_stream()
    y = 1.8 if side == "left" else -1.8
    tags = [{"tag": "point:screen", "word": 5, "text": "here", "start": 1.5, "end": 1.8},
            {"tag": "walk:b", "word": 0, "text": "w0", "start": 0.0, "end": 0.3}]
    assert s.speak(voice(4.0), words(4.0), 100, 50, tags)["tags"][0]["dropped"] == "not_presenting"
    while s.n < 700:
        s.extend_idle()
    s.set_style("presenter", 300, stage=Stage(screen=(-0.3, y, 1.4), marks={"a": (0, 0, 0)}))
    before = s.snapshot(10 ** 9)["joint_pos"]
    info = s.speak(voice(4.0), words(4.0), 500, 400, tags)
    point, walk = info["tags"]
    assert walk["dropped"] == "cannot_walk_yet" and point["kept"]
    a, b = point["hold"]
    assert abs(a - (500 + 75 - 5)) <= 1 and b - a >= 60
    while s.n < 900:
        s.extend_idle()
    jp = s.snapshot(10 ** 9)["joint_pos"]
    yaw, _ = s.gaze.stage.direction(s.gaze.stage.screen, 0.72)
    for k in range(a, b, 10):
        d = forearm(s, jp[k], side)
        assert abs(np.arctan2(d[1], d[0]) - yaw) < np.radians(15) and 0.1 < d[2] < 0.6
    head = jp[a:b, s.head_idx[0]] * (1 if side == "left" else -1)
    assert head.min() > 0.6  # it looks where it points
    changed = np.flatnonzero(np.any(jp[:len(before)] != before, axis=1))[0] if len(jp) else 0
    assert changed >= 405  # nothing already read has changed
    assert (np.abs(np.diff(jp, axis=0)) * FPS).max() < 10.0
    w = s.mod.point[side].at(np.arange(len(jp)))[:, 0]
    assert w[point["window"][1] + 1] == pytest.approx(0) and w[100] == 0
    snap = s.snapshot(10 ** 9)
    np.testing.assert_allclose(snap["joint_vel"][1:-1], (jp[2:] - jp[:-2]) * FPS / 2, atol=1e-9)


def test_back_to_conversation_and_a_late_point(make_stream):
    s = make_stream()
    s.set_style("presenter", 0)
    tag = {"tag": "point:screen", "word": 0, "text": "w0", "start": 0.0, "end": 0.3}
    assert s.speak(voice(4.0), words(4.0), 210, 205, [tag])["tags"][0]["dropped"] == "too_late"
    f = s.set_style("conversation", 260)
    while s.n < 700:
        s.extend_idle()
    jp = s.snapshot(10 ** 9)["joint_pos"]
    raw = s._a["out_dof"][:s.n_pub, s.to_policy]
    np.testing.assert_allclose(jp[f + 60:], raw[f + 60:], atol=1e-9)  # exactly the plain motion again
    assert not np.allclose(jp[100:200], raw[100:200])


def test_an_opening_wave_is_never_cut_short(make_stream):
    s = make_stream()
    if "wave:long" not in s.named_units:
        pytest.skip("needs named_gestures.json")
    s.set_style("presenter", 0)
    tag = {"tag": "wave", "word": 0, "text": "Hi", "start": 0.0, "end": 0.3}
    got = s.speak(voice(4.0), words(4.0), 235, 200, [tag])["tags"][0]  # 0.7 s before the first word, as in a talk
    a, b = got["window"]
    assert got["kept"] and got["unit"] in s.named_units["wave:long"]
    assert a >= 205 and b - a == s.units.length[got["unit"]]  # whole, from its start
