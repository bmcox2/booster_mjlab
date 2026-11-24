"""Barge-in detection: is the person talking over the robot? (notes/barge_in_plan.md, B2)

While the robot speaks, the mic hears two voices: the person's and the robot's own (echo from the speaker).
Silero VAD says "speech" for both, so the detector also asks "is the mic louder than the robot's own voice
should make it?":

    predicted echo (dB) = playback loudness (dB) + echo ratio (dB)
    person speaking     = VAD probability >= threshold  AND  mic >= predicted echo + echo_margin_db

"Playback loudness" is the loudest 20 ms block played within +-100 ms of the mic frame (the sound card's output and
input delays are not known exactly). The echo ratio (how much quieter the robot's voice is at the mic than in the
speaker signal) is learned as the robot talks, over the last ~5 s of frames where nobody was detected, as the
**90th percentile** of mic dB - playback dB, not the median: speech loudness swings 15+ dB within those 200 ms, so
most frames sit far under the loudest block, and a median would expect far too little echo (found on the bench
2026-11-24: median -35 dB for a true -20 dB echo, 6 false ducks per reply). It starts from echo_ratio_db (0 dB: a loud
echo, so nothing triggers until it has learned) and carries over from reply to reply. Frames louder than the current
prediction + margin are never learned from (they may be the person).

Decisions, per run of person frames (gaps up to unduck_ms belong to the same run):
    duck    the run has min_speech_ms of speech: lower the robot's volume (B3; logged only in shadow mode)
    stop    the run is still going confirm_ms after it started: interrupt the reply
    unduck  the run ended before confirm_ms (a "yeah", a cough): volume back

Also here: the per-turn recording of what the mic heard while the robot talked (duplex.wav: mic + the robot's
voice as sent to the speaker, both 16 kHz, on one time line) and bargein.json (every frame's numbers, the
decisions). bench/bargein_bench.py replays them with other settings.
"""

from __future__ import annotations

import collections
import json
from pathlib import Path

import numpy as np

FRAME_S = 512 / 16000  # one mic frame (vad.FRAME)


def db(rms: float) -> float:
    return 20.0 * np.log10(max(float(rms), 1e-6))  # 1e-6 = -120 dB, "silent"


class BargeInDetector:
    SILENT_DB = -50.0  # playback quieter than this = the robot is between words (no echo to expect)
    LEARN_FRAMES = 150  # ~5 s of frames for the echo ratio
    MIN_LEARNED = 10
    PERCENTILE = 90

    def __init__(self, cfg: dict):
        self.threshold = cfg.get("threshold", 0.7)
        self.min_speech_s = cfg.get("min_speech_ms", 300) / 1000
        self.confirm_s = cfg.get("confirm_ms", 700) / 1000
        self.unduck_s = cfg.get("unduck_ms", 100) / 1000
        self.margin_db = cfg.get("echo_margin_db", 6.0)
        self.ratio_db = float(cfg.get("echo_ratio_db", 0.0))
        self.learned: collections.deque = collections.deque(maxlen=self.LEARN_FRAMES)
        self.start_reply()

    def start_reply(self) -> None:
        self.run_start = self.last_person = None
        self.voiced = 0.0
        self.ducked = self.stopped = False
        self.frames: list[list] = []  # [t, prob, mic dB, playback dB, predicted echo dB, person]
        self.actions: list[dict] = []
        self.ratio_at_start = self.ratio_db

    def feed(self, t: float, mic_rms: float, prob: float, ref_rms: float) -> tuple[bool, str | None]:
        """One mic frame (t = time at its end). Returns (person speaking in this frame, decision or None)."""
        mic_db, ref_db = db(mic_rms), db(ref_rms)
        echo = ref_db > self.SILENT_DB
        pred_db = ref_db + self.ratio_db if echo else -120.0
        person = prob >= self.threshold and mic_db >= pred_db + self.margin_db
        action = None
        if person:
            if self.run_start is None:
                self.run_start, self.voiced = t - FRAME_S, 0.0
            self.voiced += FRAME_S
            self.last_person = t
            if not self.ducked and self.voiced >= self.min_speech_s - 1e-9:
                self.ducked, action = True, "duck"
        elif self.run_start is not None and t - self.last_person > self.unduck_s:
            if self.ducked and not self.stopped:
                action = "unduck"
            self.run_start, self.ducked, self.voiced = None, False, 0.0
        if (self.run_start is not None and self.ducked and not self.stopped
                and t - self.run_start >= self.confirm_s - 1e-9):
            self.stopped, action = True, "stop"
        # Only the robot's voice: learn its level at the mic. Frames louder than the echo could be (the person, not
        # loud or long enough to count) are left out. Not enough on the laptop speakers, where your voice is only ~5 dB
        # above the echo: talking over it for 10 s raised the estimate by 7 dB (session 2026-11-24_01-40-07, turn 8).
        # Skipping frames near "maybe the person" instead was worse (stuck too low: 29 false ducks). The level gate
        # needs echo cancellation in front of it (B3).
        if echo and self.run_start is None and not person and mic_db < pred_db + self.margin_db:
            self.learned.append(mic_db - ref_db)
            if len(self.learned) >= self.MIN_LEARNED:
                self.ratio_db = float(np.percentile(self.learned, self.PERCENTILE))
        self.frames.append([round(t, 3), round(prob, 3), round(mic_db, 1), round(ref_db, 1), round(pred_db, 1),
                            int(person)])
        if action:
            self.actions.append({"t": round(t, 3), "action": action, "voiced_s": round(self.voiced, 3),
                                 "run_s": round(t - self.run_start, 3) if self.run_start is not None else None,
                                 "mic_db": round(mic_db, 1), "echo_db": round(pred_db, 1)})
        return person, action

    def summary(self, t0: float) -> dict:
        """For bargein.json: times relative to t0."""
        rel = lambda t: round(t - t0, 3)
        return {"echo_ratio_db": {"start": round(self.ratio_at_start, 2), "end": round(self.ratio_db, 2)},
                "actions": [{**a, "t": rel(a["t"])} for a in self.actions],
                "frames_columns": ["t", "prob", "mic_db", "playback_db", "echo_db", "person"],
                "frames": [[rel(f[0]), *f[1:]] for f in self.frames]}


def playback_level(levels, t: float, window_s: float = 0.1) -> float:
    """Loudest block the speaker played within +-window_s of a mic frame ending at t (levels: (time, rms))."""
    lo, hi = t - FRAME_S - window_s, t + window_s
    return max((rms for at, rms in list(levels) if lo <= at <= hi), default=0.0)


# --------------------------------------------------------------------------------------------- recording

def resample_24k_to_16k(x: np.ndarray) -> np.ndarray:
    """24 kHz -> 16 kHz (x2 up, low-pass at 7.2 kHz, /3 down), numpy only (the robot's speech venv has no scipy)."""
    if len(x) == 0:
        return np.zeros(0, np.float32)
    up = np.zeros(2 * len(x), np.float64)
    up[::2] = x
    n = np.arange(-48, 49)
    cutoff = 7200 / 48000  # of the 48 kHz rate, below 8 kHz (16 kHz Nyquist)
    h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(len(n))
    h *= 2 / h.sum()  # x2: the zeros halved the level
    return np.convolve(up, h, mode="same")[::3].astype(np.float32)


class DuplexRecorder:
    """Mic frames and the speaker's blocks while the robot thinks and talks, on one time line."""

    RATE = 16000

    def __init__(self, t_start: float):
        self.t_start = t_start
        self.mic: list[tuple[float, np.ndarray]] = []  # (time at the frame's end, 512 samples)

    def add_mic(self, frame: np.ndarray, t: float) -> None:
        self.mic.append((t, frame))

    def build(self, played: list[tuple[float, np.ndarray]], play_rate: int) -> np.ndarray:
        """(samples, 2): column 0 the mic, column 1 the robot's voice as it reached the speaker. played: the
        Player's blocks, (time the block starts playing, samples)."""
        if not self.mic:
            return np.zeros((0, 2), np.float32)
        mic = np.concatenate([f for _, f in self.mic])
        mic_t0 = self.mic[0][0] - len(self.mic[0][1]) / self.RATE  # frames arrive back to back
        out = np.zeros((len(mic), 2), np.float32)
        out[:, 0] = mic
        if played:
            voice = np.concatenate([b for _, b in played])  # the callback runs back to back: one signal
            voice = resample_24k_to_16k(voice) if play_rate == 24000 else voice
            k = round((played[0][0] - mic_t0) * self.RATE)
            a, b = max(0, k), min(len(out), k + len(voice))
            if b > a:
                out[a:b, 1] = voice[a - k:b - k]
        return out


def save_turn(turn: Path, duplex: np.ndarray, info: dict) -> None:
    import soundfile as sf

    turn.mkdir(parents=True, exist_ok=True)
    if len(duplex):
        sf.write(turn / "duplex.wav", duplex, DuplexRecorder.RATE, subtype="PCM_16")
    (turn / "bargein.json").write_text(json.dumps(info, ensure_ascii=False))
