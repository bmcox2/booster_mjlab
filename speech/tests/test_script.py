"""speech/present/{script,voice,write,rehearse}.py (presentation_plan.md P3a). No network: fake voice, fake Claude."""

import json
import threading

import numpy as np
import pytest
from PIL import Image

from speech import context
from speech.present import rehearse as r
from speech.present import script as s
from speech.present import write as w
from speech.present.claude import ClaudeError
from speech.present.deck import Deck, Slide
from speech.present.voice import CachedTTS
from speech.streaming import Chunker, stream_reply
from speech.timing import TurnTimer
from speech.tts import SAMPLE_RATE, CloudError

TEXT = """# Test: script
<!-- a note
over two lines -->

## 1 · Hello   (30 s, mark A)
{wave} Hi everyone, I'm Talos.
(opt) Nice room, I imagine.
{walk:B} {slide:next} So, my body.

## 2 · Body   (30 s, mark B)
{point:screen} This is a Booster K1.   <!-- check -->
Any questions?

## Closing   (after the questions)
{wave:long} Bye!
"""

STOCK = [context.strip(x) for x in s.stock_lines().values()]  # said around the script, so voiced with it


@pytest.fixture
def deck(tmp_path):
    (tmp_path / "slides").mkdir()
    slides = []
    for n, title in enumerate(("Hello", "Body"), 1):
        Image.new("RGB", (1920, 1080), "white").save(tmp_path / f"slides/{n:02d}.png")
        slides.append(Slide(n, title, "text", f"note {n}", f"slides/{n:02d}.png", 10.0))
    return Deck("Test", 20.0, slides, {}, dir=tmp_path)


class FakeTTS:
    """0.4 s per word, padded with silence like a real engine."""

    def __init__(self, fail=()):
        self.texts, self.fail = [], fail

    def synthesize(self, text, voice=None):
        self.texts.append(text)
        if text in self.fail:
            raise CloudError("HTTP 402: no credit")
        words = text.split()
        audio = np.concatenate([np.zeros(2400), np.full(int(0.4 * len(words) * SAMPLE_RATE), 0.25), np.zeros(4800)])
        return audio.astype(np.float32), {"text": text, "voice": "v", "engine": "cartesia", "synthesize_seconds": 0.1,
                                          "words": [{"word": x, "start": 0.1 + 0.4 * i, "end": 0.5 + 0.4 * i}
                                                    for i, x in enumerate(words)]}


class FakeKokoro(FakeTTS):
    def synthesize(self, text, voice=None):
        audio, info = super().synthesize(text)
        return audio, {**info, "engine": "kokoro"}


CFG = {"tts": {"engine": "cartesia", "cartesia": {"voice": "v", "model": "m", "timeout_s": 3}},
       "stream": {"first_min_words": 2, "min_words": 6, "max_words": 25, "sentence_pause_ms": 300, "clause_pause_ms": 150},
       "character": {"card": "character/talos.md", "facts": "character/talos_facts.md"}}


# --- script.md ---


def test_parse():
    script = s.parse(TEXT)
    assert [(x.n, len(x.lines)) for x in script.sections] == [(1, 3), (2, 2), (0, 1)]
    assert script.slides[0].lines[1] == s.Line("Nice room, I imagine.", optional=True)
    assert script.slides[1].lines[0].text == "{point:screen} This is a Booster K1."


def test_round_trip(deck):
    script = s.parse(TEXT)
    text = s.render(script, deck, "written by a test")
    assert s.parse(text) == script
    assert "## 1 · Hello   (10 s, mark A)" in text and "## 2 · Body   (10 s, mark B)" in text  # after {walk:B}


@pytest.mark.parametrize("text, message", [
    ("Hi.\n## 1 · A\nx", "line 1: text before"), ("## 1 · A\nx\n## 1 · B\ny", "line 3: slide 1 is there twice"),
    ("<!-- a\nb -->\n## Intro\nx", "line 3: expected"), ("## 1 · A\nx\n## 3 · C\ny", "numbered"), ("", "numbered")])
def test_parse_says_what_is_wrong(text, message):
    with pytest.raises(s.ScriptError, match=message):
        s.parse(text)


def test_replace_section_keeps_everything_else(deck):
    new = s.replace_section(TEXT, s.Section(1, [s.Line("New {slide:next} words.")]), deck)
    before, after = TEXT.index("## 1"), TEXT.index("## 2")
    assert new.startswith(TEXT[:before] + "## 1 · Hello   (10 s, mark A)\nNew {slide:next} words.\n\n")
    assert new.endswith(TEXT[after:])
    last = s.replace_section(TEXT, s.Section(0, [s.Line("Bye now.")]), deck)
    assert last == TEXT[:TEXT.index("## Closing")] + "## Closing   (after the questions)\nBye now.\n"


# --- pieces ---


def test_stage_tags_are_known_and_never_spoken():
    text = "{slide:next} a {slide:12} b {look:screen} c {turn:audience} d {walk:B} e {point:screen} f {walk:12} g {slide:x} h"
    clean, tags = context.extract(text)
    assert clean == "a b c d e f g h"
    assert [t["tag"] for t in tags if "dropped" in t] == ["walk:12", "slide:x"]


def test_hard_break_leaves_normal_replies_alone():
    def run(parts):
        ch = Chunker(2, 6, 25)
        return [c for p in parts for c in ch.feed(p)] + ch.flush()

    text = "Hi there, I'm Talos. This is a longer sentence, with a comma. Bye."
    assert run(list(text)) == ["Hi there,", "I'm Talos. This is a longer sentence,", "with a comma. Bye."]
    assert run(["Hi.\fA line of its own, whole.\f", "Bye."]) == ["Hi.", "A line of its own, whole.", "Bye."]


class ScriptModel:
    """The LLM's side of stream_reply for a script (what P3b's ScriptedModel will do)."""

    def __init__(self, lines):
        self.text = s.play_text(lines)

    def reply(self, messages, on_text):
        for i in range(0, len(self.text), 7):  # in arbitrary bits, like a stream
            on_text(self.text[i:i + 7])
        return {"text": self.text, "first_token_seconds": 0, "first_sentence_seconds": 0, "total_seconds": 0}


def test_the_talk_plays_exactly_the_rehearsed_pieces(deck, tmp_path):
    lines = [s.Line("{wave} Hi everyone, I'm Talos, and this one has commas, two of them. {emph}"), s.Line("Short."),
             s.Line("(aside)", True), s.Line("{nod}"), s.Line("The end, " + "and so on " * 12 + "really.")]
    tts = CachedTTS(tmp_path / "tts_cache", CFG["tts"], FakeTTS())
    r.voice_missing(tts, [t for t, _ in s.pieces(lines)])
    timed = r.time_talk(s.Script([s.Section(1, lines)], s.Section(0)), deck, CFG["stream"], tts)
    tts.misses = 0
    _, audio, info = stream_reply(ScriptModel(lines), tts, [], TurnTimer(), s.stream_config(CFG["stream"]), None,
                                  SAMPLE_RATE, print_text=False)
    assert [c["text"] for c in info["chunks"]] == [x["text"] for x in timed["sections"][0]["lines"]]
    assert [c["audio_seconds"] for c in info["chunks"]] == [x["seconds"] for x in timed["sections"][0]["lines"]]
    assert [[t["tag"] for t in c["tags"]] for c in info["chunks"]] == [[t["tag"] for t in tags] for _, tags in s.pieces(lines)]
    assert tts.misses == 0


def test_dropping_an_optional_line_changes_no_other_piece():
    lines = s.parse(TEXT).slides[0].lines
    everything = [t for t, _ in s.pieces(lines)]
    assert [t for t, _ in s.pieces([x for x in lines if not x.optional])] == [everything[0], everything[2]]


# --- checks ---


def test_check(deck):
    assert s.check(s.parse(TEXT), deck) == []
    bad = s.parse("## 1 · A\n{jump} Hi *all*.\n(opt) {slide:next} Next.\n{slide:next} Go. {emph}\n## 2 · B\n{slide:next} "
                  + "w " * 40 + "\n## 3 · C\nx {wave\n## Closing\n")
    found = "\n".join(s.check(bad, deck))
    for part in ("3 slides, the deck 2", "unknown tag {jump}", "'*' can't be spoken", "on an (opt) line", "2 {slide:next}",
                 "{emph} has no word", "slide 2: 40 words", "slide 3: a broken tag",
                 "closing: nothing to say"):
        assert part in found, part


def test_check_missing_and_extra_slide_change(deck):
    text = TEXT.replace("{slide:next} ", "").replace("Any questions?", "{slide:next} Any questions?")
    found = s.check(s.parse(text), deck)
    assert len(found) == 2 and "slide 1: no {slide:next}" in found[0] and "there is no next slide" in found[1]


def test_dropped_tags():
    timed = [(0, "wave"), (3, "point:me"), (5, "emph"), (9, "point:screen"), (18, "point:screen"), (19.5, "wave"), (40, "wave")]
    assert [(t, tag) for t, tag, _ in s.dropped_tags(timed)] == [(3, "point:me"), (18, "point:screen"), (19.5, "wave")]


# --- voice cache ---


def test_voice_cache(tmp_path):
    fake = FakeTTS()
    tts = CachedTTS(tmp_path / "c", CFG["tts"], fake)
    audio, info = tts.synthesize("Hello there.")
    again, cached = tts.synthesize("Hello there.")
    assert len(fake.texts) == 1 and np.array_equal(audio, again) and cached["words"] == info["words"] and cached["cached"]
    other = {**CFG["tts"], "cartesia": {**CFG["tts"]["cartesia"], "voice": "w"}}
    assert not CachedTTS(tmp_path / "c", other, fake).has("Hello there.")
    slower = {**CFG["tts"], "cartesia": {**CFG["tts"]["cartesia"], "timeout_s": 9}}  # not part of the sound
    assert CachedTTS(tmp_path / "c", slower, fake).has("Hello there.")


def test_a_fallback_voice_is_not_kept(tmp_path):
    class Fallback(FakeTTS):
        def synthesize(self, text, voice=None):
            audio, info = super().synthesize(text)
            return audio, {**info, "engine": "kokoro", "fallback_reason": "x"}

    tts = CachedTTS(tmp_path / "c", CFG["tts"], Fallback())
    tts.synthesize("Hi.")
    assert not tts.has("Hi.")


# --- writer ---


def fake_ask(*answers):
    calls = []

    def ask(system, messages, schema, effort="high"):
        calls.append(json.loads(json.dumps(messages)))
        return answers[len(calls) - 1], 0.1

    return ask, calls


def lines(n, words):
    return {"n": n, "lines": [{"text": "word " * words, "optional": False}]}


def test_write_talk_asks_again_for_slides_far_off(deck):
    ask, calls = fake_ask({"slides": [lines(1, 28), lines(2, 60)], "closing": [{"text": "(opt) Bye.", "optional": False}]},
                          {"slides": [lines(2, 30)]})
    script, cost = w.write_talk(deck, "sys", {1: 28, 2: 28}, ask)
    assert [s.word_count(x.lines) for x in script.slides] == [28, 30] and cost == pytest.approx(0.2)
    assert script.closing.lines == [s.Line("Bye.", optional=True)]
    assert [m["role"] for m in calls[1]] == ["user", "assistant", "user"] and "Slide 2 has 60" in calls[1][2]["content"]
    assert [c["type"] for c in calls[0][0]["content"]] == ["image", "text", "image", "text", "text"]
    ask, calls = fake_ask({"slides": [lines(1, 28)], "closing": []})
    with pytest.raises(ClaudeError, match=r"wrote slides \[1\]"):
        w.write_talk(deck, "sys", {1: 28, 2: 28}, ask)


def test_write_slide_and_backup(deck):
    ask, calls = fake_ask({"slides": [lines(2, 5)]})
    section, _ = w.write_slide(deck, "sys", {1: 28, 2: 28}, TEXT, 2, "funnier", ask)
    assert section.n == 2 and "funnier" in calls[0][0]["content"][-1]["text"] and TEXT in calls[0][0]["content"][-1]["text"]
    deck.path("script.md").write_text(TEXT)
    assert w.backup(deck.path("script.md")).read_text() == TEXT


def test_speaking_rate_comes_from_the_rehearsal(deck):
    assert w.speaking_rate(deck, "cartesia") == w.WORDS_PER_S
    deck.path("rehearsal.json").write_text('{"words": 300, "seconds": 100, "engine": "cartesia"}')
    assert w.speaking_rate(deck, "cartesia") == 3.0
    assert w.speaking_rate(deck, "orpheus") == w.WORDS_PER_S  # measured with another voice


# --- rehearsal ---


def test_rehearse(deck):
    deck.path("script.md").write_text(TEXT)
    claim = {"slide": 1, "line": 2, "claim": "Nice room", "verdict": "unsupported", "why": "It can't see.", "fix": "cut it"}
    ask, calls = fake_ask({"claims": [claim]}, {"claims": []})
    tts = FakeTTS()
    result, text = r.rehearse(deck, CFG, tts=tts, ask=ask)
    assert sorted(tts.texts) == sorted(["Hi everyone, I'm Talos.", "Nice room, I imagine.", "So, my body.",
                                        "This is a Booster K1.", "Any questions?", "Bye!", *STOCK])
    first = result["sections"][0]
    # 11 words at 0.4 s, 3 pauses of 0.3 s, and the 60 ms the silence trimmer leaves around each piece
    assert first["seconds"] == pytest.approx(11 * 0.4 + 3 * (0.3 + 0.06), abs=0.05)
    assert first["flip_at"] == pytest.approx(first["lines"][2]["start"] + 0.02, abs=0.02)
    assert "unsupported" in text and "Nice room" in text and "| 1 · Hello |" in text
    r.rehearse(deck, CFG, tts=tts, ask=ask)
    assert len(tts.texts) == 6 + len(STOCK) and len(calls) == 1  # nothing changed: nothing paid for
    deck.path("script.md").write_text(TEXT.replace("Any questions?", "What would you like to know?"))
    _, text = r.rehearse(deck, CFG, tts=tts, ask=ask)
    assert tts.texts[6 + len(STOCK):] == ["What would you like to know?"] and len(calls) == 2 and "Nothing found." in text


def test_rehearse_without_voice_keeps_the_measured_times(deck):
    deck.path("script.md").write_text(TEXT)
    deck.path("rehearsal.json").write_text('{"words": 1}')
    result, text = r.rehearse(deck, CFG, voice=False, facts=False)
    assert "guessed" in text and result["words"] == 18
    assert json.loads(deck.path("rehearsal.json").read_text()) == {"words": 1, "facts": {}}


def test_failed_voice_and_failed_fact_check(deck, monkeypatch):
    monkeypatch.setattr(r.time, "sleep", lambda s: None)
    deck.path("script.md").write_text(TEXT)

    def offline(*args, **kw):
        raise ClaudeError("can't reach Claude")

    _, text = r.rehearse(deck, CFG, tts=FakeTTS(), ask=offline)
    assert "**Not checked:** can't reach Claude" in text
    deck.path("script.md").write_text(TEXT.replace("Bye!", "Goodbye!"))
    fake, (ask, calls) = FakeTTS(fail={"Goodbye!"}), fake_ask({"claims": []})
    with pytest.raises(CloudError, match="Goodbye!.*HTTP 402"):
        r.rehearse(deck, CFG, tts=fake, ask=ask)
    assert fake.texts == ["Goodbye!"]  # not tried again: a used-up credit doesn't come back
    r.rehearse(deck, CFG, tts=FakeTTS(), ask=ask)
    assert len(calls) == 1  # the fact check from the failed run was kept


def test_draft_with_another_voice(deck):
    deck.path("script.md").write_text(TEXT)
    result, text = r.rehearse(deck, CFG, facts=False, engine="kokoro", tts=FakeKokoro())
    assert result["engine"] == "kokoro" and "A draft" in text and "talk uses cartesia" in text
    fake = FakeTTS()
    _, text = r.rehearse(deck, CFG, facts=False, tts=fake)
    assert len(fake.texts) == 6 + len(STOCK) and "A draft" not in text  # the draft's audio isn't used for the talk
    assert threading.active_count() < 10
