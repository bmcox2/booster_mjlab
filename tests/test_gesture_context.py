"""Context gestures (notes/plans/context_gesture_plan.md): ``gesture/context.py`` and the context paths of
``gesture/stream.py`` (named gestures, emphasis, head gestures, mood).

The timeline tests need the gesture library, GMR's K1 model and named_gestures.json (skipped without them)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from booster_mjlab.gesture.context import ContextCfg, Modulation, RateLimiter, load_sem, take_emotion
from booster_mjlab.gesture.generate import FPS, GenCfg
from booster_mjlab.gesture.stream import MotionStream, StreamCfg

RATE = 16000


def voice(seconds: float, amp: float, seed: int = 0) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * 140 * h * t) / h for h in range(1, 6))
    return amp * tone * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t + seed) ** 2)


def test_take_emotion_follows_beat_take_numbers():
    assert take_emotion("9_miranda_0_1_1") == "neutral"
    assert take_emotion("9_miranda_0_64_64") == "neutral"
    assert take_emotion("9_miranda_0_65_65") == "happiness"
    assert take_emotion("1_wayne_0_81_81") == "sadness"
    assert take_emotion("1_wayne_0_86_86") == "sadness"
    assert take_emotion("1_wayne_0_87_87") == "contempt"
    assert take_emotion("4_lawrence_0_118_118") == "disgust"
    assert take_emotion("4_lawrence_1_3_3") == "neutral"  # conversation takes


def test_load_sem_parses_rows(tmp_path):
    (tmp_path / "1_wayne_0_1_1.txt").write_text(
        "01_beat_align\t0\t3.092\t3.092\t0.1\n04_deictic_h\t4.035\t4.702\t0.667\t0.4\tfor me\nneed_cut\t5\t6\t1\t0.0\t12\n")
    rows = load_sem("1_wayne_0_1_1", tmp_path)
    assert [r["kind"] for r in rows] == ["beat", "deictic", "other"]
    assert rows[1] == {"label": "04_deictic_h", "kind": "deictic", "level": "h", "start": 4.035, "end": 4.702,
                       "score": 0.4, "word": "for me"}
    assert load_sem("missing", tmp_path) == []


def test_rate_limiter_rules():
    lim = RateLimiter(ContextCfg())
    assert lim.check("bogus", 0) == "unknown"
    assert lim.check("wave", 0) is None
    lim.commit("wave", 0)
    assert lim.check("big", 1, piece_named=1) == "piece_limit"
    assert lim.check("big", 1) is None
    lim.commit("big", 1)
    assert lim.check("point:me", 2) == "reply_limit"  # two named gestures per reply
    lim.new_reply()
    assert lim.check("big", 5) == "cooldown"  # 10 s
    assert lim.check("big", 12) is None
    assert lim.check("wave", 15) == "cooldown"  # 20 s
    lim.commit("emph", 3)
    assert lim.check("emph", 4) == "reply_limit"
    assert RateLimiter(ContextCfg(enabled=False)).check("wave", 0) == "disabled"
    dense = RateLimiter(ContextCfg(rate_scale=2.0))
    for t in range(4):
        assert dense.check(("wave", "big", "point:me", "point:you")[t], t) is None
        dense.commit(("wave", "big", "point:me", "point:you")[t], t)
    assert dense.check("wave", 30) == "reply_limit"


def test_modulation_is_continuous_and_returns_to_neutral():
    m = Modulation()
    m.set_mood(100, 50, 0.85, 0.09)
    g, h = m.at(np.arange(0, 400))
    assert g[99] == 0 and abs(g[150] + 0.15) < 1e-9 and abs(h[300, 1] - 0.09) < 1e-9
    assert np.abs(np.diff(g)).max() < 0.15 / 50 + 1e-9  # a ramp, no step
    m.set_mood(200, 250, 1.0, 0.0)
    g, h = m.at(np.arange(0, 600))
    assert abs(g[199] + 0.15) < 1e-9 and abs(g[500]) < 1e-12 and abs(h[500, 1]) < 1e-12
    m.add("nod", 300, 0.14, 40)
    g2, h2 = m.at(np.arange(0, 600))
    assert h2[:285, 1].tolist() == h[:285, 1].tolist() and h2[300, 1] > h[300, 1] + 0.1
    assert np.abs(np.diff(h2[:, 1])).max() < 0.05  # smooth


def test_modulation_drop_after_keeps_events_under_way():
    m = Modulation()
    m.add("nod", 100, 0.14, 40)    # starts at 90
    m.add("gain", 200, 0.3, 40)    # starts at 180
    m.drop_after(95)               # barge-in at frame 95: the nod is under way, the gain bump hasn't started
    assert [e[0] for e in m.events] == ["nod"]


@pytest.fixture(scope="module")
def stream():
    from booster_mjlab.gesture.context import NAMED_FILE
    from booster_mjlab.gesture.generate import Units, _tool

    gc = _tool("ground_clip")
    if not GenCfg.library.exists() or not Path(gc.DEFAULT_GMR_XML).exists() or not NAMED_FILE.exists():
        pytest.skip("needs the gesture library, GMR's K1 model and named_gestures.json")
    import mujoco

    m = mujoco.MjModel.from_xml_path(str(gc.DEFAULT_GMR_XML))
    names = [gc.RENAME.get(n, n) for n in gc.hinge_names(m)]
    s = MotionStream(Units(GenCfg.library), names, GenCfg(reply=Path("."), speaker="9_miranda"), StreamCfg())
    while s.n < 400:
        s.extend_idle()
    return s


def _consistent(s: MotionStream) -> None:
    snap = s.snapshot(10 ** 9)
    jp = snap["joint_pos"]
    np.testing.assert_allclose(snap["joint_vel"][1:-1], (jp[2:] - jp[:-2]) * FPS / 2, atol=1e-9)
    assert (np.abs(np.diff(jp, axis=0)) * FPS).max() < 10.0


def test_named_gesture_lands_on_its_word(stream):
    s = stream
    while s.n < 600:
        s.extend_idle()
    now, play = 450, 530
    assert s.begin_reply(None, now) == "neutral"
    tags = [{"tag": "big", "word": 3, "text": "huge", "start": 1.2, "end": 1.6},
            {"tag": "point:me", "word": 5, "text": "I", "start": 1.8, "end": 1.9}]
    info = s.speak(voice(3.0, 0.2), [], play, now, tags)
    big, me = info["tags"]
    assert big["kept"] and me["dropped"] == "piece_limit"
    word = play + round(1.2 * FPS)
    assert -round(0.26 * FPS) <= big["target_frame"] - word <= 0
    u = big["unit"]
    assert s.units.named[u] and s.units.named_tag[u] == "big"
    snap = s.snapshot(10 ** 9)
    assert snap["unit"][big["target_frame"]] == u
    _consistent(s)


def test_emphasis_puts_a_stroke_on_the_accent_and_head_gestures_modulate(stream):
    s = stream
    while s.n < 1000:
        s.extend_idle()
    now, play = 850, 930
    s.begin_reply(None, now)
    tags = [{"tag": "emph", "word": 4, "text": "really", "start": 1.4, "end": 1.8},
            {"tag": "nod", "word": 0, "text": "Yes", "start": 0.3, "end": 0.5}]
    info = s.speak(voice(3.0, 0.2), [], play, now, tags)
    emph, nod = info["tags"]
    assert emph["kept"] and nod["kept"]
    assert abs(emph["planned_stroke_frame"] - emph["target_frame"]) <= round(0.15 * FPS)
    raw = s._a["out_dof"][:s.n_pub, s.to_policy]
    jp = s.snapshot(10 ** 9)["joint_pos"]
    f = nod["target_frame"]
    assert jp[f - 30:f + 30, s.head_idx[1]].max() - raw[f - 30:f + 30, s.head_idx[1]].max() > 0.05  # the head dips
    _consistent(s)


def test_mood_shifts_head_and_fades_after_the_reply(stream):
    s = stream
    while s.n < 1500:
        s.extend_idle()
    now = 1150
    assert s.begin_reply("sad", now) == "sad"
    s.speak(voice(3.0, 0.2), [], now + 80, now)
    jp = s.snapshot(10 ** 9)["joint_pos"]
    raw = s._a["out_dof"][:s.n_pub, s.to_policy]
    f = now + 5 + round(1.2 * FPS)  # after the 1 s ramp
    d = jp[f:f + 50, s.head_idx[1]] - raw[f:f + 50, s.head_idx[1]]
    assert np.allclose(d, 0.09, atol=1e-6) or (jp[f:f + 50, s.head_idx[1]] >= s.limits[s.head_idx[1], 1] - 1e-6).any()
    s.end_reply(now + 250, now + 240)
    while s.n < now + 250 + 400:
        s.extend_idle()
    jp = s.snapshot(10 ** 9)["joint_pos"]
    raw = s._a["out_dof"][:s.n_pub, s.to_policy]
    g = now + 250 + round(5.5 * FPS)
    assert np.allclose(jp[g:g + 20], raw[g:g + 20])  # back to neutral
    _consistent(s)


def test_modulation_duck_ramps_smoothly_and_releases():
    m = Modulation()
    m.set_duck(100, 10, 1.0)
    w = m.duck_level(np.arange(0, 200))
    assert w[99] == 0 and w[110] == 1 and w[150] == 1 and np.all(np.diff(w) >= 0)
    assert np.diff(w)[[100, 108]].max() < 0.2  # eases in (smoothstep), no step
    m.set_duck(150, 20, 0.0)
    w = m.duck_level(np.arange(0, 200))
    assert w[149] == 1 and w[170] == 0 and w[199] == 0

