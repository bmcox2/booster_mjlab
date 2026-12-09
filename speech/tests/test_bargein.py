"""Barge-in, B1 (notes/plans/barge_in_plan.md): cancelling a reply part-way.

    cd speech && uv run --with pytest pytest tests -q
"""

import collections
import json
import threading
import time

import numpy as np

from speech.cancel import CancelToken
from speech.llm import StreamingModel, interrupted_note, pending_note, session_history, whole_sentences
from speech.streaming import Player, heard_text, stream_reply

RATE = 24000
BLOCK = 480


def test_token_runs_callbacks_once():
    t, calls = CancelToken(), []
    t.on_set(lambda tok: calls.append(("a", tok.reason)))
    assert t.set("key") and not t.set("again")
    t.on_set(lambda tok: calls.append(("b", tok.reason)))  # registered late: runs at once
    assert calls == [("a", "key"), ("b", "key")] and t.at is not None


def player() -> Player:
    """A Player without a sound card: the test calls its audio callback by hand."""
    p = Player.__new__(Player)
    p.sample_rate, p.chunks, p.done, p.latency = RATE, collections.deque(), threading.Event(), 0.0
    p.levels, p.recording, p.reference = collections.deque(maxlen=500), None, None
    p.begin()
    return p


def block(p: Player) -> np.ndarray:
    out = np.zeros((BLOCK, 1), np.float32)
    p._callback(out, BLOCK, None, None)
    return out[:, 0]


def test_player_cancel_fades_and_counts_what_played():
    p = player()
    p.add(np.full(RATE, 0.5, np.float32), 0)
    p.add(np.full(RATE, 0.5, np.float32), 1)
    for _ in range(3):
        assert np.allclose(block(p), 0.5)
    p.cancel()
    fade = block(p)
    assert fade[0] == 0.5 and fade[-1] == 0.0 and np.all(np.diff(fade) <= 0)  # 20 ms ramp down, no click
    assert p.done.is_set() and p.cut_sample == 4 * BLOCK
    assert not block(p).any() and not p.chunks  # silent afterwards; the queue is dropped
    p.begin()  # the next reply plays normally
    p.add(np.full(BLOCK, 0.5, np.float32), 0)
    assert np.allclose(block(p), 0.5)


def test_player_gain_ramps():
    p = player()
    p.add(np.full(RATE, 1.0, np.float32), 0)
    p.set_gain(0.3)
    ramp = block(p)
    assert ramp[0] == 1.0 and abs(ramp[-1] - 0.3) < 1e-6
    assert np.allclose(block(p), 0.3)


def chunk(index, text, start_s, words):
    """A voiced piece: words = [(start, end)] seconds into the piece."""
    return {"index": index, "text": text, "start_sample": round(start_s * RATE), "audio": np.zeros(RATE, np.float32),
            "info": {"words": [{"word": w, "start": a, "end": b} for w, (a, b) in zip(text.split(), words)]}}


def test_heard_text_stops_at_the_cut():
    chunks = [chunk(0, "Sure, here's one.", 0.0, [(0.0, 0.3), (0.3, 0.6), (0.6, 0.9)]),
              chunk(1, "Why did the robot cross", 1.0, [(0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.9), (0.9, 1.2)])]
    assert heard_text(chunks, 0.5, RATE) == "Sure, here's"  # "here's" middle at 0.45
    assert heard_text(chunks, 1.55, RATE) == "Sure, here's one. Why did the"
    assert heard_text(chunks, 0.2, RATE) == "Sure,"  # middle 0.15
    assert heard_text(chunks, 0.1, RATE) == ""
    assert heard_text(chunks, 9.0, RATE) == "Sure, here's one. Why did the robot cross"


class SlowLLM:
    """Streams one word every 10 ms and stops when cancelled (like StreamingModel.reply)."""

    def __init__(self, text):
        self.text = text

    def reply(self, messages, on_text=None, cancel=None):
        sent = []
        for w in self.text.split(" "):
            if cancel is not None and cancel.is_set():
                return {"text": " ".join(sent), "cancelled": True, "first_token_seconds": 0.0,
                        "first_sentence_seconds": 0.0, "total_seconds": 0.0}
            on_text(w + " ")
            sent.append(w)
            time.sleep(0.01)
        return {"text": self.text, "first_token_seconds": 0.01, "first_sentence_seconds": 0.02, "total_seconds": 0.03}


class FakeTTS:
    def __init__(self):
        self.said = []

    def synthesize(self, text):
        self.said.append(text)
        words = [{"word": w, "start": 0.3 * i, "end": 0.3 * i + 0.25} for i, w in enumerate(text.split())]
        return np.full(int(RATE * 0.3 * len(words)), 0.1, np.float32), {"voice": "fake", "words": words,
                                                                       "synthesize_seconds": 0.0}


class CuttingPlayer:
    """Plays instantly; cancel() cuts after 0.5 s of the reply (as if the person spoke then)."""
    latency = 0.0

    def __init__(self):
        self.started_at, self.underrun_s, self.ended_at, self.cut_sample = {}, 0.0, None, None

    def begin(self):
        pass

    def add(self, audio, index):
        self.started_at[index] = time.monotonic()

    def cancel(self):
        self.cut_sample, self.ended_at = round(0.5 * RATE), time.monotonic()

    def finish(self):
        pass

    def wait(self):
        pass


class Timer:
    t0 = 0.0

    def __init__(self):
        self.extra, self.events = {}, {}

    def mark(self, name, at=None):
        self.events[name] = at


def test_stream_reply_cancel_keeps_only_what_was_heard():
    text = "Okay, so once upon a time there was a robot. It lived in a lab and talked all day long."
    token, events, tts = CancelToken(), [], FakeTTS()

    def on_event(kind, data):
        events.append(kind)
        if kind == "piece" and data["index"] == 0:
            threading.Timer(0.02, token.set, args=("key",)).start()

    reply, audio, info = stream_reply(SlowLLM(text), tts, [], Timer(),
                                      {"first_min_words": 2, "min_words": 6, "max_words": 25}, CuttingPlayer(), RATE,
                                      print_text=False, on_event=on_event, cancel=token)
    assert reply["interrupted"]["reason"] == "key" and info["interrupted_at_s"] == 0.5
    assert reply["interrupted"]["heard_text"] == "Okay, so"  # 0.5 s: "Okay," (middle 0.125) and "so" (0.425); not "once"
    assert reply["full_text"].startswith("Okay, so once") and len(reply["full_text"]) < len(text)  # LLM stopped early
    assert reply["text"] == whole_sentences(reply["full_text"], "Okay, so") and "..." not in reply["text"]
    assert "cancel" in events and events.index("cancel") > events.index("piece")
    assert len(tts.said) <= 2  # nothing voiced after the cut (one piece may have been in flight)


def test_streaming_model_closes_its_stream_on_cancel():
    closed = []

    class Model(StreamingModel):
        def _stream(self, messages):
            try:
                for i in range(100):
                    yield f"word{i} "
            finally:
                closed.append(True)

    token, got = CancelToken(), []

    def on_text(piece):
        got.append(piece)
        if len(got) == 3:
            token.set("test")

    out = Model({"provider": "x", "model": "y"}).reply([], on_text, cancel=token)
    assert out["cancelled"] and len(got) == 3 and closed == [True]  # no retry, connection closed at once


def test_history_keeps_whole_sentences_and_notes_the_cut(tmp_path):
    """2026-12-08: history replies ending mid-sentence or in "..." made the model end later stories the same way."""
    turns = [("Tell me a story.", {"text": "Once upon a time there was a robot.",
                                    "full_text": "Once upon a time there was a robot. It loved to",
                                    "interrupted": {"reason": "barge-in", "heard_text": "Once upon a time there was"}}),
             ("Wait, what?", {"text": "", "interrupted": {"reason": "merge", "heard_text": ""}}),  # cut before audio
             ("Wait, what was its name?", {"text": "Its name was Bolt."})]
    for n, (said, reply) in enumerate(turns, 1):
        turn = tmp_path / f"turn_{n:02d}"
        turn.mkdir()
        (turn / "transcript.json").write_text(json.dumps({"text": said}))
        (turn / "reply.json").write_text(json.dumps(reply))
    note = interrupted_note("Once upon a time there was")
    assert note == '[interrupted: they heard only up to "...Once upon a time there was"] '
    assert pending_note(tmp_path / "turn_02") == note  # the message right after the cut gets the note
    assert session_history(tmp_path / "turn_04") == [
        {"role": "user", "content": "Tell me a story."},
        {"role": "assistant", "content": "Once upon a time there was a robot."},  # whole sentences, no "..."
        {"role": "user", "content": note + "Wait, what was its name?"},       # turn 2 (merged) left out
        {"role": "assistant", "content": "Its name was Bolt."}]
    assert pending_note(tmp_path / "turn_04") == ""


def test_whole_sentences():
    full = "Sure! An old keeper named Marta lived on a cliff. Every night she climbed the stairs. Then"
    assert whole_sentences(full, "Sure! An old keeper") == "Sure! An old keeper named Marta lived on a cliff."
    assert whole_sentences(full, "Sure! An old keeper named Marta lived on a cliff. Every") == full[:full.index("Then")].strip()
    assert whole_sentences("Once upon a time, a small", "Once upon") == "Once upon"  # no whole sentence yet
    assert whole_sentences(full, "Sure! An old keeper named Marta lived on a cliff. Every night she climbed the stairs. Th") \
        == full[:full.index("Then")].strip()  # cut in an unfinished sentence: up to the last whole one
