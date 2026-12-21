"""Write the talk (presentation_plan.md P3a): deck -> script.md, in Talos's voice, by Claude Opus.

    uv run python -m speech.present.write deck/test                      # the whole talk (~$0.10-0.30)
    uv run python -m speech.present.write deck/test --slide 4            # only slide 4; your edits elsewhere stay
    uv run python -m speech.present.write deck/test --slide 4 --hint "shorter, and mention the funny failure"

It reads the deck (build it first), the slide images, the character card, the facts and modes/presenter.md. The whole
talk is one request, so slides can refer to each other. If slides come out far from their planned length, it asks once
more for those. An existing script.md is only replaced with --force, and the old one is kept in script_backups/.
"""

import argparse
import base64
import io
import json
import shutil
import time
from pathlib import Path

from speech.character import assemble
from speech.config import SPEECH_DIR, load_config
from speech.present import script as s
from speech.present.claude import MODEL, ClaudeError, ask_json, obj
from speech.present.deck import Deck, DeckError, Slide, load_deck

WORDS_PER_S = 2.8  # Talos's Cartesia voice, pauses included (live replies of 25+ words, December: 2.9)
OFF_BY = 0.15  # a slide this far from its word count is asked for again
LINES = {"type": "array", "items": obj(text={"type": "string", "description": "one spoken sentence, with its tags"},
                                       optional={"type": "boolean"})}
TALK = obj(slides={"type": "array", "items": obj(n={"type": "integer"}, lines=LINES)}, closing=LINES)
SLIDES = obj(slides=TALK["properties"]["slides"])


def presenter_prompt(cfg: dict) -> str:
    return assemble({**cfg["character"], "mode": "presenter"}, SPEECH_DIR)[0]


def speaking_rate(deck: Deck, engine: str) -> float:
    """Words per second as measured by the last rehearsal in the talk's own voice, when there is enough of it."""
    try:
        r = json.loads(deck.path("rehearsal.json").read_text())
        return r["words"] / r["seconds"] if r["words"] >= 200 and r["engine"] == engine else WORDS_PER_S
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return WORDS_PER_S


def small_jpeg(path: Path, width: int = 1280) -> str:
    from PIL import Image

    with Image.open(path) as img:
        img = img.convert("RGB")
        img.thumbnail((width, width))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85)
    return base64.standard_b64encode(out.getvalue()).decode()


def describe_slide(slide: Slide, words: int) -> str:
    marks = [m for m, on in (("point", slide.point), ("optional", slide.optional),
                             ("a silent video plays on it", slide.video)) if on]
    return (f"<slide n=\"{slide.n}\" words=\"{words}\"" + (f" marked=\"{', '.join(marks)}\"" if marks else "") + ">\n"
            f"Title: {slide.title or '(none)'}\nText: {slide.text or '(none)'}\nNotes: {slide.notes or '(none)'}\n</slide>")


def deck_content(deck: Deck, targets: dict[int, int]) -> list[dict]:
    content = []
    for slide in deck.slides:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": small_jpeg(deck.path(slide.image))}})
        content.append({"type": "text", "text": describe_slide(slide, targets[slide.n])})
    return content


def to_section(n: int, lines: list[dict]) -> s.Section:
    """The model's lines, cleaned: one line each, an "(opt)" it wrote itself taken as the mark."""
    out = []
    for line in lines:
        text = " ".join(line["text"].split())
        clean = s.OPTIONAL.sub("", text)
        if clean:
            out.append(s.Line(clean, line["optional"] or clean != text))
    return s.Section(n, out)


def off_length(sections: list[s.Section], targets: dict[int, int]) -> list[str]:
    out = []
    for section in sections:
        words, target = s.word_count(section.lines), targets[section.n]
        if abs(words - target) > max(OFF_BY * target, 6):
            out.append(f"Slide {section.n} has {words} words, planned {target}.")
    return out


def write_talk(deck: Deck, system: str, targets: dict[int, int], ask=ask_json) -> tuple[s.Script, float]:
    numbers = [slide.n for slide in deck.slides]
    messages = [{"role": "user", "content": [
        *deck_content(deck, targets),
        {"type": "text", "text": f"Write the whole talk \"{deck.title}\": {len(numbers)} slides, then the closing."}]}]
    talk, cost = ask(system, messages, TALK)
    sections = {x["n"]: to_section(x["n"], x["lines"]) for x in talk["slides"]}
    if sorted(sections) != numbers:
        raise ClaudeError(f"Claude wrote slides {sorted(sections)}, expected {numbers}: run it again")
    if off := off_length(list(sections.values()), targets):
        print("  " + " ".join(off) + " Asking again for those...")
        messages += [{"role": "assistant", "content": json.dumps(talk)},
                     {"role": "user", "content": " ".join(off) + " Rewrite only these slides to their planned length, "
                      "keeping what works and how they connect to the slides around them."}]
        fixed, more = ask(system, messages, SLIDES)
        cost += more
        for x in fixed["slides"]:
            if x["n"] in sections and x["lines"]:
                new = to_section(x["n"], x["lines"])
                gap = {k: abs(s.word_count(v.lines) - targets[x["n"]]) for k, v in (("new", new), ("old", sections[x["n"]]))}
                if gap["new"] < gap["old"]:
                    sections[x["n"]] = new
    return s.Script([sections[n] for n in numbers], to_section(0, talk["closing"])), cost


def write_slide(deck: Deck, system: str, targets: dict[int, int], current: str, n: int, hint: str,
                ask=ask_json) -> tuple[s.Section, float]:
    messages = [{"role": "user", "content": [
        *deck_content(deck, targets),
        {"type": "text", "text": f"<script>\n{current}\n</script>\nThis is the talk's script now, partly edited by your "
         f"builder. Rewrite only slide {n}, a fresh take that still fits the slides around it."
         + (f" What your builder wants: {hint}" if hint else "")}]}]
    answer, cost = ask(system, messages, SLIDES)
    lines = next((x["lines"] for x in answer["slides"] if x["n"] == n), None)
    if not lines:
        raise ClaudeError(f"Claude didn't write slide {n}: run it again")
    return to_section(n, lines), cost


def backup(path: Path) -> Path:
    copy = path.parent / "script_backups" / f"script_{time.strftime('%Y-%m-%d_%H-%M-%S')}.md"
    copy.parent.mkdir(exist_ok=True)
    shutil.copy2(path, copy)
    return copy


def main() -> None:
    parser = argparse.ArgumentParser(description="Write script.md for a built deck, in Talos's voice (Claude Opus).")
    parser.add_argument("deck", type=Path, help="deck folder (built with speech.present.deck)")
    parser.add_argument("--slide", type=int, help="rewrite only this slide")
    parser.add_argument("--hint", default="", help="with --slide: what should change")
    parser.add_argument("--force", action="store_true", help="replace an existing script.md (the old one is kept)")
    args = parser.parse_args()
    if args.hint and not args.slide:
        parser.error("--hint goes with --slide")
    try:
        deck = load_deck(args.deck)
        path = deck.path("script.md")
        if args.slide and not 1 <= args.slide <= len(deck.slides):
            raise SystemExit(f"no slide {args.slide}: the deck has {len(deck.slides)}")
        if args.slide and not path.exists():
            raise SystemExit(f"{path} doesn't exist yet: write the whole talk first")
        if path.exists() and not args.slide and not args.force:
            raise SystemExit(f"{path} exists. --slide N rewrites one slide; --force replaces everything (keeps a copy)")
        cfg = load_config()
        system = presenter_prompt(cfg)
        rate = speaking_rate(deck, cfg["tts"].get("engine", "kokoro"))
        targets = {slide.n: round(slide.budget_s * rate) for slide in deck.slides}
        print(f"writing {f'slide {args.slide}' if args.slide else f'{len(deck.slides)} slides'} with {MODEL} "
              f"({rate:.2f} words per second)...")
        if args.slide:
            current = path.read_text(encoding="utf-8")
            s.parse(current)  # a broken file is reported before anything is spent
            section, cost = write_slide(deck, system, targets, current, args.slide, args.hint)
            text = s.replace_section(current, section, deck)
        else:
            script, cost = write_talk(deck, system, targets)
            text = s.render(script, deck, f"written {time.strftime('%Y-%m-%d')} by {MODEL}")
        if path.exists():
            print(f"the old script is in {backup(path)}")
        path.write_text(text, encoding="utf-8")
    except (DeckError, s.ScriptError, ClaudeError) as e:
        raise SystemExit(str(e)) from None
    script = s.parse(text)
    for section in script.slides:
        print(f"  slide {section.n}: {s.word_count(section.lines)} words, planned {targets[section.n]}")
    for problem in s.check(script, deck):
        print(f"check: {problem}")
    print(f"wrote {path} (${cost:.2f}). Read it, edit it, then: uv run python -m speech.present.rehearse {args.deck}")


if __name__ == "__main__":
    main()
