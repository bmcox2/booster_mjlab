"""Barge-in B2 (notes/plans/barge_in_plan.md): the detector, the duplex recording, and the always-on-mic conversation.

    cd speech && uv run --with pytest pytest tests -q
"""

import json
import queue
import threading
import time

import numpy as np
import soundfile as sf

from speech.bargein import BargeInDetector, DuplexRecorder, db, resample_24k_to_16k
from speech.duplex import DuplexConversation
from speech.vad import FRAME, FRAME_S, Endpointer

from test_bargein import player

SETTINGS = {"threshold": 0.7, "min_speech_ms": 300, "confirm_ms": 700, "unduck_ms": 100, "echo_margin_db": 6,
            "echo_ratio_db": 0}


def rms_of(level_db):
    return 10 ** (level_db / 20)


def feed_frames(det, t, n, mic_db, ref_db, prob=0.9):
    out = []
    for _ in range(n):
        t += FRAME_S
        out.append(det.feed(t, rms_of(mic_db), prob, rms_of(ref_db)))
    return t, out


def test_detector_learns_the_echo_then_ducks_and_stops():
    det = BargeInDetector(SETTINGS)
    # The robot alone: Silero says "speech" (its own voice), mic 15 dB under the speaker signal.
    t, out = feed_frames(det, 0.0, 60, mic_db=-35, ref_db=-20)
    assert not any(p for p, _ in out) and abs(det.ratio_db + 15) < 0.01
    # The person talks over it, 12 dB louder than the echo: duck after 300 ms, stop at 700 ms.
    t, out = feed_frames(det, t, 30, mic_db=-23, ref_db=-20)
    actions = [(round(i * FRAME_S, 2), a) for i, (_, a) in enumerate(out) if a]
    assert [a for _, a in actions] == ["duck", "stop"]
    assert 0.28 <= actions[0][0] <= 0.32 and 0.66 <= actions[1][0] <= 0.70
    assert abs(det.ratio_db + 15) < 0.01  # not learned from the person's frames


def test_detector_short_burst_is_checked_by_words_or_unducks():
    for word_check, last in ((True, "check"), (False, "unduck")):
        det = BargeInDetector({**SETTINGS, "word_check": word_check})
        t, _ = feed_frames(det, 0.0, 60, mic_db=-35, ref_db=-20)
        t, out1 = feed_frames(det, t, 12, mic_db=-23, ref_db=-20)  # "yeah" or "stop": 0.38 s
        t, out2 = feed_frames(det, t, 10, mic_db=-35, ref_db=-20)  # the robot alone again
        assert [a for _, a in out1 + out2 if a] == ["duck", last]
    a = det.actions[-1] if not word_check else None
    det = BargeInDetector(SETTINGS)
    t, _ = feed_frames(det, 0.0, 60, mic_db=-35, ref_db=-20)
    t, _ = feed_frames(det, t, 12, mic_db=-23, ref_db=-20)
    feed_frames(det, t, 10, mic_db=-35, ref_db=-20)
    check = det.actions[-1]
    assert check["action"] == "check" and abs(check["run_end"] - check["run_start"] - 12 * 0.032) < 0.04
    det.resolve(t + 0.5, "Stop.", "stop")
    assert det.stopped and det.actions[-1]["by"] == "words"


def test_say_stop_words():
    from speech.bargein import say_stop
    for text in ("Stop.", "Wait...", "Hold on a sec", "Excuse me, quick question.", "Hang on", "Sorry", "Listen."):
        assert say_stop(text) == "stop", text
    for text in ("Yeah.", "Mm-hm.", "Oh, nice.", "Right.", "Uh-huh.", "Okay.", "", "No way."):
        assert say_stop(text) == "unduck", text


def test_detector_first_guess_is_conservative():
    det = BargeInDetector(SETTINGS)  # nothing learned yet: echo assumed as loud as the speaker signal
    _, out = feed_frames(det, 0.0, 5, mic_db=-18, ref_db=-20)
    assert not any(p for p, _ in out)


def test_resample_keeps_level_and_length():
    t = np.arange(24000) / 24000
    y = resample_24k_to_16k(np.sin(2 * np.pi * 1000 * t).astype(np.float32))
    assert len(y) == 16000 and abs(np.sqrt(np.mean(y[200:-200] ** 2)) - np.sqrt(0.5)) < 0.01
    hi = resample_24k_to_16k(np.sin(2 * np.pi * 10000 * t).astype(np.float32))  # above 8 kHz: removed
    assert np.sqrt(np.mean(hi[200:-200] ** 2)) < 0.02


def test_recorder_puts_both_channels_on_one_time_line():
    rec = DuplexRecorder(100.0)
    for i in range(50):  # 1.6 s of mic frames arriving from t = 100.0
        rec.add_mic(np.zeros(FRAME, np.float32), 100.0 + (i + 1) * FRAME_S)
    click = np.zeros(480, np.float32)
    click[0] = 1.0
    played = [(100.5 + 0.02 * k, click if k == 10 else np.zeros(480, np.float32)) for k in range(30)]
    out = rec.build(played, 24000)
    assert out.shape == (50 * FRAME, 2)
    assert abs(np.argmax(np.abs(out[:, 1])) / 16000 - 0.7) < 0.002  # the click played at 100.5 + 0.2 s


# ------------------------------------------------------------------------------- the conversation, scripted

class FakeVAD:
    def prob(self, frame):
        return 0.9 if np.sqrt(np.mean(frame * frame)) > 0.003 else 0.0

    def reset(self):
        pass


class FakeListener:
    def __init__(self, vad_cfg):
        self.detector, self.endpointer, self.frames = FakeVAD(), Endpointer(vad_cfg), queue.Queue()

    def close(self):
        pass


class FakeGesture:
    def __init__(self):
        self.ducks = []

    def duck(self, on, gain=0.4):
        self.ducks.append(on)


class FakeSTT:
    def __init__(self, text="", delay=0.0):
        self.text, self.delay, self.heard = text, delay, []

    def transcribe(self, audio):
        self.heard.append(len(audio))
        time.sleep(self.delay)
        return {"text": self.text}


class FakePipeline:
    """run_turn: 'thinks' until released, then 'speaks' (the test plays the robot's voice into the mic)."""

    def __init__(self, player):
        self.p, self.cancel, self.calls = player, None, []
        self.gesture = FakeGesture()
        self.stt = FakeSTT()
        self.speak = threading.Event()
        self.done_speaking = threading.Event()

    def player(self, dev):
        return self.p

    def run_turn(self, audio, turn, timer, out_dev, mode, cancel):
        self.calls.append(len(audio))
        while not (cancel.is_set() or self.speak.is_set()):
            time.sleep(0.005)
        if cancel.is_set():
            return {"interrupted": {"reason": cancel.reason, "heard_text": "", "interrupted_at_s": None}}
        self.p.started_at[0] = time.monotonic()
        self.done_speaking.wait(5)
        self.p.done.set()
        return {}

    def close(self):
        pass


VAD = {"threshold": 0.5, "neg_threshold": 0.35, "silence_ms": 300, "min_speech_ms": 250, "preroll_ms": 300,
       "max_utterance_s": 30, "echo_tail_ms": 300, "smart_turn": False}


def conversation(tmp_path, shadow=True):
    fp = FakePipeline(player())
    cfg = {"vad": VAD, "bargein": {**SETTINGS, "shadow": shadow, "merge_before_audio": True, "aec": "none"}}
    conv = DuplexConversation(fp, cfg, 0, 0, tmp_path, listener=FakeListener(VAD))
    return conv, fp


class Clock:
    def __init__(self):
        self.t = 1000.0

    def frames(self, conv, n, amp):
        rng = np.random.default_rng(0)
        for _ in range(n):
            self.t += FRAME_S
            conv.step((amp * rng.standard_normal(FRAME)).astype(np.float32), self.t)


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        time.sleep(0.005)
    assert cond()


def test_you_keep_talking_before_the_voice_starts_one_turn(tmp_path):
    conv, fp = conversation(tmp_path)
    c = Clock()
    c.frames(conv, 20, 0.05)  # "So I was thinking"
    c.frames(conv, 12, 0.0)   # a pause: the turn ends, the robot starts thinking
    assert len(fp.calls) == 1 and conv.state == "thinking"
    first = fp.calls[0]
    assert first >= 20 * FRAME  # the whole utterance (pre-roll and a short tail included)
    c.frames(conv, 10, 0.05)  # "...about robots": you keep talking -> that reply is dropped
    assert conv.token.reason == "merge"
    wait_for(lambda: not conv.thread.is_alive())
    c.frames(conv, 12, 0.0)   # the pause after
    wait_for(lambda: len(fp.calls) == 2)
    assert fp.calls[1] >= first + int(0.2 * 16000) + 10 * FRAME  # both utterances (+ 0.2 s between) in one turn
    assert (tmp_path / "turn_01" / "bargein.json").exists()
    fp.speak.set()
    fp.done_speaking.set()


def test_its_own_voice_is_not_a_turn_and_talking_over_it_is_logged(tmp_path):
    conv, fp = conversation(tmp_path)
    c = Clock()
    c.frames(conv, 20, 0.05)
    c.frames(conv, 12, 0.0)
    fp.speak.set()  # the voice starts
    wait_for(lambda: conv.robot_state() == "speaking")
    lv = conv.player.levels
    for k in range(400):  # the speaker signal, on the test's clock: 8 s at -20 dB
        lv.append((c.t + 0.02 * k, rms_of(-20)))
    c.frames(conv, 80, rms_of(-35))  # 2.5 s of only its own voice at the mic (Silero says speech)
    assert conv.heard == [] and not conv.detector.actions
    c.frames(conv, 30, rms_of(-20))  # you talk over it, 15 dB above the echo, ~1 s
    c.frames(conv, 15, rms_of(-35))  # then only the robot again
    assert [a["action"] for a in conv.detector.actions] == ["duck", "stop"]  # logged (shadow)
    assert not conv.token.is_set() and len(conv.heard) == 1  # shadow: nothing acted, your words ignored
    fp.done_speaking.set()
    wait_for(lambda: not conv.thread.is_alive())
    c.frames(conv, 20, 0.0)  # past the echo tail: the recording is written
    assert len(fp.calls) == 1
    info = json.loads((tmp_path / "turn_01" / "bargein.json").read_text())
    assert [a["action"] for a in info["actions"]] == ["duck", "stop"] and info["heard"][0]["file"] == "heard_01.wav"
    duplex, rate = sf.read(tmp_path / "turn_01" / "duplex.wav")
    assert rate == 16000 and duplex.shape[1] == 2


def test_talking_over_it_ducks_stops_and_becomes_the_next_turn(tmp_path):
    """Barge-in switched on (shadow = false): volume and body duck, the reply is cut, what you said is answered."""
    conv, fp = conversation(tmp_path, shadow=False)
    c = Clock()
    c.frames(conv, 20, 0.05)
    c.frames(conv, 12, 0.0)
    fp.speak.set()
    wait_for(lambda: conv.robot_state() == "speaking")
    for k in range(400):
        conv.player.levels.append((c.t + 0.02 * k, rms_of(-20)))
    c.frames(conv, 60, rms_of(-35))  # only its own voice
    assert fp.gesture.ducks == [] and conv.player.gain_target == 1.0
    c.frames(conv, 12, rms_of(-20))  # you start talking: body duck after 0.3 s, the volume stays (duck_gain 1)
    assert fp.gesture.ducks == [True] and conv.player.gain_target == 1.0 and not conv.token.is_set()
    c.frames(conv, 15, rms_of(-20))  # still talking at 0.7 s: stop
    assert conv.token.is_set() and conv.token.reason == "barge-in"
    fp.done_speaking.set()
    wait_for(lambda: not conv.thread.is_alive())
    c.frames(conv, 12, 0.0)  # you stop: your words become the next turn, and the body moves again
    wait_for(lambda: len(fp.calls) == 2)
    assert fp.gesture.ducks == [True, False]
    fp.speak.set()
    fp.done_speaking.set()


def short_burst_over_the_reply(tmp_path, stt):
    conv, fp = conversation(tmp_path, shadow=False)
    fp.stt = stt
    c = Clock()
    c.frames(conv, 20, 0.05)
    c.frames(conv, 12, 0.0)
    fp.speak.set()
    wait_for(lambda: conv.robot_state() == "speaking")
    for k in range(400):
        conv.player.levels.append((c.t + 0.02 * k, rms_of(-20)))
    c.frames(conv, 60, rms_of(-35))
    c.frames(conv, 12, rms_of(-20))  # 0.38 s: "Stop." or "Yeah."
    assert fp.gesture.ducks == [True] and conv.player.gain_target == 1.0  # body still, voice at full volume
    c.frames(conv, 5, rms_of(-35))   # the robot alone: the run ended -> check (the volume stays down until it answers)
    assert any(a["action"] == "check" for a in conv.detector.actions)
    return conv, fp, c


def test_short_stop_word_stops_it(tmp_path):
    conv, fp, c = short_burst_over_the_reply(tmp_path, FakeSTT("Stop."))
    wait_for(lambda: conv.check_results or conv.check_pending is None)  # answered (handled at the next frame)
    c.frames(conv, 1, rms_of(-35))
    assert conv.token.is_set() and conv.token.reason == "barge-in"
    assert fp.stt.heard and fp.stt.heard[0] >= 12 * 512  # the run's audio (+ a little around it) was transcribed
    assert conv.detector.actions[-1] == {**conv.detector.actions[-1], "action": "stop", "by": "words", "text": "Stop."}
    fp.done_speaking.set()


def test_short_backchannel_lets_it_go_on(tmp_path):
    conv, fp, c = short_burst_over_the_reply(tmp_path, FakeSTT("Yeah."))
    wait_for(lambda: conv.check_results or conv.check_pending is None)
    c.frames(conv, 1, rms_of(-35))
    assert not conv.token.is_set() and conv.player.gain_target == 1.0 and fp.gesture.ducks == [True, False]
    fp.done_speaking.set()


def test_slow_word_check_gives_up(tmp_path):
    conv, fp, c = short_burst_over_the_reply(tmp_path, FakeSTT("Stop.", delay=0.3))
    assert conv.check_pending is not None  # still waiting for the words
    c.frames(conv, 40, rms_of(-35))  # 1.3 s on the session clock: past the 1 s limit
    assert conv.check_pending is None and fp.gesture.ducks == [True, False]
    assert conv.detector.actions[-1]["text"] == "(too slow)"
    wait_for(lambda: conv.check_results)
    c.frames(conv, 1, rms_of(-35))  # the late "Stop." is ignored
    assert not conv.token.is_set() and conv.detector.actions[-1]["action"] == "late"
    fp.done_speaking.set()

