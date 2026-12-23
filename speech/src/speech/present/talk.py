"""The talk controller (presentation_plan.md P3b): Talos gives the whole talk by itself.

    ready -> opening (slide 1) -> slide ... -> closing_talk (last slide) -> qa -> closing -> done
                                    |  ^
                                    v  |  paused, aside (someone raised a hand)

- Each slide's lines go through the same stream_reply as a conversation (ScriptedModel stands in for the LLM, CachedTTS
  for the voice), so timing, gestures and stopping are the ones already in use.
- Router passes what stream_reply reports on to the body, and turns {slide:next} into a slide change at its word.
- A button takes effect when the sentence is over: the talk is cut in the pause between two lines, never inside a word.
- Before each slide the talk looks at the clock: running late, it leaves out (opt) lines, then @optional slides.

Everything it does goes to talk.jsonl; each stretch of speech is a turn folder (turn_NNN_slide_NN), like a conversation's,
so `gesture live --replay-session` and `gesture live-video` work on a talk too. Started by speech/present/run.py.
"""

import json
import queue
import threading
import time
from pathlib import Path

import numpy as np

from speech import context
from speech.audio import save_wav
from speech.cancel import CancelToken
from speech.present import qa
from speech.present import script as s
from speech.present.deck import Deck, clock
from speech.present.rehearse import BREATH_S, SLIDE_OFF, TALK_OFF
from speech.present.viewer import SlideServer
from speech.streaming import Player, finish_piece, pause_after, stream_reply
from speech.timing import TurnTimer
from speech.tts import SAMPLE_RATE

AHEAD_S = 6.0  # a line is handed over once less than this is left to play (the body plans a few lines ahead, not 20)
DROP_LATE, SKIP_LATE = 0.10, 0.25  # late by this share of what is left: no (opt) lines / skip @optional slides
ASIDE_WAIT_S = 8.0  # someone raised a hand: how long to wait for them to speak
# Questions at the end (config.toml [present.qa]): this long without one and Talos asks for one; again, and the talk closes.
QA = {"wait_s": 6.0, "last_wait_s": 8.0, "max_s": 300.0}
STOPS = ("pause", "next", "back", "hand_up", "qa", "end")


class ScriptedModel:
    """The LLM's place in stream_reply: "writes" the script's lines, each when the speaker is about to need it."""

    def __init__(self, lines: list[s.Line], router: "Router", ahead_s: float):
        self.lines, self.router, self.ahead_s = lines, router, ahead_s

    def reply(self, messages, on_text, cancel=None) -> dict:
        given = 0  # pieces
        for line in self.lines:
            # not before the line before it has been voiced: only then is it known how much is left to play
            while (self.router.pieces < given or self.router.ahead() > self.ahead_s) and not (cancel and cancel.is_set()):
                time.sleep(0.01)
            if cancel and cancel.is_set():
                break
            on_text(s.play_text([line]))
            given += bool(context.strip(line.text))
        return {"text": " ".join(line.text for line in self.lines), "first_token_seconds": 0.0,
                "first_sentence_seconds": 0.0, "total_seconds": 0.0, "provider": "script", "model": "script.md"}


class Router:
    """GestureClient's place in stream_reply: {slide:*} tags go to the viewer, everything else on to the body."""

    def __init__(self, gesture, server: SlideServer, log):
        self.gesture, self.server, self.log = gesture, server, log
        self.section: int | None = None  # the slide a script line belongs to; None = a live answer
        self.scripted = False
        self.pieces, self.ends_at = 0, 0.0  # voiced so far in this reply, and when they will be over
        self.flips: list[dict] = []

    def __getattr__(self, name):  # start_turn, duck, submit, wait...
        return getattr(self.gesture, name)

    def ahead(self) -> float:
        return self.ends_at - time.monotonic()

    def live_event(self, kind: str, data: dict) -> None:
        if kind == "begin":
            self.flips = []
            if self.scripted:
                data = {**data, "pre_start": False}  # the voice is ready: no need to guess the first gesture
        elif kind == "piece":
            self.ends_at = data["play_time"] + len(data["audio"]) / data["sample_rate"]
            self.pieces += 1
            if not self.scripted:
                self.server.update(line=data["text"])
            for tag in data["tags"]:
                if tag["tag"].startswith("slide:"):
                    self._slide(tag, data)
        elif kind == "cancel":
            self.server.cancel()
        elif kind == "end":
            for f in self.flips:  # against when the word was really heard
                played = data["played"][f["piece"]] if f["piece"] < len(data["played"]) else None
                if played is not None:
                    self.log("flip_word", slide=f["slide"], word=f["word"],
                             off_ms=round((f["at"] - played - f["start"]) * 1000, 1))
        self.gesture.live_event(kind, data)

    def _slide(self, tag: dict, piece: dict) -> None:
        name = tag["tag"][6:]
        slide = (self.section or self.server.slide) + 1 if name == "next" else int(name)
        if slide > len(self.server.deck.slides):
            self.log("no_such_slide", slide=slide)
            return
        at = piece["play_time"] + tag["start"]
        self.server.show(slide, at)
        self.flips.append({"slide": slide, "at": at, "start": tag["start"], "piece": piece["index"], "word": tag.get("text")})


class SteadyTTS:
    """A line that can't be voiced (its file is gone, and no engine answers) is skipped instead of ending the talk."""

    def __init__(self, tts, log):
        self.tts, self.log = tts, log

    def synthesize(self, text: str, voice: str | None = None):
        misses = self.tts.misses
        try:
            audio, info = self.tts.synthesize(text, voice)
        except Exception as e:
            print(f"(couldn't voice '{text[:50]}...': {e})")
            self.log("not_voiced", text=text, error=str(e)[:200])
            return np.zeros(SAMPLE_RATE // 10, np.float32), {"voice": None, "synthesize_seconds": 0.0, "words": []}
        if self.tts.misses > misses:
            self.log("cache_miss", text=text, engine=info.get("engine"))
        return audio, info


class Talk:
    def __init__(self, deck: Deck, script: s.Script, server: SlideServer, tts, player: Player, gesture, stream_cfg: dict,
                 session: Path, stock: dict[str, str], questions=None, log=None, breath_s: float = BREATH_S,
                 qa_cfg: dict | None = None, styles: dict[str, dict] | None = None):
        """`tts`: a CachedTTS with every line voiced. `questions`: speech.present.qa.Questions; None = no questions.
        `styles`: how the body behaves in the "talk" (already on) and in "qa" (GestureClient.style)."""
        self.deck, self.script, self.server, self.player = deck, script, server, player
        self.log = log or (lambda event, **fields: None)
        self.router = gesture if isinstance(gesture, Router) else Router(gesture, server, self.log)
        self.tts, self.stream_cfg, self.session = SteadyTTS(tts, self.log), stream_cfg, session
        self.stock = {name: s.Line(text) for name, text in stock.items()}
        self.questions, self.breath_s = questions, breath_s
        self.qa_cfg, self.styles = {**QA, **(qa_cfg or {})}, styles or {}
        self.style, self.style_log = "talk", {}  # the one that is on; {turn it began with: what was sent}, for replays
        self.style_new = False
        self.N = len(deck.slides)
        self.seconds = {t: len(finish_piece(t, *tts.synthesize(t), SAMPLE_RATE, stream_cfg)[0]) / SAMPLE_RATE
                        for lines in [*(x.lines for x in script.sections), *([x] for x in self.stock.values())]
                        for t, _ in s.pieces(lines)}
        self.held: list[str] = []  # buttons for the next waiting state
        self.target = 1  # where next / back leads
        self.turns = 0
        self.token: CancelToken | None = None
        self.t0 = time.monotonic()  # when the talk would have started, had every slide so far kept to its plan
        self.on, self.since = None, 0.0  # the slide being given, and since when
        self.took: dict[int, float] = {}
        self.stats = {"touches": 0, "asides": 0, "answers": 0, "dropped_lines": 0, "skipped_slides": 0, "gaps_s": 0.0}

    # --- the talk ---

    def run(self, first: int = 1, wait: bool = True) -> dict:
        """Give the talk from slide `first`; `wait` = when Start is pressed. -> the summary (also in talk.json)."""
        finished = False
        self.server.show(first)
        self.server.update("ready", line="")
        try:
            if wait:
                first = self._ready(first)
            begin = time.monotonic()
            self.t0 = begin - sum(x.budget_s for x in self.deck.slides[:first - 1])
            self.log("start", slide=first)
            command = self._slides(first)
            self._enter(None)
            talk_s = time.monotonic() - begin
            if command != "end" and self.questions:
                self._qa()
            self._style("talk")
            self.server.update("closing", line="")
            self._say(self.script.closing.lines, "closing", "closing", stops=("end",))
            finished = True
        except KeyboardInterrupt:
            print("\nstopped.")
            self.log("stopped")
            self.server.cancel()
            self.server.show(0)
            self._enter(None)
            talk_s = sum(self.took.values())
        self.server.update("done", line="")
        return self._summary(finished, first, talk_s)

    def _ready(self, first: int) -> int:
        while (c := self._command()) not in ("start", "resume"):
            if c in ("next", "back"):
                first = self._step(c, self.N)
                self.server.show(first)
        self.stats["touches"] = 0  # getting ready isn't stepping in
        return first

    def _slides(self, n: int) -> str | None:
        """Every slide from n on -> "qa" / "end" if a button ended it."""
        todo = None
        while n <= self.N:
            if todo is None:
                self._enter(n)
                if n == self.N and self.questions:
                    self.questions.prepare()
                todo = self._on_time(n, self.script.slides[n - 1].lines, fresh=True)
            else:
                todo = self._on_time(n, todo)
            state = "opening" if n == 1 else "closing_talk" if n == self.N else "slide"
            said, command = self._say(todo, state, f"slide_{n:02d}", slide=n, stops=STOPS)
            todo = todo[said:]
            if not todo:
                if n < self.N and self.server.slide == n:  # no {slide:next}, or its word had no time
                    self.log("flip_missing", slide=n)
                    self.server.show(n + 1)
                n, todo = n + 1, None
            if command == "pause":
                command, jump = self._pause()
                if jump:
                    n, todo = jump, None
            elif command in ("next", "back"):
                n, todo = self.target, None
            if command == "hand_up" and n <= self.N:
                command = self._aside(n)
                if self.server.slide != n:  # the answer may have gone to another slide
                    self.server.show(n)
            if command in ("qa", "end"):
                return command
        return None

    def _enter(self, n: int | None) -> None:
        """Slide n begins: the clock of the one before stops."""
        now = time.monotonic()
        if self.on is not None:
            self.took[self.on] = self.took.get(self.on, 0.0) + now - self.since
        self.on, self.since = n, now
        if n is not None and self.server.slide != n:
            self.server.show(n)

    def _on_time(self, n: int, lines: list[s.Line], fresh: bool = False) -> list[s.Line]:
        """The lines to say on slide n, given the time: how late would the talk end if everything were said?"""
        def length(xs):
            return sum(self.seconds.get(t, 0.0) for t, _ in s.pieces(xs))

        rest = self.breath_s + length(lines) + sum(self.breath_s + length(x.lines) for x in self.script.slides[n:])
        late = time.monotonic() - self.t0 + rest - self.deck.budget_s
        share = late / sum(x.budget_s for x in self.deck.slides[n - 1:])
        out = lines
        if fresh and share > SKIP_LATE and self.deck.slides[n - 1].optional and n < self.N:
            out = [self.stock["skip"]]
            self.stats["skipped_slides"] += 1
        elif share > DROP_LATE:
            out = [x for x in lines if not x.optional]
            self.stats["dropped_lines"] += len(lines) - len(out)
        if fresh or len(out) < len(lines):
            self.log("slide", slide=n, late_s=round(late, 1), late_share=round(share, 3),
                     plan=("skip" if out and out[0] is self.stock["skip"] else "short" if len(out) < len(lines) else "full"))
        return out

    # --- the other states ---

    def _pause(self) -> tuple[str, int | None]:
        """-> (the button that ended the pause, the slide to go on with if next / back were used)."""
        self.server.update("paused", line="")
        self.log("paused")
        jump = None
        while True:
            c = self._command()
            if c in ("next", "back"):
                jump = self._step(c, self.N)
                self.server.show(jump)
            elif c in ("resume", "start", "hand_up", "qa", "end"):
                return c, jump

    def _aside(self, n: int) -> str | None:
        """Someone raised a hand: one question, then the talk goes on. -> "qa" / "end" if pressed meanwhile."""
        self.stats["asides"] += 1
        self.log("aside", slide=n)
        if not self.questions:
            return self._say([self.stock["later"]], "aside", "aside", stops=("qa", "end"))[1]
        self.questions.prepare()
        self._style("qa")
        command = self._say([self.stock["hand_up"]], "aside", "aside", stops=("resume", "qa", "end"))[1]
        answer = "none"
        if command is None:
            answer, command = self._answer(qa.aside_reminder(self.questions.aside, self.deck, n), ASIDE_WAIT_S)
        self._style("talk")
        if command in ("qa", "end"):
            return command
        nobody = answer == "none" and command is None
        return self._say([self.stock["nobody" if nobody else "back"]], "aside", "aside", stops=("qa", "end"))[1]

    def _qa(self) -> None:
        """Question after question. When nobody asks, Talos invites one, once before the first question and once after;
        still nobody, or the time is up: the closing."""
        self.server.update("qa", line="")
        self.log("qa")
        self.questions.prepare()
        self._style("qa")
        c, begin, invited, answered = self.qa_cfg, time.monotonic(), set(), False
        wait_s = c["wait_s"]
        while time.monotonic() - begin < c["max_s"]:
            answer, command = self._answer(None, wait_s)
            if command or answer == "failed":
                return
            if answer == "answered":
                answered, wait_s = True, c["wait_s"]
                continue
            line = "more" if answered else "nudge"
            if line in invited:
                return
            invited.add(line)
            self.log("invite", line=line)
            if self._say([self.stock[line]], None, line, stops=("end",))[1]:
                return
            wait_s = c["last_wait_s"]
        self.log("qa_time_up")

    def _style(self, name: str) -> None:
        """How the body behaves from here on. Noted with the next turn's name, so a replay changes it there too."""
        if name != self.style and name in self.styles:
            self.style, self.style_new = name, True
            self.router.style(self.styles[name])

    def _answer(self, reminder: str | None, wait_s: float) -> tuple[str, str | None]:
        """Listen for a question and answer it. -> ("answered" / "none" / "failed", a button pressed meanwhile). The
        button stops the listening; an answer that has begun is finished."""
        stop, command, got = threading.Event(), None, []
        self.token = CancelToken()
        self.router.scripted, self.router.section = False, None

        def press(c: str) -> None:
            nonlocal command
            if c in ("next", "back"):
                self.server.show(self._step(c, self.N))
            elif c in ("resume", "qa", "end") and not (c == "qa" and self.server.state == "qa"):
                command = c
                stop.set()

        self.server.update(line="(listening)")
        try:
            self._watch(lambda: got.append(self.questions.ask(lambda: self._turn("question"), reminder, wait_s, stop.is_set, self.token)), press)
        except Exception as e:  # neither language model answers, or the mic is gone
            print(f"(couldn't answer: {type(e).__name__}: {e})")
            self.log("answer_failed", error=f"{type(e).__name__}: {e}"[:300])
            self._say([self.stock["offline"]], None, "offline")
            return "failed", command
        if got[0] is None:
            return "none", command
        self.stats["answers"] += 1
        self.log("answer", turn=got[0].get("turn"), seconds=got[0].get("reply_audio_seconds"))
        return "answered", command

    # --- speaking ---

    def _say(self, lines: list[s.Line], state: str | None, name: str, slide: int | None = None,
             stops: tuple = ()) -> tuple[int, str | None]:
        """Say these lines. A button in `stops` ends it after the current sentence. -> (lines said, that button)."""
        spoken = [i for i, x in enumerate(lines) if context.strip(x.text)]  # a line of only tags isn't a piece
        if not spoken:
            return len(lines), None
        texts = [t for t, _ in s.pieces(lines)]
        turn, timer, out = self._turn(name), TurnTimer(), []
        self.token = token = CancelToken()
        self.router.start_turn(turn)
        self.router.scripted, self.router.section = True, slide
        self.router.pieces, self.router.ends_at = 0, 0.0
        self.player.begin()  # forget when the last reply's pieces played
        if state:
            self.server.update(state)
        command, cut_at, done, shown = None, None, len(spoken), 0

        def work() -> None:
            out.append(stream_reply(ScriptedModel(lines, self.router, AHEAD_S), self.tts, [], timer,
                                    s.stream_config(self.stream_cfg), self.player, SAMPLE_RATE, print_text=False,
                                    on_event=self.router.live_event, cancel=token, lead_in_s=self.breath_s))

        def tick() -> None:
            nonlocal shown
            while shown < len(texts) and time.monotonic() >= self._voice_start(shown):
                print(f"  {texts[shown]}")
                self.server.update(line=texts[shown])
                self.log("line", slide=slide, line=texts[shown])
                shown += 1
            if cut_at is not None and time.monotonic() >= cut_at:
                token.set(command)

        def press(c: str) -> None:
            nonlocal command, cut_at, done
            if token.is_set():
                self.held.append(c)
            elif c == "resume" and command == "pause":  # changed their mind before the sentence was over
                command, cut_at, done = None, None, len(spoken)
            elif c in stops:
                if c in ("next", "back"):
                    self._step(c, self.N + 1)
                command = c
                cut_at, done = self._sentence_end(texts)
                if done == len(spoken):
                    cut_at = None  # the last line: it ends by itself

        self._watch(work, press, tick)
        self._save(turn, timer, slide, *out[0])
        self.stats["gaps_s"] += out[0][2]["gaps_s"]
        return (spoken[done - 1] + 1 if 0 < done < len(spoken) else len(lines) if done else 0), command

    def _voice_start(self, i: int) -> float:
        """When line i of what is being said began (not yet: infinity). The first one comes after a breath."""
        return self.player.started_at.get(i, float("inf")) + (self.breath_s if i == 0 else 0.0)

    def _sentence_end(self, texts: list[str]) -> tuple[float, int]:
        """When the line being spoken is over (its voice, not the pause after it), and how many lines that makes."""
        now, i = time.monotonic(), self.player.index
        start = self._voice_start(i)
        if now < start:  # nothing said yet (the breath before the first line)
            return now, 0
        return max(now, start + self.seconds.get(texts[i], 0.0) - pause_after(texts[i], self.stream_cfg) + 0.03), i + 1

    def _save(self, turn: Path, timer: TurnTimer, slide: int | None, reply: dict, audio: np.ndarray, info: dict) -> None:
        """The turn folder, as speech.loop writes it (not in latency.jsonl: nobody waited for this)."""
        turn.mkdir(parents=True, exist_ok=True)
        save_wav(turn / "reply.wav", audio, SAMPLE_RATE)
        for name, data in (("reply", reply), ("tts", {**info, "pre_start": False}),
                           ("timing", {"session": turn.parent.name, "turn": turn.name, "mode": "talk", "slide": slide,
                                       "reply_audio_seconds": info["audio_seconds"], "events": timer.events,
                                       **timer.extra})):
            (turn / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))

    # --- small things ---

    def _turn(self, name: str) -> Path:
        self.turns += 1
        turn = self.session / f"turn_{self.turns:03d}_{name}"
        if self.style_new:
            self.style_new, self.style_log[turn.name] = False, self.styles[self.style]
            self.session.mkdir(parents=True, exist_ok=True)
            (self.session / "styles.json").write_text(json.dumps(self.style_log, indent=1))
        return turn

    def _step(self, c: str, last: int) -> int:
        self.target = min(max(self.server.slide + (1 if c == "next" else -1), 1), last)
        return self.target

    def _command(self) -> str:
        """The next button (waits for it)."""
        if self.held:
            return self.held.pop(0)
        while True:  # with a timeout, so Ctrl-C gets through
            try:
                c = self.server.commands.get(timeout=0.2)
            except queue.Empty:
                continue
            self.stats["touches"] += 1
            return c

    def _watch(self, work, press, tick=lambda: None) -> None:
        """Run `work` on a thread; meanwhile hand buttons to `press` and call `tick` every 20 ms."""
        failed = []

        def run() -> None:
            try:
                work()
            except Exception as e:
                failed.append(e)

        thread = threading.Thread(target=run, daemon=True, name="talk")
        thread.start()
        try:
            while thread.is_alive():
                tick()
                try:
                    c = self.server.commands.get(timeout=0.02)
                except queue.Empty:
                    continue
                self.stats["touches"] += 1
                press(c)
        except KeyboardInterrupt:
            self.token.set("quit")
            thread.join(5)
            raise
        tick()
        if failed:
            raise failed[0]

    def _summary(self, finished: bool, first: int, talk_s: float) -> dict:
        plan = sum(x.budget_s for x in self.deck.slides[first - 1:])
        out = {"finished": finished, "from_slide": first, "talk_s": round(talk_s, 1), "plan_s": plan,
               "slides": [{"slide": n, "seconds": round(sec, 1), "plan_s": self.deck.slides[n - 1].budget_s}
                          for n, sec in sorted(self.took.items())],
               **{k: round(v, 3) for k, v in self.stats.items()}}
        self.log("done", **out)
        (self.session / "talk.json").write_text(json.dumps(out, indent=1))
        return out


def report(r: dict) -> str:
    """The summary for the terminal, against the exit criteria (E1: no touches, E2: the time)."""
    def off(seconds: float, plan: float, limit: float) -> str:
        share = seconds / plan - 1
        return f"{share:+.0%}" + (f"  more than {limit:.0%} off" if abs(share) > limit else "")

    out = ["", f"Talk {clock(r['talk_s'])}, planned {clock(r['plan_s'])}: {off(r['talk_s'], r['plan_s'], TALK_OFF)}"
           + ("" if r["finished"] else "  (stopped early)")]
    out += [f"  slide {x['slide']}: {clock(x['seconds'])} / {clock(x['plan_s'])}  {off(x['seconds'], x['plan_s'], SLIDE_OFF)}"
            for x in r["slides"]]
    out.append(f"Buttons pressed {r['touches']}, questions answered {r['answers']}, optional lines left out "
               f"{r['dropped_lines']}, slides skipped {r['skipped_slides']}, silent gaps {r['gaps_s']:.2f} s")
    return "\n".join(out)
