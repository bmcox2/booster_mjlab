"""Questions to the talk (presentation_plan.md P3b; P4 adds the Q&A mode's own rules, nudges and interruptions).

One exchange = listen, then a normal conversation turn (speech.loop.Pipeline.run_turn) whose prompt also holds the talk.
The mic is off while Talos speaks, and all through the talk itself: only a raised hand or the Q&A turns it on.
"""

from pathlib import Path

from speech import context
from speech.present.deck import Deck
from speech.present.script import Script
from speech.timing import TurnTimer

REMINDER = ("Your talk is over and you're taking questions from the room; this is one. Answer it in two to four short "
            "sentences. If you don't know, say so.")


def aside_reminder(deck: Deck, n: int) -> str:
    return (f"You're in the middle of your talk, on slide {n} (\"{deck.slides[n - 1].title}\"), and someone raised their hand "
            "to ask this. Answer in one or two short sentences. You go on with the talk right after, so don't end with a "
            "question and don't announce what comes next.")


def talk_prompt(deck: Deck, script: Script) -> str:
    """What the language model should know about the talk (stable, so it stays in the prompt cache)."""
    slides = "\n\n".join(f"Slide {x.n}, \"{x.title}\":\n" + " ".join(context.strip(line.text) for line in sec.lines)
                         for x, sec in zip(deck.slides, script.slides, strict=True))
    return (f"Right now you're giving a talk to a room of people, with slides: \"{deck.title}\". This is your script. Use it "
            "to understand questions about the talk, but answer in fresh words instead of repeating it.\n\n" + slides)


class Questions:
    def __init__(self, pipeline, listener, out_dev):
        self.pipeline, self.listener, self.out_dev = pipeline, listener, out_dev
        listener.pause()

    def ask(self, turn: Path, reminder: str, wait_s: float, stop, token) -> dict | None:
        """Wait for someone to speak and answer them -> the turn's record; None = nobody spoke, or stop() came true."""
        while True:
            self.listener.resume()
            try:
                u = self.listener.next_utterance(timeout_s=wait_s, stop=stop)
            finally:
                self.listener.pause()
            if u is None:
                return None
            timer = TurnTimer(start=u.speech_end)
            timer.mark("endpoint", u.endpoint)
            timer.extra["vad"] = u.info()
            self.pipeline.llm.cfg["turn_reminder"] = reminder
            record = self.pipeline.run_turn(u.audio, turn, timer, self.out_dev, mode="live", cancel=token)
            if "skipped" not in record:  # a cough isn't a question: listen again
                return record

    def close(self) -> None:
        self.listener.close()
