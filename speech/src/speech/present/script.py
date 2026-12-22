"""The talk's script, deck/<name>/script.md (presentation_plan.md P3a): what Talos says on each slide.

    ## 2 · My Body   (45 s, mark A)
    {look:screen} This is a Booster K1.
    (opt) I'm told I'm waist high.
    {slide:next} Now, how I learned to move.

    ## Closing
    {wave:long} Thanks for coming!

- One sentence per line. `(opt)` lines are dropped when the talk runs late. `{tags}` go right before their word
  (speech/context.py). `<!-- notes -->` are for people. "## Closing" is said after the questions.
- Each line is voiced as one piece. So editing a line re-voices only that line, dropping an optional line changes
  nothing else, and the rehearsal voices exactly the pieces the talk will play.
"""

import re
from dataclasses import dataclass, field

from speech import context
from speech.character import read_card
from speech.config import SPEECH_DIR
from speech.present.deck import Deck
from speech.streaming import HARD_BREAK, Chunker

HEADER = re.compile(r"^##[ \t]+(?:(\d+)\b[^\n]*|closing\b[^\n]*)$", re.I)
COMMENT = re.compile(r"<!--.*?-->", re.S)
OPTIONAL = re.compile(r"^\(\s*opt(?:ional)?\s*\)\s*", re.I)
UNSPEAKABLE = re.compile(r"[*_#`<>\[\]|~^=]|https?:|[\U0001F000-\U0001FAFF\u2600-\u27BF]")
FIRST_MARK = "A"
MAX_WORDS = 35  # longer lines are hard to say, and to stop in the middle of

# The body's rules for a talk, per time (C2 puts the same ones into `gesture live`, which still counts per reply)
NAMED = {"wave", "wave:long", "point:you", "point:me", "big", "arms_up", "point:screen"}
NAMED_GAP_S = 8.0  # one deliberate gesture per this many seconds
REPEAT_GAP_S = {"wave": 20.0, "wave:long": 20.0, "point:me": 20.0}  # the same one again
REPEAT_GAP_DEFAULT_S = 10.0


class ScriptError(Exception):
    """script.md can't be read; the message says where."""


@dataclass
class Line:
    text: str  # with its tags
    optional: bool = False


@dataclass
class Section:
    n: int  # slide number, 0 = closing
    lines: list[Line] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"slide {self.n}" if self.n else "closing"


@dataclass
class Script:
    slides: list[Section]
    closing: Section

    @property
    def sections(self) -> list[Section]:
        return [*self.slides, self.closing]


# --- the file ---


def parse(text: str) -> Script:
    sections: dict[int, Section] = {}
    current = None
    # notes are blanked, keeping their line breaks, so line numbers in messages stay right
    for number, raw in enumerate(COMMENT.sub(lambda m: "\n" * m[0].count("\n"), text).splitlines(), 1):
        line = " ".join(raw.split())
        if not line:
            continue
        if line.startswith("##"):
            match = HEADER.match(line)
            if not match:
                raise ScriptError(f"line {number}: expected '## <slide number> · title' or '## Closing', got '{line}'")
            n = int(match[1] or 0)
            if n in sections:
                raise ScriptError(f"line {number}: {Section(n).name} is there twice")
            current = sections[n] = Section(n)
        elif current is None:
            if not line.startswith("#"):
                raise ScriptError(f"line {number}: text before the first '## 1 · ...' header")
        else:
            words = OPTIONAL.sub("", line)
            current.lines.append(Line(words, optional=words != line))
    slides = [sections[n] for n in sorted(sections) if n]
    if [s.n for s in slides] != list(range(1, len(slides) + 1)) or not slides:
        raise ScriptError(f"slides must be numbered 1, 2, 3...: found {[s.n for s in slides]}")
    return Script(slides, sections.get(0, Section(0)))


def render_section(section: Section, deck: Deck, mark: str = FIRST_MARK) -> str:
    head = "## Closing   (after the questions)"
    if section.n:
        slide = deck.slides[section.n - 1]
        head = f"## {slide.n} · {slide.title or '(no title)'}   ({slide.budget_s:.0f} s, mark {mark})"
    return "\n".join([head, *(("(opt) " if x.optional else "") + x.text for x in section.lines)]) + "\n"


def render(script: Script, deck: Deck, written: str) -> str:
    marks = start_marks(script)
    return "\n".join([f"# {deck.title}: script\n<!-- {written}; edit freely, then rehearse again -->\n",
                      *(render_section(s, deck, marks[s.n]) for s in script.sections)])


def replace_section(text: str, section: Section, deck: Deck) -> str:
    """script.md with one section rewritten; everything else stays exactly as it was."""
    mark = start_marks(parse(text))[section.n]
    lines = text.splitlines(keepends=True)
    visible = COMMENT.sub(lambda m: "\n" * m[0].count("\n"), text).splitlines()
    heads = [(i, HEADER.match(line.strip())) for i, line in enumerate(visible) if line.strip().startswith("##")]
    for k, (start, match) in enumerate(heads):
        if match and int(match[1] or 0) == section.n:
            end = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
            tail = "\n" if end < len(lines) else ""
            return "".join(lines[:start]) + render_section(section, deck, mark) + tail + "".join(lines[end:])
    raise ScriptError(f"script.md has no {section.name}")


def start_marks(script: Script) -> dict[int, str]:
    """Where Talos stands when each section begins: at the last {walk:X} before it."""
    marks, here = {}, FIRST_MARK
    for section in script.sections:
        marks[section.n] = here
        for line in section.lines:
            for tag in context.extract(line.text)[1]:
                if tag["tag"].startswith("walk:") and "dropped" not in tag:
                    here = tag["tag"][5:].upper()
    return marks


def stock_lines() -> dict[str, str]:
    """What Talos says around the script ("Yes? You have a question?"): [lines] of character/modes/presenter.md."""
    return read_card(SPEECH_DIR / "character" / "modes" / "presenter.md")[0]["lines"]


# --- from lines to voiced pieces ---


def stream_config(cfg: dict) -> dict:
    """config.toml's [stream] for a script: a line is never cut (its audio is ready, so there's no wait to hide)."""
    return {**cfg, "first_min_words": 10**6, "min_words": 10**6, "max_words": 10**6}


def play_text(lines: list[Line]) -> str:
    """The lines as the text stream_reply takes, one piece per line."""
    return "".join(line.text + HARD_BREAK for line in lines)


def pieces(lines: list[Line]) -> list[tuple[str, list[dict]]]:
    """What stream_reply will voice for these lines: [(text, tags)], through the same chunker and tag handling."""
    cfg, carry, held, out = stream_config({}), context.TagCarry(), "", []
    chunker = Chunker(cfg["first_min_words"], cfg["min_words"], cfg["max_words"])
    for chunk in chunker.feed(play_text(lines)) + chunker.flush():
        chunk = f"{held} {chunk}".strip()
        held = "" if context.strip(chunk) else chunk  # only tags: they go out with the next words
        if not held:
            out.append(carry.take(chunk))
    return out


# --- checks ---


def word_count(lines: list[Line]) -> int:
    return sum(context.words_without_tags(line.text) for line in lines)


def check(script: Script, deck: Deck) -> list[str]:
    """Mistakes that would show on the day."""
    out = []
    if len(script.slides) != len(deck.slides):
        out.append(f"the script has {len(script.slides)} slides, the deck {len(deck.slides)}")
    for section in script.sections:
        name, last = section.name, section.n in (0, len(script.slides))
        if not section.lines:
            out.append(f"{name}: nothing to say")
            continue
        flips = 0
        for i, line in enumerate(section.lines):
            clean, tags = context.extract(line.text)
            short = f"'{' '.join(clean.split()[:6])}...'"
            words = clean.split()
            for t in tags:
                if "dropped" in t:
                    out.append(f"{name}: unknown tag {{{t['tag']}}} in {short}")
                elif t["word"] >= len(words) and i == len(section.lines) - 1:
                    out.append(f"{name}: {{{t['tag']}}} has no word after it, so nothing will happen")
                if t["tag"].startswith("slide:"):
                    flips += t["tag"] == "slide:next"
                    if line.optional:
                        out.append(f"{name}: {{{t['tag']}}} is on an (opt) line, which may be dropped")
                    elif t["tag"] != "slide:next":
                        out.append(f"{name}: {{{t['tag']}}} is only for questions, the talk uses {{slide:next}}")
            if not words:
                out.append(f"{name}: a line without words")
            if re.search(r"[{}]", context.TAG.sub("", line.text)):
                out.append(f"{name}: a broken tag in {short}")
            if bad := UNSPEAKABLE.search(context.TAG.sub("", line.text)):
                out.append(f"{name}: '{bad[0]}' can't be spoken, in {short}")
            if len(words) > MAX_WORDS:
                out.append(f"{name}: {len(words)} words in one line, split it: {short}")
        if last and flips:
            out.append(f"{name}: {{slide:next}}, but there is no next slide")
        elif not last and flips != 1:
            out.append(f"{name}: {flips or 'no'} {{slide:next}}, expected one"
                       + ("" if flips else " (the slide will change when its last line ends)"))
    return out


def dropped_tags(timed: list[tuple[float, str]]) -> list[tuple[float, str, str]]:
    """Which deliberate gestures the body will skip: [(time, tag, why)]. `timed` = (seconds into the talk, tag)."""
    out, last_named, last = [], -1e9, {}
    for t, tag in sorted(timed):
        if tag not in NAMED:
            continue
        repeat = REPEAT_GAP_S.get(tag, REPEAT_GAP_DEFAULT_S)
        if t - last_named < NAMED_GAP_S:
            out.append((t, tag, f"only {t - last_named:.0f} s after the gesture before it (at least {NAMED_GAP_S:.0f})"))
        elif t - last.get(tag, -1e9) < repeat:
            out.append((t, tag, f"the same gesture {t - last[tag]:.0f} s ago (at least {repeat:.0f})"))
        else:
            last_named = last[tag] = t
    return out
