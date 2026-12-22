"""Rehearse the talk (presentation_plan.md P3a): voice every line of script.md, time it against the plan, check it.

    uv run python -m speech.present.rehearse deck/test                # -> rehearsal.md (+ rehearsal.json, tts_cache/)
    uv run python -m speech.present.rehearse deck/test --listen 3     # then play slide 3 (0 = the closing)
    uv run python -m speech.present.rehearse deck/test --engine kokoro   # while editing: the free voice on this laptop
    uv run python -m speech.present.rehearse deck/test --no-facts     # skip the fact check
    uv run python -m speech.present.rehearse deck/test --no-voice     # free and offline: times guessed from word counts

Only new or changed lines are voiced, so after an edit this takes seconds. Cartesia charges a credit per character (free
account: 20,000 a month; a 9-minute talk is about 8,000), so edit with Kokoro and voice the finished script once. The fact check (Claude Opus,
a few cents) runs again only when the script or what Talos knows about itself has changed. script.md is never changed.
"""

import argparse
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from speech import context
from speech.character import clean_text, read_card
from speech.config import SPEECH_DIR, load_config
from speech.present import script as s
from speech.present.claude import ClaudeError, ask_json, obj
from speech.present.deck import Deck, DeckError, clock, load_deck
from speech.present.voice import CachedTTS
from speech.present.write import WORDS_PER_S
from speech.streaming import finish_piece
from speech.tts import ENGINES, SAMPLE_RATE, CloudError

BREATH_S = 0.65  # between slides (the talk controller, P3b)
SLIDE_OFF, TALK_OFF = 0.4, 0.2  # exit criterion E2
VOICES = 2  # lines voiced at the same time (Cartesia limits parallel requests)

FACTS_SYSTEM = """\
You check a talk before it is given. A small robot, Talos, gives it in the first person; its builder wants nothing \
untrue said to the audience. You get what is known (the reference) and the script, with numbered lines.

List every claim that needs the builder's attention:
- "contradicted": the reference says otherwise.
- "unsupported": a specific claim about Talos, its body, abilities, history, training, the project, its people or \
results that the reference doesn't state or clearly imply. Rounding and plain rewording are fine.
- "doubtful": a claim about the world (science, history, other people's work) that is wrong, or that you aren't sure of.

Not claims: jokes no listener would take as fact, opinions, feelings said playfully, plans the reference mentions, \
plain explanations of well-known ideas, and promises about what the talk covers. Words in {curly braces} are silent \
stage directions: ignore them. Judge each line in its context. An empty list is a good answer when all is well."""
FACTS_SCHEMA = obj(claims={"type": "array", "items": obj(
    slide={"type": "integer", "description": "0 = the closing"}, line={"type": "integer"},
    claim={"type": "string", "description": "the words in question"},
    verdict={"type": "string", "enum": ["contradicted", "unsupported", "doubtful"]},
    why={"type": "string", "description": "one short sentence"},
    fix={"type": "string", "description": "the line rewritten so it is true, or 'cut it'"})})


# --- voice and time ---


def voice_missing(tts: CachedTTS, texts: list[str]) -> list[str]:
    """Voice the lines that aren't cached yet -> what failed."""
    todo = [t for t in dict.fromkeys(texts) if not tts.has(t)]
    if not todo:
        return []
    print(f"voicing {len(todo)} new line{'s' * (len(todo) > 1)} with {tts.engine} ({sum(map(len, todo)):,} characters)...")
    stop = threading.Event()

    def one(text: str) -> str | None:
        error = None
        for attempt in range(4):
            if stop.is_set():
                return None
            try:
                tts.synthesize(text)
                return None
            except CloudError as e:
                error = e
                if str(e).startswith("HTTP 4"):  # used-up credit, wrong key: trying again won't help (429 reads "rate limited")
                    break
                time.sleep(2.0 * (attempt + 1))
        stop.set()
        return f"'{text[:50]}...': {str(error)[:200]}"

    with ThreadPoolExecutor(1 if tts.engine == "kokoro" else VOICES) as pool:  # Kokoro already uses several CPU cores
        return [e for e in pool.map(one, todo) if e]


def guess_piece(text: str) -> tuple[np.ndarray, dict]:
    """--no-voice: silence as long as the line would take, words spread evenly."""
    words, step = text.split(), 1 / WORDS_PER_S
    return np.zeros(int(len(words) * step * SAMPLE_RATE), np.float32), {"pause_s": 0.0, "words": [
        {"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(words)]}


def time_talk(script: s.Script, deck: Deck, stream_cfg: dict, tts: CachedTTS | None) -> dict:
    """When every line would play: exactly the pieces and pauses stream_reply will use."""
    now, sections, tags = 0.0, [], []
    for section in script.sections:
        start, lines, flip = now, [], None
        optional = [x.optional for x in section.lines if context.strip(x.text)]
        for (text, piece_tags), opt in zip(s.pieces(section.lines), optional, strict=True):
            audio, info = (finish_piece(text, *tts.synthesize(text), SAMPLE_RATE, stream_cfg) if tts else guess_piece(text))
            for t in context.timed(piece_tags, text, info["words"]):
                if "start" in t:
                    tags.append((now + t["start"], t["tag"], section.n))
                    flip = now + t["start"] if t["tag"] == "slide:next" else flip
            seconds = len(audio) / SAMPLE_RATE
            lines.append({"text": text, "optional": opt, "start": round(now, 3), "seconds": round(seconds, 3)})
            now += seconds
        budget = deck.slides[section.n - 1].budget_s if 0 < section.n <= len(deck.slides) else None
        sections.append({"n": section.n, "start": round(start, 3), "seconds": round(now - start, 3), "budget_s": budget,
                         "flip_at": None if flip is None else round(flip, 3), "lines": lines})
        now += BREATH_S
    talk = [x for x in sections if x["n"]]
    return {
        "engine": tts.engine if tts else None, "sections": sections, "budget_s": deck.budget_s,
        "words": sum(len(x["text"].split()) for sec in talk for x in sec["lines"]),
        "seconds": round(sum(sec["seconds"] for sec in talk) + BREATH_S * (len(talk) - 1), 3),
        "optional_seconds": round(sum(x["seconds"] for sec in talk for x in sec["lines"] if x["optional"]), 3),
        "dropped_tags": [{"slide": next(n for at, name, n in tags if at == t and name == tag), "at": round(t, 2),
                          "tag": tag, "why": why} for t, tag, why in s.dropped_tags([(t, tag) for t, tag, _ in tags])],
    }


# --- fact check ---


def reference(cfg: dict, deck: Deck) -> str:
    char = cfg["character"]
    facts = SPEECH_DIR / char.get("facts", "-")
    notes = "\n".join(f"Slide {x.n}, {x.title}. On the slide: {x.text or '-'} Notes: {x.notes or '-'}" for x in deck.slides)
    return (f"<about_talos>\n{read_card(SPEECH_DIR / char['card'])[1]}\n</about_talos>\n"
            + (f"<facts>\n{clean_text(facts.read_text())}\n</facts>\n" if facts.is_file() else "")
            + f"<builders_slides_and_notes>\n{notes}\n</builders_slides_and_notes>")


def fact_check(script: s.Script, known: str, old: dict, ask=ask_json) -> dict:
    """-> {"key", "claims"}; the last rehearsal's answer when nothing has changed since."""
    text = "\n".join(f"[slide {sec.n}, line {i}] {line.text}" for sec in script.sections
                     for i, line in enumerate(sec.lines, 1))
    key = hashlib.sha256(f"{FACTS_SYSTEM}\n{known}\n{text}".encode()).hexdigest()
    if old.get("key") == key:
        return old
    print("checking the facts with Claude...")
    answer, cost = ask(FACTS_SYSTEM, [{"role": "user", "content": f"<reference>\n{known}\n</reference>\n"
                                       f"<script>\n{text}\n</script>"}], FACTS_SCHEMA)
    print(f"facts checked (${cost:.2f})")
    return {"key": key, "claims": answer["claims"]}


# --- report ---


def report(deck: Deck, r: dict, problems: list[str], facts: dict | str, talk_engine: str = "") -> str:
    def off(seconds: float, budget: float) -> str:
        return f"{100 * (seconds / budget - 1):+.0f}%"

    talk = [x for x in r["sections"] if x["n"]]
    late = r["seconds"] > (1 + TALK_OFF) * r["budget_s"]
    total_ok = abs(r["seconds"] / r["budget_s"] - 1) <= TALK_OFF
    how = f"voiced with {r['engine']}" if r["engine"] else "**times guessed from word counts** (--no-voice)"
    if r["engine"] and r["engine"] != talk_engine:
        how += f". **A draft:** the talk uses {talk_engine}, which speaks at its own speed"
    out = [f"# {deck.title}: rehearsal", "", f"{time.strftime('%Y-%m-%d %H:%M')}, {how}.", "",
           f"**Talk: {clock(r['seconds'])}, planned {clock(r['budget_s'])} ({off(r['seconds'], r['budget_s'])}).** "
           + ("Fits." if total_ok else f"**Too {'long' if late else 'short'}** (more than {TALK_OFF:.0%} off).")
           + f" Without the optional lines: {clock(r['seconds'] - r['optional_seconds'])}.", "",
           "| Slide | Spoken | Planned | Off | |", "|---|---|---|---|---|"]
    for x in talk:
        if not x["budget_s"]:
            continue
        mark = f"**more than {SLIDE_OFF:.0%} off**" if abs(x["seconds"] / x["budget_s"] - 1) > SLIDE_OFF else ""
        out.append(f"| {x['n']} · {deck.slides[x['n'] - 1].title} | {clock(x['seconds'])} | {clock(x['budget_s'])} | "
                   f"{off(x['seconds'], x['budget_s'])} | {mark} |")
    out += ["", "## To fix", ""] + ([f"- {p[0].upper()}{p[1:]}" for p in problems] or ["Nothing."])
    out += ["", "## Gestures the body will skip", ""]
    out += [f"- Slide {d['slide']}, {clock(d['at'])}: `{{{d['tag']}}}`, {d['why']}" for d in r["dropped_tags"]] or ["None."]
    out += ["", "## Facts to check", ""]
    if isinstance(facts, str):
        out.append(facts)
    else:
        out += [f"- **{c['verdict']}**, {'slide ' + str(c['slide']) if c['slide'] else 'closing'}, line {c['line']}: "
                f"\"{c['claim'].rstrip('.')}\". {c['why']} Fix: {c['fix']}" for c in facts["claims"]] or ["Nothing found."]
    return "\n".join(out) + "\n"


def listen(section: s.Section, cfg: dict, tts: CachedTTS) -> None:
    from speech.audio import find_device, play

    audio = [finish_piece(text, *tts.synthesize(text), SAMPLE_RATE, cfg["stream"])[0] for text, _ in s.pieces(section.lines)]
    for text, _ in s.pieces(section.lines):
        print(f"  {text}")
    play(np.concatenate(audio), SAMPLE_RATE, find_device(cfg["audio"]["output_device"], "output"))


def voice_config(cfg: dict, engine: str | None = None) -> dict:
    return {**cfg["tts"], "engine": engine or cfg["tts"].get("engine", "kokoro"), "fallback": ""}


def rehearse(deck: Deck, cfg: dict, voice: bool = True, facts: bool = True, engine: str | None = None, tts=None,
             ask=ask_json) -> tuple[dict, str]:
    """-> (rehearsal.json's content, rehearsal.md's text); both are written. `engine`: another voice, for drafts."""
    path = deck.path("script.md")
    if not path.is_file():
        raise s.ScriptError(f"no {path}: write it first (uv run python -m speech.present.write {deck.dir})")
    script = s.parse(path.read_text(encoding="utf-8"))
    problems = s.check(script, deck)
    try:
        old = json.loads(deck.path("rehearsal.json").read_text())
    except (OSError, ValueError):
        old = {}
    old_facts = old.get("facts") if isinstance(old.get("facts"), dict) else {}
    # No fallback voice here: a line in another voice would be a surprise on the day
    cache = CachedTTS(deck.path("tts_cache"), voice_config(cfg, engine), tts)
    with ThreadPoolExecutor(1) as pool:  # the fact check runs while the lines are voiced
        checking = pool.submit(fact_check, script, reference(cfg, deck), old_facts, ask) if facts else None
        lines = [*(sec.lines for sec in script.sections), *([s.Line(x)] for x in s.stock_lines().values())]
        failed = voice_missing(cache, [t for xs in lines for t, _ in s.pieces(xs)]) if voice else []
        try:
            checked = checking.result() if checking else "Not checked (--no-facts)."
        except ClaudeError as e:
            checked = f"**Not checked:** {e}."
    kept = {"facts": checked if isinstance(checked, dict) else old_facts}

    def save(data: dict) -> None:
        deck.path("rehearsal.json").write_text(json.dumps({**data, **kept}, indent=1, ensure_ascii=False))

    if failed:
        save(old)  # the fact check was paid for
        raise CloudError("some lines couldn't be voiced. The others are kept, so a new run only needs the rest; "
                         "--engine kokoro rehearses for free.\n  " + "\n  ".join(failed))
    result = time_talk(script, deck, cfg["stream"], cache if voice else None)
    text = report(deck, result, problems, checked, cfg["tts"].get("engine", "kokoro"))
    save(result if voice else old)  # a guess doesn't replace measured times
    deck.path("rehearsal.md").write_text(text, encoding="utf-8")
    return result, text


def main() -> None:
    parser = argparse.ArgumentParser(description="Voice, time and check deck/<name>/script.md.")
    parser.add_argument("deck", type=Path, help="deck folder with a script.md (speech.present.write)")
    parser.add_argument("--listen", type=int, metavar="N", help="play slide N afterwards (0 = the closing)")
    parser.add_argument("--engine", choices=sorted(ENGINES), help="another voice for a draft (kokoro is free and local)")
    parser.add_argument("--no-facts", action="store_true", help="skip the fact check")
    parser.add_argument("--no-voice", action="store_true", help="no voice: guess the times from word counts")
    args = parser.parse_args()
    if args.no_voice and args.listen is not None:
        parser.error("--listen needs the voice")
    try:
        cfg = load_config()
        deck = load_deck(args.deck)
        _, text = rehearse(deck, cfg, voice=not args.no_voice, facts=not args.no_facts, engine=args.engine)
        print("\n" + text + f"\nsaved {deck.path('rehearsal.md')}")
        if args.listen is not None:
            sections = {x.n: x for x in s.parse(deck.path("script.md").read_text(encoding="utf-8")).sections}
            if args.listen not in sections:
                raise SystemExit(f"no slide {args.listen}")
            listen(sections[args.listen], cfg, CachedTTS(deck.path("tts_cache"), voice_config(cfg, args.engine)))
    except (DeckError, s.ScriptError, CloudError) as e:
        raise SystemExit(str(e)) from None


if __name__ == "__main__":
    main()
