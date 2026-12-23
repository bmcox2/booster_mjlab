"""Give a talk (presentation_plan.md P3b).

    uv run gesture live                                    # main repo, first: Talos in the MuJoCo window
    uv run python -m speech.present.run deck/test          # speech/ folder; then press Start on the console

    --now            start at once instead of waiting for Start        --engine kokoro  a draft in the free voice
    --from 3         begin at slide 3                                  --mute           no sound, real timing
    --no-questions   no mic, no raised hands, no Q&A                   --lan            viewer / console on other devices

Needs a script.md whose lines are all voiced (speech.present.rehearse, with the same --engine). The talk itself uses no
network. Buttons on the console: Pause, Resume, Next, Back, Hand up, Start Q&A, End; Ctrl-C stops at once.
Everything is saved in runs/<time>/ (talk.jsonl = what happened when, talk.json = the summary).
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from speech.audio import find_device
from speech.config import RUNS_DIR, load_config
from speech.gesture import GestureClient
from speech.present import script as s
from speech.present.deck import DeckError, load_deck
from speech.present.talk import Router, Talk, report
from speech.present.viewer import PORT, SlideServer, TalkLog
from speech.present.voice import CachedTTS
from speech.streaming import Player
from speech.tts import ENGINES, SAMPLE_RATE


def not_voiced(script: s.Script, stock: dict[str, str], tts: CachedTTS) -> list[str]:
    lines = [x for sec in script.sections for x in sec.lines]
    return [t for x in [*lines, *map(s.Line, stock.values())] for t, _ in s.pieces([x]) if not tts.has(t)]


def body_style(cfg: dict, name: str = "presenter") -> dict:
    """What `gesture live` is told for the talk ("presenter") and its questions ("qa"): the card's body persona and
    config.toml's room."""
    gain = cfg.get("character", {}).get("settings", {}).get("body", {}).get("arm_gain", {}).get(name)
    return {"name": name, **({} if gain is None else {"arm_gain": gain}), "stage": cfg.get("present", {}).get("stage", {})}


def main() -> None:
    parser = argparse.ArgumentParser(description="Give the talk in deck/<name>/.")
    parser.add_argument("deck", type=Path)
    parser.add_argument("--now", action="store_true", help="start at once, without the Start button")
    parser.add_argument("--from", type=int, default=1, dest="first", metavar="N", help="begin at slide N")
    parser.add_argument("--engine", choices=sorted(ENGINES), help="the voice the script was rehearsed with, if not the usual one")
    parser.add_argument("--mute", action="store_true", help="no sound, but real timing")
    parser.add_argument("--no-questions", action="store_true", help="no mic: no questions during or after the talk")
    parser.add_argument("--lan", action="store_true", help="let other devices open the viewer and the console")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()

    cfg = load_config(mode="qa")  # the only live language model calls are answers; the script has been written already
    if args.engine:
        cfg["tts"]["engine"] = args.engine
    if args.mute:
        cfg["audio"]["speaker_output"] = "silent"
    stock = s.stock_lines()
    try:
        deck = load_deck(args.deck)
        path = deck.path("script.md")
        if not path.is_file():
            raise s.ScriptError(f"no {path}: write it first (uv run python -m speech.present.write {deck.dir})")
        script = s.parse(path.read_text(encoding="utf-8"))
    except (DeckError, s.ScriptError) as e:
        raise SystemExit(str(e)) from None
    if len(script.slides) != len(deck.slides):
        raise SystemExit(f"script.md has {len(script.slides)} slides, the deck {len(deck.slides)}")
    if not 1 <= args.first <= len(deck.slides):
        raise SystemExit(f"--from {args.first}: the deck has slides 1 to {len(deck.slides)}")
    for problem in s.check(script, deck):
        print(f"warning: {problem}")
    tts = CachedTTS(deck.path("tts_cache"), cfg["tts"])
    if missing := not_voiced(script, stock, tts):  # voiced now they would leave gaps, or come in the fallback's voice
        engine = f" --engine {args.engine}" if args.engine else ""
        raise SystemExit(f"{len(missing)} lines aren't voiced with {tts.engine} yet, like '{missing[0][:60]}'. Run first:\n"
                         f"  uv run python -m speech.present.rehearse {args.deck}{engine}"
                         + ("" if args.engine else "\n(or use --engine kokoro in both, for a free draft)"))

    session = RUNS_DIR / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log = TalkLog(session / "talk.jsonl")
    try:
        server = SlideServer(deck, "0.0.0.0" if args.lan else "127.0.0.1", args.port, log=log)
    except OSError as e:
        raise SystemExit(f"can't use port {args.port} ({e.strerror}): is another viewer running? Try --port") from None
    questions = player = router = None
    out_dev = -1 if cfg["audio"].get("speaker_output", "sounddevice") != "sounddevice" else find_device(
        cfg["audio"]["output_device"], "output")
    try:
        if not args.no_questions:
            questions = open_questions(cfg, deck, script, out_dev)
        if questions:
            player, gesture = questions.pipeline.player(out_dev), questions.pipeline.gesture
            tts = CachedTTS(deck.path("tts_cache"), cfg["tts"], questions.pipeline.tts)
        else:
            player, gesture = Player(out_dev, SAMPLE_RATE, audio_cfg=cfg["audio"]), GestureClient(cfg.get("gesture", {}))
        router = Router(gesture, server, log)
        if questions:
            questions.pipeline.gesture = router  # {slide:N} in an answer works too
        style = body_style(cfg)
        router.style(style)
        session.mkdir(parents=True, exist_ok=True)
        (session / "style.json").write_text(json.dumps(style, indent=1))  # for gesture live --replay-session
        talk = Talk(deck, script, server, tts, player, router, cfg["stream"], session, stock, questions, log,
                    qa_cfg=cfg.get("present", {}).get("qa"), styles={"talk": style, "qa": body_style(cfg, "qa")})
        print(f"\n{deck.title}: {len(deck.slides)} slides")
        for name, url in server.urls().items():
            print(f"  {name + ':':<19} {url}")
        print("Starting." if args.now else "Press Start on the console. Ctrl-C stops.")
        print(report(talk.run(args.first, wait=not args.now)))
        print(f"saved in {session}")
    except KeyboardInterrupt:
        print()
    finally:
        if router:
            router.style({"name": "conversation"}, wait_s=2.0)
        if questions:
            questions.close()
        if player:
            player.close()
        server.close()
        log.close()


def open_questions(cfg: dict, deck, script: s.Script, out_dev: int):
    """The mic and the models for questions; None (and a warning) if they can't be opened: the talk goes on without."""
    from speech.loop import Pipeline
    from speech.present.qa import OpenMicQuestions, Questions, talk_prompt
    from speech.vad import Listener

    cfg["llm"]["system_prompt"] += "\n\n" + talk_prompt(deck, script)
    print("loading the models for questions...")
    try:
        sdk_mic = cfg["audio"].get("mic_source", "sounddevice") == "booster_sdk"
        in_dev = None if sdk_mic else find_device(cfg["audio"]["input_device"], "input")
        parts = Pipeline(cfg), Listener(cfg["vad"], in_dev, cfg["audio"]), out_dev, \
            cfg["character"]["settings"]["mode"]["aside_reminder"]
        bargein = cfg.get("bargein", {})
        if bargein.get("enabled") and not bargein.get("shadow"):
            return OpenMicQuestions(*parts, cfg=cfg)
        return Questions(*parts)
    except (Exception, SystemExit) as e:
        print(f"WARNING: no questions in this talk, the mic or the models didn't open ({type(e).__name__}: {e})")
        return None


if __name__ == "__main__":
    main()
