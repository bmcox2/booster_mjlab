"""Context tags: parsing, carrying across pieces, timing, and the whole streamed reply.

    cd speech && uv run --with pytest pytest tests -q
"""

import numpy as np

from speech import context
from speech.streaming import Chunker, stream_reply


def test_extract_positions_and_unknown():
    clean, tags = context.extract("{mood:happy} Oh, {wave} hi there! I'm {bogus} Talos.")
    assert clean == "Oh, hi there! I'm Talos."
    assert tags[0] == {"tag": "mood:happy", "word": 0}
    assert tags[1] == {"tag": "wave", "word": 1}
    assert tags[2]["dropped"] == "unknown" and tags[2]["word"] == 4
    assert "{" not in clean and "}" not in clean


def test_tag_inside_word_and_stray_braces():
    clean, tags = context.extract("pro{emph}grammed to {go")
    assert clean == "programmed to go"
    assert tags == [{"tag": "emph", "word": 0}]


def test_carry_tag_to_next_piece():
    c = context.TagCarry()
    assert c.take("Hello there {wave}") == ("Hello there", [])
    clean, tags = c.take("friend, nice day.")
    assert tags == [{"tag": "wave", "word": 0}]


def test_timed_uses_engine_words():
    clean, tags = context.extract("Because it was {emph} programmed to.")
    words = [{"word": w, "start": 0.2 * i, "end": 0.2 * i + 0.15} for i, w in enumerate(["Because", "it", "was", "programmed", "to."])]
    t = context.timed(tags, clean, words)
    assert t == [{"tag": "emph", "word": 3, "text": "programmed", "start": 0.6000000000000001, "end": 0.7500000000000001}]


def test_align_skips_engine_punctuation():
    words = "Don't worry, it's 3 o'clock.".split()
    engine = [{"word": w} for w in ["Don't", "worry", ",", "it's", "3", "o'clock", "."]]
    assert context.align(words, engine) == [0, 1, 3, 4, 5]


def test_chunker_ignores_tags_in_word_counts():
    ch = Chunker(first_min_words=2, min_words=6, max_words=25)
    assert ch.feed("{mood:happy} Oh, ") == []  # one real word: not enough for the first piece
    assert ch.feed("{wave} hi there! ") == ["{mood:happy} Oh, {wave} hi there!"]


class FakeLLM:
    def __init__(self, text):
        self.text = text

    def reply(self, messages, on_text=None):
        for piece in self.text.split(" "):
            on_text(piece + " ")
        return {"text": self.text, "first_token_seconds": 0.01, "first_sentence_seconds": 0.02, "total_seconds": 0.03}


class FakeTTS:
    def __init__(self):
        self.said = []

    def synthesize(self, text):
        self.said.append(text)
        words = [{"word": w, "start": 0.1 + 0.3 * i, "end": 0.35 + 0.3 * i} for i, w in enumerate(text.split())]
        audio = np.full(int(24000 * (0.3 * len(words) + 0.2)), 0.1, np.float32)
        return audio, {"voice": "fake", "words": words, "synthesize_seconds": 0.0}


class FakePlayer:
    latency = 0.0

    def __init__(self):
        self.started_at, self.underrun_s, self.ended_at = {}, 0.0, None

    def begin(self):
        pass

    def add(self, audio, index):
        import time
        self.started_at[index] = time.monotonic()

    def finish(self):
        pass

    def wait(self):
        pass


class FakeTimer:
    t0 = 0.0

    def __init__(self):
        self.extra = {}

    def mark(self, *a):
        pass


def test_stream_reply_strips_and_sends_tags():
    text = "{mood:happy} Oh, {wave} hi there! Why did the robot go on vacation? It needed to {emph} recharge."
    tts, events = FakeTTS(), []
    reply, audio, info = stream_reply(FakeLLM(text), tts, [], FakeTimer(),
                                      {"first_min_words": 2, "min_words": 6, "max_words": 25}, FakePlayer(), 24000,
                                      print_text=False, on_event=lambda k, d: events.append((k, d)))
    assert all("{" not in s and "}" not in s for s in tts.said)
    assert reply["text"] == "Oh, hi there! Why did the robot go on vacation? It needed to recharge."
    assert reply["tagged_text"] == text and reply["mood"] == "happy" and info["mood"] == "happy"
    begin = next(d for k, d in events if k == "begin")
    assert begin["mood"] == "happy" and begin["tags"] == [{"tag": "wave", "word": 1}] and "{" not in begin["text"]
    sent = [t for k, d in events if k == "piece" for t in d["tags"]]
    assert [t["tag"] for t in sent] == ["wave", "emph"]
    assert [t["text"] for t in sent] == ["hi", "recharge."]
    assert all("start" in t and "end" in t for t in sent)


def test_markers_are_never_spoken_but_voice_directions_are_kept():
    """2026-12-08: the model replied "[unclear]" and the voice said "unclear"."""
    assert context.extract("[unclear]") == ("", [])
    clean, tags = context.extract('[interrupted: they heard only up to "...a small"] Sure, {wave} hi.')
    assert clean == "Sure, hi." and tags == [{"tag": "wave", "word": 1}]
    assert context.strip("[cheerful] Hello there!") == "[cheerful] Hello there!"  # Orpheus voice direction stays


def test_chunker_never_cuts_inside_brackets():
    ch = Chunker(first_min_words=2, min_words=6, max_words=25)
    assert ch.feed('[interrupted: they heard, up to "...x"] ') == []  # its ":" and "," are not places to cut
    assert ch.feed("Okay, so here we go. ") == ['[interrupted: they heard, up to "...x"] Okay, so here we go.']


def test_reply_that_is_only_a_marker_says_sorry():
    tts, events = FakeTTS(), []
    reply, audio, info = stream_reply(FakeLLM("[unclear]"), tts, [], FakeTimer(),
                                      {"first_min_words": 2, "min_words": 6, "max_words": 25}, FakePlayer(), 24000,
                                      print_text=False)
    assert tts.said == ["Sorry, what was that?"] and reply["text"] == "Sorry, what was that?"

