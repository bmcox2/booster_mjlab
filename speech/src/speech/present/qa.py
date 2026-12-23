"""Questions to the talk (presentation_plan.md P3b, P4): at the end, or in the middle when someone raises a hand.

One exchange = listen, then a normal conversation turn (speech.loop.Pipeline.run_turn) in the Q&A mode
(character/modes/qa.md), whose prompt also holds both facts files and the talk's script. Two ways to listen:

    Questions         the mic is off while Talos answers (the K1 until barge-in is tuned there)
    OpenMicQuestions  the mic stays on and people can interrupt the answer ([bargein] enabled): speech/duplex.py, one
                      exchange at a time. What they say over it is answered too, before the exchange is over.

The mic is off during the talk itself (D3): only a raised hand or the Q&A turns it on.
"""

import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path

from speech import context
from speech.duplex import DuplexConversation
from speech.present.deck import Deck
from speech.present.script import Script
from speech.timing import TurnTimer

WARM_S = 240.0  # the prompt cache forgets after 5 minutes without a request


def aside_reminder(template: str, deck: Deck, n: int) -> str:
    return template.format(n=n, title=deck.slides[n - 1].title)


def talk_prompt(deck: Deck, script: Script) -> str:
    """What the language model should know about the talk (stable, so it stays in the prompt cache)."""
    slides = "\n\n".join(f"Slide {x.n}, \"{x.title}\". On it: {'; '.join(x.text.splitlines()) or 'only a picture'}.\nYou say: "
                         + " ".join(context.strip(line.text) for line in sec.lines)
                         for x, sec in zip(deck.slides, script.slides, strict=True))
    return (f"The talk you're giving is called \"{deck.title}\". Its {len(deck.slides)} slides and your script follow. Use "
            "them to understand questions about the talk, but answer in fresh words instead of repeating them.\n\n" + slides)


class Questions:
    def __init__(self, pipeline, listener, out_dev, aside: str = ""):
        """`aside`: the reminder for a question in the middle of the talk (modes/qa.md aside_reminder)."""
        self.pipeline, self.listener, self.out_dev, self.aside = pipeline, listener, out_dev, aside
        self.reminder = pipeline.llm.cfg.get("turn_reminder", "")
        self.warm_at = -1e9
        listener.pause()

    def prepare(self) -> None:
        """Questions are near: put the long prompt in the cache (in the background), so the first answer isn't slower
        than the rest. The talk makes no language model calls, so what the start put there is gone by now."""
        if time.monotonic() - self.warm_at < WARM_S:
            return
        self.warm_at = time.monotonic()
        threading.Thread(target=self.pipeline.llm.prewarm, daemon=True, name="prewarm").start()

    def ask(self, new_turn: Callable[[], Path], reminder: str | None, wait_s: float, stop, token) -> dict | None:
        """Wait for someone to speak and answer them -> the turn's record; None = nobody spoke for `wait_s`, or stop()
        came true. `new_turn` makes the folder of a turn once there is one; `reminder`: None = the mode's own."""
        self.pipeline.llm.cfg["turn_reminder"] = self.reminder if reminder is None else reminder
        record = self._exchange(new_turn, wait_s, stop, token)
        if record is not None:
            self.warm_at = time.monotonic()
        return record

    def _exchange(self, new_turn, wait_s, stop, token) -> dict | None:
        turn = None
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
            turn = turn or new_turn()
            record = self.pipeline.run_turn(u.audio, turn, timer, self.out_dev, mode="live", cancel=token)
            if "skipped" not in record:  # a cough isn't a question: listen again
                return record

    def close(self) -> None:
        self.listener.close()


class OpenMicQuestions(Questions):
    def __init__(self, pipeline, listener, out_dev, aside: str = "", cfg: dict | None = None):
        super().__init__(pipeline, listener, out_dev, aside)
        self.duplex = _Duplex(pipeline, cfg, out_dev, listener)

    def _exchange(self, new_turn, wait_s, stop, token) -> dict | None:
        return self.duplex.exchange(new_turn, wait_s, stop, token)


class _Duplex(DuplexConversation):
    """The always-on-mic conversation, run for one exchange at a time in the talk's own turn folders."""

    def __init__(self, pipeline, cfg: dict, out_dev, listener):
        super().__init__(pipeline, cfg, None, out_dev, session=Path(), listener=listener)
        self.new_turn: Callable[[], Path] | None = None
        self.reuse = False  # the last turn came to nothing: the next one takes its folder
        self.record: dict | None = None  # the last answer of this exchange
        self.again = False  # they cut in: listen on

    def next_turn(self) -> Path:
        turn = self.turn if self.reuse else self.new_turn()
        self.reuse = False
        return turn

    def collect_previous(self) -> None:
        r = self.result
        super().collect_previous()  # (a merge keeps what they had said so far)
        if r is None:
            return
        if "error" in r:
            raise RuntimeError(r["error"])
        cut = r.get("interrupted") or {}
        self.reuse = "skipped" in r or (cut.get("reason") == "merge" and not cut.get("heard_text"))
        self.again = self.reuse or cut.get("reason") in ("merge", "barge-in")
        if not self.reuse:
            self.record = r

    def exchange(self, new_turn, wait_s: float, stop, token) -> dict | None:
        self.new_turn, self.record, self.reuse, self.prefix = new_turn, None, False, None
        self.thread = self.result = self.token = None
        self.state = "idle"
        self.player.reference.clear()  # the talk's own voice, long over
        self.listener.resume()
        begin = heard = time.monotonic()
        self.ignore_until = begin + self.echo_tail_s
        try:
            while True:
                if token.is_set():  # Ctrl-C
                    if self.token is not None:
                        self.token.set(token.reason)
                    if self.thread is not None:
                        self.thread.join(5)
                    return self.record
                try:
                    frame, t = self.listener.frames.get(timeout=0.1)
                    heard = time.monotonic()
                    self.step(frame, t)
                except queue.Empty:  # a mic that dropped out sends nothing
                    pass
                now = time.monotonic()
                if self.thread is not None:
                    if self.thread.is_alive() or (self.state != "idle" and now - heard < 1.0):
                        continue
                    self.thread, begin = None, now
                    self.collect_previous()
                    if not self.again:
                        return self.record
                if stop() or (now - begin > wait_s and (not self.listener.endpointer.speaking or now - heard > 2.0)):
                    return self.record
        finally:
            self.listener.pause()
            self.finish_recording()
            if self.body_ducked:
                self.pipeline.gesture.duck(False)
                self.body_ducked = False
