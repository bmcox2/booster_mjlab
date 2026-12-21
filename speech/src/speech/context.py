"""Context tags in the LLM's reply (notes/plans/context_gesture_plan.md, step C1).

The LLM may mark words with tags in curly braces, right before the word they belong to:

    {mood:happy} Oh, {wave} hi there! I'm Talos.
    Why did the robot cross the road? Because it was {emph} programmed to.

Tags are never spoken. Each voiced piece is cleaned here before TTS (``extract``), and its tags,
timed to their words with the TTS word times (``timed``), go to the gesture service with the piece.
Square brackets are left alone on purpose: Orpheus reads ``[cheerful]`` as a voice direction. Except the speech
loop's own notes to the LLM, ``[unclear]`` and ``[interrupted: ...]`` (MARKER): the model sometimes writes one as
its whole reply (2026-12-08: "[unclear]" was spoken as "unclear"). They are removed like tags.

Known tags (anything else is dropped and logged): ``mood:<name>`` (whole reply, first thing in it),
``emph`` (the next word is the key word), ``wave`` (quick), ``wave:long``, ``point:you``, ``point:me``, ``big``,
``arms_up``, ``nod``, ``shake``. A talk's script (speech/present/script.py) also uses the stage tags: ``slide:next``,
``slide:<n>``, ``look:screen`` / ``look:audience``, ``point:screen``, ``turn:screen`` / ``turn:audience``, ``walk:<mark>``.
"""

from __future__ import annotations

import re

TAG = re.compile(r"\{\s*([A-Za-z_]+(?::[A-Za-z0-9_]+)?)\s*\}")
MARKER = re.compile(r"\[\s*(?:unclear|interrupted\b[^\]]*)\]", re.I)  # the loop's notes to the LLM: never spoken
OPEN_TAIL = re.compile(r"\{[^{}]{0,20}$")  # a tag still being written at the end of the stream
NAMES = {"emph", "wave", "wave:long", "point:you", "point:me", "big", "arms_up", "nod", "shake"}
MOODS = {"happy", "sad", "excited", "calm", "neutral"}
STAGE = re.compile(r"slide:(?:next|[1-9]\d?)|(?:look|turn):(?:screen|audience)|point:screen|walk:[a-z]")


def known(tag: str) -> bool:
    return tag in NAMES or (tag.startswith("mood:") and tag[5:] in MOODS) or STAGE.fullmatch(tag) is not None


def extract(text: str) -> tuple[str, list[dict]]:
    """Text without tags, and the tags: ``{"tag", "word"}`` with ``word`` = index into
    ``clean.split()`` of the word the tag belongs to (the next word; a tag inside a word belongs to that
    word). A tag after the last word gets ``word`` = number of words (the caller carries it over to the
    next piece). Unknown tags get ``"dropped": "unknown"``. Stray braces are removed."""
    text = MARKER.sub(" ", text)
    tags, out, pos = [], [], 0
    for m in TAG.finditer(text):
        out.append(text[pos:m.start()])
        before = "".join(out)
        # inside a word ("pro{emph}grammed"): that word; otherwise the next word
        inside = bool(before) and not before[-1].isspace() and m.end() < len(text) and not text[m.end()].isspace()
        n = len(before.split()) - (1 if inside else 0)
        name = m.group(1).lower()
        tags.append({"tag": name, "word": n} if known(name) else {"tag": name, "word": n, "dropped": "unknown"})
        pos = m.end()
    out.append(text[pos:])
    clean = "".join(out).replace("{", "").replace("}", "")
    clean = re.sub(r"[ \t]{2,}", " ", clean).strip()
    clean = re.sub(r"\s+([,.!?;:])", r"\1", clean)
    return clean, tags


def strip(text: str) -> str:
    return extract(text)[0]


def mood_of(tags: list[dict]) -> str | None:
    """The reply's mood: the first ``mood:`` tag (the prompt asks for it at the very start)."""
    for t in tags:
        if t["tag"].startswith("mood:") and "dropped" not in t:
            return t["tag"][5:]
    return None


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("’", "'"))


def align(words: list[str], engine: list[dict]) -> list[int | None]:
    """For each word of the cleaned text, the index of the same word in the TTS engine's word list
    (engines split differently: punctuation, numbers, "don't"). Greedy, in order; None if not found."""
    out, j = [], 0
    eng = [_norm(e.get("word", "")) for e in engine]
    for w in words:
        k = _norm(w)
        hit = None
        for jj in range(j, min(j + 4, len(eng))):  # look a few engine words ahead
            if eng[jj] == k or (k and eng[jj] and (eng[jj].startswith(k) or k.startswith(eng[jj]))):
                hit = jj
                break
        if hit is None and j < len(eng) and not k:  # word that was only punctuation
            hit = None
        out.append(hit)
        if hit is not None:
            j = hit + 1
    # fill gaps by position when counts match (engines that return exactly our words)
    if len(engine) == len(words):
        out = [i if o is None else o for i, o in enumerate(out)]
    return out


def timed(tags: list[dict], clean: str, engine_words: list[dict]) -> list[dict]:
    """Tags of one piece with their word's text and start / end (seconds into the piece's audio).
    Mood tags are reply-level and left out; tags whose word can't be found get ``dropped``."""
    words = clean.split()
    idx = align(words, engine_words)
    out = []
    for t in tags:
        if t["tag"].startswith("mood:"):
            continue
        t = dict(t)
        i = t["word"]
        if "dropped" in t:
            out.append(t)
            continue
        if i >= len(words) or idx[i] is None:
            t["dropped"] = "no_word_time"
        else:
            e = engine_words[idx[i]]
            t.update(text=words[i], start=float(e["start"]), end=float(e["end"]))
        out.append(t)
    return out


class TagCarry:
    """Tags at the very end of a piece (after its last word) belong to the first word of the next one."""

    def __init__(self) -> None:
        self.pending: list[dict] = []

    def take(self, text: str) -> tuple[str, list[dict]]:
        clean, tags = extract(text)
        n = len(clean.split())
        tags = [{**t, "word": 0} for t in self.pending] + tags

        def is_mood(t):
            return t["tag"].startswith("mood:")

        if n == 0:  # a piece of tags only: they wait for the next words (the mood goes out now)
            self.pending = [t for t in tags if not is_mood(t)]
            return clean, [t for t in tags if is_mood(t)]
        self.pending = [t for t in tags if t["word"] >= n and not is_mood(t)]
        return clean, [t for t in tags if t["word"] < n or is_mood(t)]


def words_without_tags(text: str) -> int:
    """Word count the chunker should use: tags and markers aren't words."""
    return len(TAG.sub(" ", MARKER.sub(" ", text)).split())
