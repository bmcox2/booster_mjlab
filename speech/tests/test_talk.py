"""speech/present/talk.py (presentation_plan.md P3b): a whole talk with a fake voice, a silent speaker, no network.

Real time, but tiny: a word takes 60 ms, the breath between slides 100 ms."""

import json
import threading
import time

import numpy as np
import pytest

from speech.present import run, talk as t
from speech.present import script as s
from speech.present.deck import Deck, Slide
from speech.present.viewer import SlideServer, TalkLog
from speech.present.voice import CachedTTS
from speech.streaming import Player
from speech.tts import SAMPLE_RATE

WORD, BREATH, PAUSE = 0.06, 0.1, 0.1
STREAM = {"first_min_words": 2, "min_words": 6, "max_words": 25, "sentence_pause_ms": 1000 * PAUSE, "clause_pause_ms": 50}
STOCK = {"hand_up": "Yes? A question?", "nobody": "No? Okay.", "back": "Where was I?", "later": "Questions at the end.",
         "skip": "I'll skip {slide:next} this one.", "nudge": "Don't be shy.", "more": "Anyone else?", "offline": "Can't reach my model."}
TEXT = """## 1
{wave} Hi everyone, I'm Talos.
(opt) An extra line here.
{slide:next} So, my body.
## 2
One two three four five.
(opt) Six seven eight nine ten.
Now we {slide:next} go on.
## 3
This is the very last slide.
Any questions?
## Closing
Bye bye!
"""


class FakeTTS:
    def synthesize(self, text, voice=None):
        words = text.split()
        audio = np.full(round(WORD * len(words) * SAMPLE_RATE), 0.25, np.float32)
        return audio, {"text": text, "voice": "v", "engine": "kokoro", "synthesize_seconds": 0.0,
                       "words": [{"word": x, "start": WORD * i, "end": WORD * (i + 1)} for i, x in enumerate(words)]}


class FakeGesture:
    def __init__(self):
        self.events, self.styles = [], []

    def style(self, body):
        self.styles.append(body["name"])

    def start_turn(self, turn):
        self.turn = turn.name

    def live_event(self, kind, data):
        self.events.append((kind, self.turn, data, time.monotonic()))


class FakeQuestions:
    """Someone asks `n` questions, then nobody does. n = a list: whether someone asks, each time Talos listens."""

    aside = "Slide {n}, {title}."

    def __init__(self, n=0, error=None, wait=0.1):
        self.asks = iter(n if isinstance(n, list) else [True] * n)
        self.error, self.wait, self.reminders, self.waits, self.prepared = error, wait, [], [], 0

    def prepare(self):
        self.prepared += 1

    def ask(self, new_turn, reminder, wait_s, stop, token):
        self.reminders.append(reminder)
        self.waits.append(wait_s)
        end = time.monotonic() + self.wait
        while time.monotonic() < end:
            if stop():
                return None
            time.sleep(0.01)
        if self.error:
            raise self.error
        return {"reply_audio_seconds": 1.0, "turn": new_turn().name} if next(self.asks, False) else None


class Stage:
    """One talk, its log, and buttons pressed while given lines are being said."""

    def __init__(self, tmp_path, text=TEXT, budgets=(5, 5, 5), optional=(), questions=None, delete=None, qa=None):
        (tmp_path / "slides").mkdir()
        slides = [Slide(n, f"S{n}", "", "", f"slides/{n}.png", float(b), optional=n in optional)
                  for n, b in enumerate(budgets, 1)]
        self.deck = Deck("Test", float(sum(budgets)), slides, {}, dir=tmp_path)
        self.path = tmp_path / "run" / "talk.jsonl"
        self.log = TalkLog(self.path)
        self.server = SlideServer(self.deck, port=0, lead_s=0.01, log=self.log)
        self.tts = CachedTTS(tmp_path / "tts_cache", {"engine": "kokoro", "voice": "v"}, FakeTTS())
        self.player = Player(None, SAMPLE_RATE, audio_cfg={"speaker_output": "silent"})
        self.gesture = FakeGesture()
        self.states = []
        script = s.parse(text)
        for line in [*(x for sec in script.sections for x in sec.lines), *map(s.Line, STOCK.values())]:
            for piece, _ in s.pieces([line]):
                self.tts.synthesize(piece)
        self.tts.misses = 0
        self.talk = t.Talk(self.deck, script, self.server, self.tts, self.player, self.gesture, STREAM, self.path.parent,
                           STOCK, questions, self.log, breath_s=BREATH, qa_cfg=qa,
                           styles={"talk": {"name": "presenter"}, "qa": {"name": "qa"}})
        if delete:
            self.tts.path(delete).unlink()
        update = self.server.update

        def spy(state=None, line=None):
            if state and (not self.states or self.states[-1] != state):
                self.states.append(state)
            update(state, line)

        self.server.update = spy

    def give(self, presses=(), **kw):
        """Run the talk. presses: [(a line, a button)] pressed 30 ms after that line (or log event)."""
        todo = list(presses)

        def press():
            seen = 0
            while todo:
                events = self.events()
                for e in events[seen:]:
                    seen += 1
                    if todo and todo[0][0] in (e.get("line"), e["event"]):
                        time.sleep(0.03)
                        for button in todo.pop(0)[1].split():
                            self.server.command(button)
                        break
                time.sleep(0.005)

        threading.Thread(target=press, daemon=True).start()
        self.result = self.talk.run(wait=False, **kw)
        assert not todo, f"never pressed: {todo}"
        return self.result

    def events(self, kind=None):
        out = [json.loads(x) for x in self.path.read_text().splitlines() if x.endswith("}")] if self.path.exists() else []
        return [e for e in out if kind in (None, e["event"])]

    @property
    def said(self):
        return [e["line"] for e in self.events("line")]

    def close(self):
        self.player.close()
        self.server.close()
        self.log.close()


@pytest.fixture
def stage(tmp_path):
    made = []

    def make(**kw):
        made.append(Stage(tmp_path, **kw))
        return made[-1]

    yield make
    for x in made:
        x.close()


ALL = ["Hi everyone, I'm Talos.", "An extra line here.", "So, my body.", "One two three four five.",
       "Six seven eight nine ten.", "Now we go on.", "This is the very last slide.", "Any questions?", "Bye bye!"]


def test_the_whole_talk_by_itself(stage):
    x = stage()
    r = x.give()
    assert x.said == ALL
    assert x.states == ["ready", "opening", "slide", "closing_talk", "closing", "done"]
    assert r["finished"] and r["touches"] == 0 and r["dropped_lines"] == 0 and x.tts.misses == 0 and x.server.slide == 3
    # the slides change on their word, and the body hears each piece before it plays, with nothing left to guess
    flips = x.events("flip_word")
    assert [(f["slide"], f["word"]) for f in flips] == [(2, "So,"), (3, "go")]
    assert all(abs(f["off_ms"]) < 45 for f in flips)
    assert not x.events("flip_missing")
    begins = [(d, at) for k, _, d, at in x.gesture.events if k == "begin"]
    pieces = [(d, at) for k, _, d, at in x.gesture.events if k == "piece"]
    assert len(begins) == 4 and all(d["pre_start"] is False for d, _ in begins)
    assert all(d["play_time"] - at > 0.8 * BREATH for d, at in pieces if d["index"] == 0)
    # the speaker was never empty in the middle of a slide, and the talk lasts what the rehearsal says
    expected = sum(WORD * len(line.split()) + PAUSE for line in ALL[:-1]) + 3 * BREATH
    assert r["gaps_s"] < 0.02 and expected < r["talk_s"] + 0.05 < expected + 0.6


def test_lines_are_handed_over_a_little_ahead_not_all_at_once(stage, monkeypatch):
    monkeypatch.setattr(t, "AHEAD_S", 0.25)
    x = stage()
    assert x.give()["gaps_s"] < 0.02 and x.said == ALL
    ahead = [d["play_time"] - at for k, _, d, at in x.gesture.events if k == "piece" and d["index"] > 0]
    assert 0.05 < min(ahead) and max(ahead) < 0.3


def test_turn_folders_replay_like_a_conversation(stage):
    x = stage()
    x.give()
    turns = sorted(x.path.parent.glob("turn_*"))
    assert [p.name for p in turns] == ["turn_001_slide_01", "turn_002_slide_02", "turn_003_slide_03", "turn_004_closing"]
    tts, timing = (json.loads((turns[0] / f"{f}.json").read_text()) for f in ("tts", "timing"))
    assert tts["pre_start"] is False and tts["chunks"][0]["start_sample"] == 0
    # the lead-in isn't in the audio: the first piece plays one breath after it was ready
    assert BREATH - 0.02 < tts["chunks"][0]["played_s"] - tts["chunks"][0]["ready_s"] < BREATH + 0.06
    assert timing["events"]["playback_start"] == pytest.approx(tts["chunks"][0]["played_s"], abs=0.002)


def test_pause_holds_between_sentences_and_resumes_at_the_next_line(stage):
    x = stage()
    x.give([(ALL[3], "pause"), ("paused", "resume")])
    assert x.said == ALL  # nothing cut, nothing twice
    assert x.states[2:5] == ["slide", "paused", "slide"]
    cut = json.loads((x.path.parent / "turn_002_slide_02" / "tts.json").read_text())
    assert cut["heard_text"] == ALL[3]
    voice_end = WORD * 5
    assert voice_end <= cut["interrupted_at_s"] <= voice_end + PAUSE  # in the pause after the sentence
    assert "cancel" in [k for k, turn, _, _ in x.gesture.events if turn == "turn_002_slide_02"]
    assert [f["slide"] for f in x.events("flip_word")] == [2, 3]


def test_pause_on_the_last_line_and_a_change_of_mind(stage):
    x = stage()
    x.give([(ALL[0], "pause resume"), (ALL[2], "pause"), ("paused", "resume")])
    assert x.said == ALL and x.states.count("paused") == 1
    assert x.server.slide == 3


def test_next_and_back(stage):
    x = stage()
    x.give([(ALL[0], "next"), (ALL[3], "back")])
    assert x.said == [ALL[0], ALL[3], *ALL]


def test_next_while_paused_shows_the_slide_at_once_and_starts_there(stage):
    x = stage()

    def press():
        while x.server.state != "paused":
            time.sleep(0.005)
        x.server.command("next")
        x.server.command("next")
        time.sleep(0.1)
        shown.append(x.server.slide)
        x.server.command("resume")

    shown = []
    threading.Thread(target=press, daemon=True).start()
    x.give([(ALL[0], "pause")])
    assert shown == [3] and x.said == [ALL[0], *ALL[6:]]


def test_late_drops_optional_lines_then_optional_slides(stage):
    x = stage(budgets=(0.8, 0.8, 0.8))  # everything takes ~3.1 s
    r = x.give()
    assert x.said == [line for line in ALL if line not in (ALL[1], ALL[4])] and r["dropped_lines"] == 2
    assert [e["plan"] for e in x.events("slide")][:2] == ["short", "short"]


def test_far_too_late_skips_an_optional_slide(stage):
    x = stage(budgets=(0.7, 0.5, 0.5), optional=(2,))
    r = x.give()
    assert x.said == [ALL[0], ALL[2], "I'll skip this one.", *ALL[6:]]
    assert r["skipped_slides"] == 1 and [f["slide"] for f in x.events("flip_word")] == [2, 3]


def test_a_question_in_the_middle(stage):
    q = FakeQuestions(1)
    x = stage(questions=q)
    x.give([(ALL[3], "hand_up")])
    i = x.said.index(ALL[3])
    assert x.said[i:i + 4] == [ALL[3], STOCK["hand_up"], STOCK["back"], ALL[4]]
    assert q.reminders == ["Slide 2, S2.", None, None] and x.states[2:5] == ["slide", "aside", "slide"]
    assert x.states[-3:] == ["qa", "closing", "done"] and x.result["answers"] == 1  # nobody asks at the end


def test_a_raised_hand_without_a_question_or_without_a_mic(stage):
    x = stage(questions=FakeQuestions(0))
    x.give([(ALL[3], "hand_up")])
    i = x.said.index(ALL[3])
    assert x.said[i + 1:i + 4] == [STOCK["hand_up"], STOCK["nobody"], ALL[4]]


def test_no_mic_means_questions_later(stage):
    x = stage()
    x.give([(ALL[3], "hand_up")])
    i = x.said.index(ALL[3])
    assert x.said[i + 1:i + 3] == [STOCK["later"], ALL[4]] and "qa" not in x.states


def test_questions_at_the_end(stage):
    q = FakeQuestions(3)
    x = stage(questions=q)
    assert x.give()["answers"] == 3 and x.said == [*ALL[:-1], STOCK["more"], ALL[-1]]
    assert q.waits == [6, 6, 6, 6, 8] and q.prepared == 2  # on the last slide, and (nothing to do by then) at the start
    # the body: from the room to whoever asks, and back for the goodbye; written down for replays
    assert x.gesture.styles == ["qa", "presenter"]
    styles = json.loads((x.path.parent / "styles.json").read_text())
    assert styles == {"turn_004_question": {"name": "qa"}, "turn_008_closing": {"name": "presenter"}}
    assert [e["turn"] for e in x.events("answer")] == ["turn_004_question", "turn_005_question", "turn_006_question"]


def test_nobody_asks_then_the_invitation_works_once(stage):
    x = stage(questions=FakeQuestions([False, True, False, True, False]))
    x.give()
    assert x.said == [*ALL[:-1], STOCK["nudge"], STOCK["more"], ALL[-1]] and x.result["answers"] == 2


def test_questions_run_out_of_time(stage):
    x = stage(questions=FakeQuestions(99, wait=0.2), qa={"max_s": 0.5})
    assert x.give()["answers"] == 3 and x.said == ALL and x.events("qa_time_up")


def test_end_stops_the_questions(stage):
    x = stage(questions=FakeQuestions(99, wait=0.3))
    r = x.give([("answer", "end")])
    assert r["answers"] == 1 and x.said[-1] == "Bye bye!"


def test_an_answer_that_fails_is_admitted(stage):
    x = stage(questions=FakeQuestions(1, error=ConnectionError("no network")))
    r = x.give()
    assert x.said[-2:] == [STOCK["offline"], "Bye bye!"] and r["finished"] and r["answers"] == 0


def test_qa_and_end_buttons_during_the_talk(stage):
    x = stage(questions=FakeQuestions(0))
    x.give([(ALL[0], "qa")])
    assert x.said == [ALL[0], STOCK["nudge"], "Bye bye!"] and "qa" in x.states


def test_end_goes_straight_to_the_closing(stage):
    x = stage(questions=FakeQuestions(0))
    x.give([(ALL[0], "end")])
    assert x.said == [ALL[0], "Bye bye!"] and "qa" not in x.states


def test_a_missing_slide_tag_still_changes_the_slide(stage):
    x = stage(text=TEXT.replace("{slide:next} So", "So"))
    x.give()
    assert [e["slide"] for e in x.events("flip_missing")] == [1] and x.said == ALL and x.server.slide == 3


def test_a_lost_line_is_voiced_live(stage):
    x = stage(delete=ALL[3])
    x.give()
    assert x.said == ALL and [e["text"] for e in x.events("cache_miss")] == [ALL[3]]


def test_a_line_that_cannot_be_voiced_does_not_end_the_talk(stage):
    x = stage(delete=ALL[3])

    class Dead:
        def synthesize(self, text, voice=None):
            raise OSError("no voice")

    x.tts._tts = Dead()
    r = x.give()
    assert r["finished"] and [e["text"] for e in x.events("not_voiced")] == [ALL[3]] and x.said[-1] == "Bye bye!"


def test_ctrl_c_goes_quiet_and_black(stage):
    x = stage()
    tick = x.server.commands.get

    def get(timeout=None):
        if ALL[3] in x.said:
            raise KeyboardInterrupt
        return tick(timeout=timeout)

    x.server.commands.get = get
    r = x.talk.run(wait=False)
    assert not r["finished"] and x.server.slide == 0 and x.said[-1] == ALL[3] and x.states[-1] == "done"
    assert x.player.done.is_set() and x.gesture.events[-2][0] == "cancel"


def test_start_button_and_first_slide(stage):
    x = stage()

    def press():
        for c in ("next", "start"):
            time.sleep(0.05)
            x.server.command(c)

    threading.Thread(target=press, daemon=True).start()
    r = x.talk.run()
    assert x.said == ALL[3:] and r["from_slide"] == 2 and r["touches"] == 0
    assert "late_s" in x.events("slide")[0] and r["dropped_lines"] == 0


def test_not_voiced_lists_script_and_stock_lines(tmp_path):
    tts = CachedTTS(tmp_path, {"engine": "kokoro", "voice": "v"}, FakeTTS())
    script = s.parse(TEXT)
    assert len(run.not_voiced(script, STOCK, tts)) == len(ALL) + len(STOCK)
    tts.synthesize("Bye bye!")
    assert "Bye bye!" not in run.not_voiced(script, STOCK, tts)
    assert set(s.stock_lines()) == set(STOCK)
