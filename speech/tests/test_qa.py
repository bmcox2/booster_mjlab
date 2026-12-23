"""speech/present/qa.py (presentation_plan.md P4): one exchange with the mic open, in real time, with a fake mic and voice."""

import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from speech.cancel import CancelToken
from speech.present.qa import OpenMicQuestions
from speech.vad import FRAME, FRAME_S
from test_bargein import player
from test_duplex import SETTINGS, VAD, FakeListener, FakePipeline, rms_of

LOUD, ECHO, QUIET = 0.05, rms_of(-35), 0.0


class Mic(FakeListener):
    """Plays what the room does (loudness, seconds) into the frames while it is on; then silence."""

    def __init__(self, script):
        super().__init__(VAD)
        self.on, self.script, self.log = False, list(script), []
        threading.Thread(target=self._run, daemon=True).start()

    def pause(self):
        self.on = False
        self.log.append("off")

    def resume(self):
        while not self.frames.empty():
            self.frames.get_nowait()
        self.endpointer.reset()
        self.on = True
        self.log.append("on")

    def _run(self):
        rng = np.random.default_rng(0)
        t = time.monotonic()
        while True:
            t += FRAME_S
            time.sleep(max(0.0, t - time.monotonic()))
            if not self.on:
                continue
            amp = QUIET
            if self.script:
                amp, left = self.script[0]
                self.script[0] = (amp, left - FRAME_S)
                if left <= FRAME_S:
                    self.script.pop(0)
            self.frames.put(((amp * rng.standard_normal(FRAME)).astype(np.float32), t))


class Pipe(FakePipeline):
    """Thinks `think_s`, then speaks for `speak_s` (at -20 dB on the speaker) unless it is cut."""

    def __init__(self, speak_s=0.4, think_s=0.3, error=None, skip=0):
        super().__init__(player())
        self.speak_s, self.think_s, self.error, self.skip, self.turns = speak_s, think_s, error, skip, []
        self.llm = SimpleNamespace(cfg={"turn_reminder": "QA"}, prewarm=lambda: self.turns.append("warm"))

    def run_turn(self, audio, turn, timer, out_dev, mode, cancel):
        turn.mkdir(exist_ok=True)
        self.turns.append(turn.name)
        self.calls.append(len(audio))
        if self.error:
            raise self.error
        if self.skip:
            self.skip -= 1
            return {"skipped": "empty transcript"}
        if self._wait(self.think_s, cancel):
            return {"turn": turn.name, "interrupted": {"reason": cancel.reason, "heard_text": ""}}
        now = time.monotonic()
        for k in range(int(self.speak_s / 0.02)):
            self.p.levels.append((now + 0.02 * k, rms_of(-20)))
        self.p.started_at[0] = now
        cut = self._wait(self.speak_s, cancel)
        self.p.done.set()
        return {"turn": turn.name, **({"interrupted": {"reason": cancel.reason, "heard_text": "I was"}} if cut else {})}

    @staticmethod
    def _wait(seconds, cancel):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not cancel.is_set():
            time.sleep(0.005)
        return cancel.is_set()


@pytest.fixture
def room(tmp_path):
    def make(script, wait_s=1.0, reminder=None, stop=lambda: False, token=None, **kw):
        pipe, mic = Pipe(**kw), Mic([(QUIET, 0.4), *script])
        q = OpenMicQuestions(pipe, mic, 0, cfg={"vad": VAD, "bargein": {**SETTINGS, "shadow": False, "aec": "none"}})
        made = []

        def new_turn():
            made.append(tmp_path / f"turn_{len(made) + 1:03d}_question")
            return made[-1]

        try:
            return q.ask(new_turn, reminder, wait_s, stop, token or CancelToken()), pipe, mic, q
        finally:
            assert not mic.on  # never left on

    return make


def test_a_question_is_answered(room, tmp_path):
    record, pipe, mic, _ = room([(LOUD, 0.6)])
    assert record == {"turn": "turn_001_question"} and pipe.turns == ["turn_001_question"]
    assert (tmp_path / "turn_001_question" / "duplex.wav").exists() and mic.log == ["off", "on", "off"]


def test_nobody_asks(room):
    t = time.monotonic()
    record, pipe, _, _ = room([], wait_s=0.6)
    assert record is None and pipe.turns == [] and 0.5 < time.monotonic() - t < 1.2


def test_someone_cuts_in_and_is_answered_too(room):
    # asks; the pause ends the turn (0.3 s), Talos thinks (0.3 s) and speaks; after 1 s of it someone talks over it
    record, pipe, _, _ = room([(LOUD, 0.6), (QUIET, 0.65), (ECHO, 1.0), (rms_of(-18), 1.0)], speak_s=3.0)
    assert pipe.turns == ["turn_001_question", "turn_002_question"]
    assert record == {"turn": "turn_002_question"} and pipe.gesture.ducks == [True, False]


def test_cutting_in_without_going_on_ends_the_exchange(room):
    record, pipe, _, _ = room([(LOUD, 0.6), (QUIET, 0.65), (ECHO, 1.0), (rms_of(-18), 0.8)], speak_s=3.0, wait_s=0.5)
    assert record is not None and pipe.gesture.ducks == [True, False]


def test_a_pause_in_the_question_is_one_turn(room):
    record, pipe, _, _ = room([(LOUD, 0.6), (QUIET, 0.42), (LOUD, 0.6)], think_s=0.8)
    assert pipe.turns == ["turn_001_question"] * 2 and pipe.calls[1] > pipe.calls[0] + 0.6 * 16000
    assert record == {"turn": "turn_001_question"}


def test_a_cough_is_not_a_question(room):
    record, pipe, _, _ = room([(LOUD, 0.4), (QUIET, 0.8), (LOUD, 0.6)], skip=1)
    assert pipe.turns == ["turn_001_question"] * 2 and record == {"turn": "turn_001_question"}


def test_no_language_model_and_buttons_and_ctrl_c(room):
    with pytest.raises(RuntimeError, match="no network"):
        room([(LOUD, 0.6)], error=ConnectionError("no network"))
    assert room([], wait_s=30, stop=lambda: True)[0] is None
    token = CancelToken()
    threading.Timer(1.6, token.set, ("quit",)).start()
    record, _, _, _ = room([(LOUD, 0.6)], speak_s=20, token=token)
    assert record is None or record["interrupted"]["reason"] == "quit"


def test_reminders_and_warming(room):
    _, pipe, _, q = room([], wait_s=0.1, reminder="ASIDE")
    assert pipe.llm.cfg["turn_reminder"] == "ASIDE"
    q.prepare()
    q.prepare()  # still warm
    time.sleep(0.05)
    assert pipe.turns == ["warm"]
