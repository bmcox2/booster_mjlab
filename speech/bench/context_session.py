"""Make a speech-loop session without a mic or speaker, for testing context gestures in sim
(notes/plans/context_gesture_plan.md). Each turn goes through the real streaming path (chunker, tag parsing,
TTS, word times), so `gesture live --replay-session` replays it with its tags.

    uv run python bench/context_session.py                         # the scripted test conversation (SCRIPT)
    uv run python bench/context_session.py --llm                   # same user lines, replies from the LLM
    uv run python bench/context_session.py --strip-tags            # same replies, no tags (the beats-only baseline)
    uv run python bench/context_session.py --name ctx_test --engine kokoro

Writes runs/_context/<name>/turn_NN/ (transcript.json, request.json, reply.json, reply.wav, tts.json,
timing.json). Playback is simulated: pieces "play" back to back from when they are ready.
"""

import argparse
import json
from pathlib import Path

from speech.config import SPEECH_DIR, load_config
from speech.context import strip
from speech.streaming import stream_reply
from speech.timing import TurnTimer
from speech.tts import KOKORO_SAMPLE_RATE, TextToSpeech

# (what the person says, the robot's tagged reply). Covers every tag: greeting, joke + punch line, a sad
# reply, "you should", size, yes / no, self-reference, goodbye; and plain replies in between.
SCRIPT = [
    ("Hello!", "{mood:happy} {wave} Hi there! I'm Talos, the club's little robot. Nice to meet you."),
    ("How are you doing today?", "I'm doing well, thanks for asking. Just standing here and listening, as usual."),
    ("Tell me a joke.", "{mood:happy} Okay, here's one. Why did the robot go on vacation? Because it really needed to {emph} recharge."),
    ("My dog died last week.", "{mood:sad} Oh no, I'm so sorry. Losing a dog is {emph} really hard, they're family. "
                               "Do you want to tell me about him?"),
    ("Should I join the robotics club?", "{nod} Yes, definitely. Honestly, {point:you} you would fit right in. "
                                         "Building a robot is a {big} huge project, but it's a lot of fun."),
    ("Can you see me?", "{shake} No, not yet. {point:me} I don't have a camera connected, so I only hear you."),
    ("What's the hardest part of building you?", "Probably the balance. My legs have to keep making tiny corrections, "
                                                 "and the arms can't swing too fast or I'd tip over."),
    ("Okay, I have to go. Bye!", "{mood:happy} It was great talking with you. {wave} Bye, come back anytime!"),
]


# The same replies (same words, so the same audio) with about twice the tags: the "dense" version of the
# rate test (plan C4.3). Replay it with `--context.rate-scale 2` so the rules let them through.
DENSE = [
    "{mood:happy} {wave} Hi there! {point:me} I'm Talos, the club's {big} little robot. Nice to meet you.",
    "{point:me} I'm doing {emph} well, thanks for asking. Just standing here and {nod} listening, as usual.",
    "{mood:happy} Okay, here's one. Why did the {big} robot go on vacation? Because it really needed to {emph} recharge.",
    "{mood:sad} Oh no, {point:me} I'm so sorry. Losing a dog is {emph} really hard, they're family. "
    "Do {point:you} you want to tell me about him?",
    "{nod} Yes, definitely. Honestly, {point:you} you would fit right in. Building a robot is a {big} huge project, "
    "but it's a {emph} lot of fun.",
    "{shake} No, not yet. {point:me} I don't have a camera connected, so I only hear {point:you} you.",
    "Probably the {emph} balance. {point:me} My legs have to keep making tiny corrections, and the arms can't swing "
    "too fast or {big} I'd tip over.",
    "{mood:happy} It was {big} great talking with {point:you} you. {wave} Bye, come back anytime!",
]


# Asked-for gestures (Boston's live test 2026-11-14: "can you wave", "hands in the air", "point at yourself").
COMMANDS = [
    ("Hi!", "{wave} Hi there! I'm Talos."),
    ("Can you wave at me?", "{wave:long} Sure, here's a wave!"),
    ("Put your hands in the air.", "{arms_up} Hands up!"),
    ("Can you point at me?", "{point:you} There you go, I'm pointing at you!"),
    ("Now point at yourself.", "{point:me} That's me, Talos!"),
    ("How big is your club?", "It's a {big} big group, with a lot of people building robots."),
    ("Okay, bye!", "{wave:long} Bye, come back anytime!"),
]


class ScriptedLLM:
    """Streams a fixed reply a few characters at a time, like a real model."""

    def __init__(self):
        self.text = ""

    def reply(self, messages, on_text=None):
        for i in range(0, len(self.text), 6):
            on_text(self.text[i:i + 6])
        return {"text": self.text, "first_token_seconds": 0.3, "first_sentence_seconds": 0.5,
                "total_seconds": 0.8, "provider": "script", "model": "script"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="ctx_script")
    ap.add_argument("--llm", action="store_true", help="replies from the configured LLM (with the context prompt)")
    ap.add_argument("--strip-tags", action="store_true", help="the scripted replies without tags")
    ap.add_argument("--dense", action="store_true", help="the scripted replies with about twice the tags")
    ap.add_argument("--commands", action="store_true", help="the asked-for gestures script (COMMANDS)")
    ap.add_argument("--engine", default="kokoro", help="TTS engine (kokoro: local, free, real word times)")
    args = ap.parse_args()
    cfg = load_config()
    tts = TextToSpeech(cfg["tts"], engine=args.engine)
    tts.warm_up()
    if args.llm:
        from speech.llm import LLM

        llm = LLM(cfg["llm"])
        llm.warm_up()
    else:
        llm = ScriptedLLM()
    out = SPEECH_DIR / "runs" / "_context" / args.name
    out.mkdir(parents=True, exist_ok=True)
    history: list[dict] = []
    for i, (user, scripted) in enumerate(COMMANDS if args.commands else SCRIPT, 1):
        turn = out / f"turn_{i:02d}"
        turn.mkdir(exist_ok=True)
        if not args.llm:
            text = DENSE[i - 1] if args.dense else scripted
            llm.text = strip(text) if args.strip_tags else text
        messages = ([{"role": "system", "content": cfg["llm"]["system_prompt"]}] + history
                    + [{"role": "user", "content": user}])
        timer = TurnTimer()
        reply, audio, info = stream_reply(llm, tts, messages, timer, cfg["stream"], None, KOKORO_SAMPLE_RATE,
                                          print_text=False)
        timer.mark("playback_end", timer.t0 + max((c["played_s"] or 0) + c["audio_seconds"] for c in info["chunks"]))
        import soundfile as sf

        (turn / "transcript.json").write_text(json.dumps({"text": user}, indent=2))
        (turn / "request.json").write_text(json.dumps({"model": reply.get("model"), "messages": messages}, indent=2))
        (turn / "reply.json").write_text(json.dumps(reply, indent=2, ensure_ascii=False))
        (turn / "tts.json").write_text(json.dumps(info, indent=2, ensure_ascii=False))
        sf.write(turn / "reply.wav", audio, KOKORO_SAMPLE_RATE)
        # timing.json only (timer.save would also add the turn to runs/latency.jsonl, the real conversations' log)
        (turn / "timing.json").write_text(json.dumps({"mode": "context_session", "events": timer.events,
                                                      "stages": timer.stages(), **timer.extra}, indent=2))
        history += [{"role": "user", "content": user}, {"role": "assistant", "content": reply["text"]}]
        tags = [f"{t['tag']}@{t.get('text')}" + (f" (dropped: {t['dropped']})" if "dropped" in t else "")
                for c in info["chunks"] for t in c["tags"]]
        print(f"{i:2d} you: {user}\n   robot{' [' + info['mood'] + ']' if info.get('mood') else ''}: {reply['text']}"
              + (f"\n   tags: {', '.join(tags)}" if tags else ""))
    print(f"-> {out}   (replay: cd .. && uv run gesture live --replay-session speech/runs/_context/{args.name})")


if __name__ == "__main__":
    main()
