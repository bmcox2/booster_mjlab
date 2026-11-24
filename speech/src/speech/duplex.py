"""Hands-free conversation with the mic always on (full duplex; notes/barge_in_plan.md B2).

The old hands-free loop (loop.hands_free) is half duplex: it stops listening while the robot answers. Here the
main thread never stops reading the mic; each turn (speech-to-text, LLM, voice) runs on a worker thread. Every
32 ms mic frame:

    robot state   idle      the robot is silent: frames go to the Endpointer as before (your next turn)
                  thinking  your turn ended, no voice yet: if you keep talking (merge_before_audio), the reply
                            is dropped and your two utterances become one turn
                  speaking  the robot's voice is playing: the BargeInDetector decides per frame whether *you*
                            are speaking (louder than its own echo); only those frames count for the Endpointer,
                            so its own voice never becomes a turn

In shadow mode ([bargein] shadow = true) the detector's decisions (duck / unduck / stop) are only logged, and
what you say while the robot talks is ignored (saved as heard_NN.wav). With shadow = false (B3) they act: duck =
lower the volume, stop = cancel the reply (speech/cancel.py), and what you said becomes the next turn.

Each turn folder gets duplex.wav (column 0 the mic, column 1 the robot's voice as sent to the speaker, 16 kHz,
from the end of your turn until echo_tail_ms after its voice stopped) and bargein.json (per-frame numbers and
decisions). bench/bargein_bench.py replays them with other settings.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np

from speech.audio import save_wav
from speech.bargein import BargeInDetector, DuplexRecorder, playback_level, save_turn
from speech.cancel import CancelToken
from speech.timing import TurnTimer
from speech.tts import KOKORO_SAMPLE_RATE
from speech.vad import SAMPLE_RATE, Listener


class DuplexConversation:
    def __init__(self, pipeline, cfg: dict, in_dev: int, out_dev: int, session: Path, listener=None):
        self.pipeline, self.cfg, self.out_dev, self.session = pipeline, cfg, out_dev, session
        self.bcfg = cfg.get("bargein", {})
        self.shadow = bool(self.bcfg.get("shadow", True))
        self.merge = bool(self.bcfg.get("merge_before_audio", True))
        self.echo_tail_s = cfg["vad"]["echo_tail_ms"] / 1000
        self.min_speech_s = cfg["vad"]["min_speech_ms"] / 1000
        self.listener = listener or Listener(cfg["vad"], in_dev)  # (tests pass a fake one)
        self.detector = BargeInDetector(self.bcfg)
        self.player = pipeline.player(out_dev)
        self.turn_number = 0
        self.thread: threading.Thread | None = None
        self.result: dict | None = None
        self.token: CancelToken | None = None
        self.turn: Path | None = None
        self.turn_audio: np.ndarray | None = None  # what you said for the running turn (for a merge)
        self.prefix: np.ndarray | None = None  # dropped turn's audio, put in front of the next utterance
        self.state = "idle"
        self.recorder: DuplexRecorder | None = None
        self.record_until: float | None = None  # after the voice stops: keep recording the echo tail
        self.ignore_until = 0.0  # echo tail: the mic doesn't count for a new turn until then
        self.heard: list[dict] = []  # utterances during the reply (ignored in shadow mode)

    # ------------------------------------------------------------------------------------------- state

    def robot_state(self) -> str:
        if self.thread is None or not self.thread.is_alive():
            return "idle"
        p = self.player
        if p.started_at:
            return "idle" if p.done.is_set() else "speaking"
        return "thinking"

    def run(self) -> None:
        mode = "shadow (detects and logs only)" if self.shadow else "on"
        print(f"Hands-free, mic always on; barge-in {mode}"
              + ("; Enter while it talks = interrupt it" if self.bcfg.get("key", True) else "")
              + ". Ctrl+C to quit.\n")
        try:
            while True:
                frame, t = self.listener.frames.get()
                self.step(frame, t)
        except KeyboardInterrupt:
            pass
        finally:
            if self.token is not None:
                self.token.set("quit")
            if self.thread is not None:
                self.thread.join(timeout=10)
            self.finish_recording()
            self.listener.close()
            self.pipeline.close()
        print(f"\nsaved {self.turn_number} turns in {self.session}")

    def step(self, frame: np.ndarray, t: float) -> None:
        state = self.robot_state()
        if state != self.state:
            self.transition(self.state, state, t)
            self.state = state
        if self.recorder is not None:
            self.recorder.add_mic(frame, t)
            if self.record_until is not None and t >= self.record_until:
                self.finish_recording()
        ep = self.listener.endpointer
        prob = self.listener.detector.prob(frame)
        gated = prob
        if state == "speaking":
            ref = playback_level(self.player.levels, t)
            person, action = self.detector.feed(t, float(np.sqrt(np.mean(frame * frame))), prob, ref)
            gated = prob if person else 0.0  # the robot's own voice must not become a turn
            if action:
                self.act(action, t)
        elif state == "idle" and t < self.ignore_until:
            gated = 0.0  # the speaker's ring-out
        utterance = ep.feed(frame, gated, t)
        if (state == "thinking" and self.merge and self.token is not None and not self.token.is_set()
                and ep.speaking and ep.voiced >= self.min_speech_s):
            print("(you're still talking: dropping that reply)")
            self.token.set("merge")
        if utterance is not None:
            utterance.endpoint = time.monotonic()
            self.on_utterance(utterance)

    def transition(self, old: str, new: str, t: float) -> None:
        if new == "idle":  # the reply ended (finished, cut, or nothing to say)
            stopped = self.detector.stopped and not self.shadow
            if old == "speaking" and not stopped:
                self.listener.endpointer.reset()  # whatever it collected was the robot's echo
                self.ignore_until = t + self.echo_tail_s
            self.record_until = t + (self.echo_tail_s if old == "speaking" else 0.0)

    def act(self, action: str, t: float) -> None:
        print(f"\n[barge-in{' (shadow)' if self.shadow else ''}] {action}")
        if self.shadow:
            return
        if action == "duck":
            self.player.set_gain(self.bcfg.get("duck_gain", 0.3))
        elif action == "unduck":
            self.player.set_gain(1.0)
        elif action == "stop" and self.token is not None:
            self.token.set("barge-in")

    # ------------------------------------------------------------------------------------------- turns

    def on_utterance(self, u) -> None:
        if self.thread is not None and self.thread.is_alive():
            if self.token is not None and self.token.is_set():
                self.thread.join()  # cut (merge / barge-in): let it wrap up, then answer this
            else:  # shadow mode, or a turn spoken over a reply that wasn't stopped: the old half-duplex rule
                self.heard.append({"speech_start": u.speech_start, "speech_end": u.speech_end,
                                   "audio": u.audio, "state": self.state})
                print("(heard you while talking: ignored" + (", shadow mode)" if self.shadow else ")"))
                return
        self.collect_previous()
        audio = u.audio
        if self.prefix is not None:  # you kept talking before the robot's voice started: one turn
            audio = np.concatenate([self.prefix, np.zeros(int(0.2 * SAMPLE_RATE), np.float32), audio])
            self.prefix = None
        self.start_turn(audio, u)

    def collect_previous(self) -> None:
        """The turn that just ended: if it was dropped before any voice played, keep what you said for a merge."""
        if self.result is None:
            return
        cut = self.result.get("interrupted")
        if cut and cut.get("reason") == "merge" and not cut.get("heard_text"):
            self.prefix = self.turn_audio
        self.result = None

    def start_turn(self, audio: np.ndarray, u) -> None:
        self.finish_recording()
        self.turn_number += 1
        self.turn = self.session / f"turn_{self.turn_number:02d}"
        self.token = CancelToken()
        self.pipeline.cancel = self.token  # the Enter key works from now on
        self.turn_audio = audio
        timer = TurnTimer(start=u.speech_end)
        timer.mark("endpoint", u.endpoint)
        timer.extra["vad"] = u.info()
        self.player.begin()  # so robot_state sees this reply's playback, not the last one's
        self.player.recording = []
        self.detector.start_reply()
        self.recorder = DuplexRecorder(time.monotonic())
        self.record_until = None
        self.heard = []
        self.state = "thinking"
        turn, token = self.turn, self.token

        def work():
            try:
                self.result = self.pipeline.run_turn(audio, turn, timer, self.out_dev, mode="live", cancel=token)
            except Exception as e:  # a failed turn must not end the conversation
                import traceback

                traceback.print_exc()
                self.result = {"error": str(e)}

        self.thread = threading.Thread(target=work, daemon=True, name=f"turn-{self.turn_number}")
        self.thread.start()

    def finish_recording(self) -> None:
        if self.recorder is None or self.turn is None:
            return
        played, self.player.recording = self.player.recording or [], None
        duplex = self.recorder.build(played, KOKORO_SAMPLE_RATE)
        t0 = self.recorder.t_start
        info = {"shadow": self.shadow, "settings": self.bcfg, "t0_monotonic": t0,
                **self.detector.summary(t0),
                "heard": [{"speech_start": round(h["speech_start"] - t0, 3), "speech_end": round(h["speech_end"] - t0, 3),
                           "state": h["state"], "file": f"heard_{i + 1:02d}.wav"} for i, h in enumerate(self.heard)]}
        for i, h in enumerate(self.heard):
            save_wav(self.turn / f"heard_{i + 1:02d}.wav", h["audio"], SAMPLE_RATE)
        save_turn(self.turn, duplex, info)
        self.recorder = None
        self.record_until = None
