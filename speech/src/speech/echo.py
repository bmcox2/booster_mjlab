"""Echo handling for barge-in (notes/plans/barge_in_plan.md, B3): what the robot plays, removed from what the mic hears.

Three pieces, each swappable from the config so the robot is a settings change, not a code change:

    ReferenceStream   the Player's output (24 kHz, 20 ms blocks, timed when they reach the speaker) turned into one
                      continuous 16 kHz signal with a clock: "the robot's voice" for the canceller and the simulator.
    EchoCanceller     [bargein] aec:
                        "webrtc"  WebRTC's echo canceller (AEC3, the one in Chrome), in this process, from the
                                  LiveKit SDK (`livekit`, ready-built for x86 and the K1's aarch64). It is given the
                                  exact samples we play, so no PipeWire / PulseAudio setup is needed anywhere.
                        "none"    pass the mic through: when the mic source already removed the echo (the Booster
                                  SDK's echo-cancelled `naec` stream, B4), or to compare.
    EchoSimulator     [bargein.simulate] (laptop + headset only): adds a robot-like echo of what is played (delay,
                      room response, level) and noise to the mic, so robot-like acoustics can be rehearsed without the
                      robot. Settings now; impulse-response and noise WAVs measured on the K1 later (B4).

Measured 2026-12-08 on the B2 laptop-speaker recordings: the canceller removes 17-27 dB of the robot's voice and keeps
the person's (~1 dB lost), so a person ~5 dB over the echo ends up ~20-28 dB over it.
"""

from __future__ import annotations

import collections
from pathlib import Path

import numpy as np

RATE = 16000  # the mic / VAD rate
CHUNK = RATE // 100  # 10 ms: what WebRTC's audio processing works in


# --------------------------------------------------------------------------------------------- reference

class StreamResampler:
    """24 kHz -> 16 kHz block by block, with the same filter as bargein.resample_24k_to_16k (x2 up, low-pass, /3),
    keeping the filter's memory between blocks so the joins are seamless. Blocks must be multiples of 3 samples."""

    def __init__(self) -> None:
        n = np.arange(-48, 49)
        cutoff = 7200 / 48000
        h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(len(n))
        self.h = h * 2 / h.sum()
        self.hist = np.zeros(len(self.h) - 1)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        up = np.zeros(2 * len(x))
        up[::2] = x
        buf = np.concatenate([self.hist, up])
        self.hist = buf[-(len(self.h) - 1):]
        return np.convolve(buf, self.h, mode="valid")[::3].astype(np.float32)


class ReferenceStream:
    """The robot's voice as one 16 kHz signal with a clock (absolute sample index <-> time.monotonic()).

    push() takes the Player's blocks in order. Sample i plays at about t0 + i / RATE; t0 is re-anchored when the
    blocks' own timestamps drift more than 20 ms from that (a stalled reader, clock drift)."""

    KEEP_S = 10.0

    def __init__(self, rate_in: int = 24000) -> None:
        self.resample = StreamResampler() if rate_in == 24000 else None
        self.n = 0  # samples pushed so far (absolute index of the next one)
        self.t0: float | None = None
        self.buf = np.zeros(0, np.float32)
        self.base = 0  # absolute index of buf[0]

    def push(self, at: float, block: np.ndarray) -> np.ndarray:
        """One block that starts playing at `at`. Returns it at 16 kHz."""
        y = self.resample(block) if self.resample else np.asarray(block, np.float32)
        if self.t0 is None or abs(self.time(self.n) - at) > 0.02:
            self.t0 = at - self.n / RATE
        self.buf = np.concatenate([self.buf, y])
        self.n += len(y)
        extra = len(self.buf) - int(self.KEEP_S * RATE)
        if extra > 0:
            self.buf, self.base = self.buf[extra:], self.base + extra
        return y

    def time(self, i: int) -> float:
        return (self.t0 or 0.0) + i / RATE

    def index(self, t: float) -> int:
        return round((t - (self.t0 or 0.0)) * RATE)


def drain(player, ref: ReferenceStream, until: float, sinks=()) -> None:
    """Move the Player's output blocks that play before `until` into `ref`, and hand each 16 kHz piece to the sinks
    (canceller, simulator) as sink.push_reference(samples, first_index)."""
    q = getattr(player, "reference", None)
    while q and q[0][0] <= until:
        at, block = q.popleft()
        first = ref.n
        y = ref.push(at, block)
        for s in sinks:
            s.push_reference(y, first)


# --------------------------------------------------------------------------------------------- cancellers

class NoAec:
    """No echo cancelling (the mic source did it, or a comparison)."""
    name = "none"

    def push_reference(self, samples: np.ndarray, first: int = 0) -> None:
        pass

    def process(self, frame: np.ndarray) -> np.ndarray:
        return frame


class WebRtcAec:
    """WebRTC AEC3 through livekit.rtc.AudioProcessingModule: 10 ms frames, int16. The mic frames (512 samples) are
    re-cut into 10 ms chunks; the output runs a constant 10 ms behind (one chunk of zeros at the start)."""
    name = "webrtc"

    def __init__(self, cfg: dict | None = None) -> None:
        from livekit import rtc

        cfg = cfg or {}
        self.rtc = rtc
        self.apm = rtc.AudioProcessingModule(
            echo_cancellation=True, high_pass_filter=cfg.get("high_pass_filter", True),
            noise_suppression=cfg.get("noise_suppression", False),  # off: it changes levels the detector compares
            auto_gain_control=cfg.get("auto_gain_control", False))
        if cfg.get("delay_hint_ms"):
            self.apm.set_stream_delay_ms(int(cfg["delay_hint_ms"]))
        self.ref_carry = np.zeros(0, np.float32)
        self.in_carry = np.zeros(0, np.float32)
        self.out = collections.deque([np.zeros(CHUNK, np.float32)])
        self.out_len = CHUNK

    def _frame(self, x: np.ndarray):
        pcm = (np.clip(x, -1.0, 1.0) * 32767).astype(np.int16)
        return self.rtc.AudioFrame(pcm.tobytes(), RATE, 1, len(pcm))

    def push_reference(self, samples: np.ndarray, first: int = 0) -> None:
        x = np.concatenate([self.ref_carry, samples])
        k = len(x) // CHUNK
        for i in range(k):
            self.apm.process_reverse_stream(self._frame(x[i * CHUNK:(i + 1) * CHUNK]))
        self.ref_carry = x[k * CHUNK:]

    def process(self, frame: np.ndarray) -> np.ndarray:
        x = np.concatenate([self.in_carry, frame])
        k = len(x) // CHUNK
        for i in range(k):
            f = self._frame(x[i * CHUNK:(i + 1) * CHUNK])
            self.apm.process_stream(f)
            self.out.append(np.frombuffer(f.data, np.int16).astype(np.float32) / 32767)
            self.out_len += CHUNK
        self.in_carry = x[k * CHUNK:]
        n = len(frame)
        got = []
        while n > 0:
            c = self.out[0]
            if len(c) <= n:
                got.append(self.out.popleft())
                n -= len(c)
            else:
                got.append(c[:n])
                self.out[0] = c[n:]
                n = 0
        self.out_len -= len(frame)
        return np.concatenate(got)

    def offline(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        """A whole recording (mic and reference on one 16 kHz time line, as in duplex.wav): reference first, chunk by
        chunk, like live. Returns the cancelled mic, same length (the 10 ms delay removed)."""
        n = len(mic) // CHUNK * CHUNK
        out = np.zeros(len(mic), np.float32)
        for i in range(0, n, CHUNK):
            self.apm.process_reverse_stream(self._frame(ref[i:i + CHUNK]))
            f = self._frame(mic[i:i + CHUNK])
            self.apm.process_stream(f)
            out[i:i + CHUNK] = np.frombuffer(f.data, np.int16).astype(np.float32) / 32767
        return out


def make_canceller(kind: str, cfg: dict | None = None):
    if kind in ("", "none", None):
        return NoAec()
    if kind == "webrtc":
        return WebRtcAec(cfg)
    raise ValueError(f"[bargein] aec = {kind!r}: use 'webrtc' or 'none'")


# --------------------------------------------------------------------------------------------- simulator

def load_mono(path: str | Path) -> np.ndarray:
    import soundfile as sf

    x, rate = sf.read(path, dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if rate != RATE:  # simple linear resampling is enough for a room response / background noise
        x = np.interp(np.arange(0, len(x) * RATE / rate) * rate / RATE, np.arange(len(x)), x).astype(np.float32)
    return x


def room_response(delay_ms: float = 60, decay_ms: float = 250, level_db: float = 0.0, ir: str | None = None,
                  seed: int = 0, ir_gain_db: float = 0.0) -> np.ndarray:
    """Impulse response from the speaker signal to the mic. ir = a WAV measured by bench/echo_probe.py (delay and level
    included): used exactly as measured, times ir_gain_db. Otherwise: silence for delay_ms, a direct sound, then a
    reverberant tail that has died down by 60 dB after decay_ms, scaled so the echo of a steady signal is level_db
    relative to it."""
    if ir:
        return (load_mono(ir) * 10 ** (ir_gain_db / 20)).astype(np.float32)
    d = int(delay_ms * RATE / 1000)
    rng = np.random.default_rng(seed)
    n = max(1, int(decay_ms * RATE / 1000))
    tail = rng.standard_normal(n) * np.exp(-6.9 * np.arange(n) / n) * 0.3  # 6.9 = ln(1000): -60 dB at the end
    h = np.concatenate([[1.0], tail])
    h = h / np.sqrt(np.sum(h ** 2))
    return np.concatenate([np.zeros(d), h * 10 ** (level_db / 20)]).astype(np.float32)


class EchoSimulator:
    """Adds a simulated echo of the robot's voice (and noise) to the mic, live. Settings ([bargein.simulate]):

        echo_db    echo level relative to the speaker signal (laptop measured ~0 dB; "K1-like loud": +10)
        delay_ms   speaker -> mic delay (laptop measured 32-71 ms)
        decay_ms   reverberation: time for the room tail to die down 60 dB
        ir         impulse-response WAV measured by bench/echo_probe.py instead of the three above (its own delay and
                   level; ir_gain_db makes it louder or quieter)
        noise_db   white noise level (dBFS RMS), or noise = a WAV looped (K1 fans / motors)
    """

    def __init__(self, cfg: dict, seed: int = 0) -> None:
        self.h = room_response(cfg.get("delay_ms", 60), cfg.get("decay_ms", 250), cfg.get("echo_db", 0.0),
                               cfg.get("ir"), seed, cfg.get("ir_gain_db", 0.0))
        self.noise = load_mono(cfg["noise"]) * 10 ** (cfg.get("noise_gain_db", 0.0) / 20) if cfg.get("noise") else None
        self.noise_rms = 10 ** (cfg["noise_db"] / 20) if cfg.get("noise_db") is not None else 0.0
        self.noise_pos = 0
        self.rng = np.random.default_rng(seed)
        self.echo = np.zeros(0, np.float32)  # echo on the reference's sample index, from self.base
        self.base = 0

    def push_reference(self, samples: np.ndarray, first: int) -> None:
        if first < self.base:
            return
        y = np.convolve(samples, self.h)
        end = first + len(y) - self.base
        if end > len(self.echo):
            self.echo = np.concatenate([self.echo, np.zeros(end - len(self.echo), np.float32)])
        a = first - self.base
        self.echo[a:a + len(y)] += y
        keep = int(10 * RATE)
        if len(self.echo) > 2 * keep:
            cut = len(self.echo) - keep
            self.echo, self.base = self.echo[cut:], self.base + cut

    def add(self, frame: np.ndarray, first: int) -> np.ndarray:
        """frame: mic samples whose first sample is at reference index `first` (ReferenceStream.index)."""
        out = frame.astype(np.float32).copy()
        a = first - self.base
        lo, hi = max(a, 0), min(a + len(frame), len(self.echo))
        if hi > lo:
            out[lo - a:hi - a] += self.echo[lo:hi]
        return out + self._noise(len(frame))

    def _noise(self, n: int) -> np.ndarray:
        if self.noise is not None:
            idx = (self.noise_pos + np.arange(n)) % len(self.noise)
            self.noise_pos = int(idx[-1] + 1)
            return self.noise[idx]
        if self.noise_rms:
            return (self.noise_rms * self.rng.standard_normal(n)).astype(np.float32)
        return np.zeros(n, np.float32)

    def offline(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        """A whole recording (mic and reference on one time line): mic + simulated echo + noise."""
        echo = np.convolve(ref, self.h)[:len(mic)]
        return (mic + echo + self._noise(len(mic))).astype(np.float32)
