"""Barge-in B3 (notes/plans/barge_in_plan.md): echo reference, canceller, simulator (speech/echo.py).

    cd speech && uv run --with pytest pytest tests -q
"""

import collections

import numpy as np

from speech.bargein import resample_24k_to_16k
from speech.echo import (RATE, EchoSimulator, NoAec, ReferenceStream, StreamResampler, WebRtcAec, drain,
                         room_response)


def voice(seconds, rate, seed=0, syllables_hz=4.0):
    """Speech-like: noise shaped like a voice (more low than high frequencies), swelling a few times a second."""
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    x = np.cumsum(rng.standard_normal(n)) * 0.02
    x = x - np.convolve(x, np.ones(64) / 64, mode="same")  # remove the drift, keep a voice-like tilt
    env = 0.2 + 0.8 * np.sin(np.pi * syllables_hz * np.arange(n) / rate) ** 2
    x = x * env
    return (0.1 * x / np.sqrt(np.mean(x ** 2))).astype(np.float32)


def db(x):
    return 10 * np.log10(np.mean(np.asarray(x, np.float64) ** 2) + 1e-12)


def test_stream_resampler_matches_the_whole_signal_version():
    x = voice(1.0, 24000)
    r = StreamResampler()
    y = np.concatenate([r(x[i:i + 480]) for i in range(0, len(x), 480)])
    ref = resample_24k_to_16k(x)
    assert len(y) == len(ref) == 16000
    lag = 16  # the streaming filter is causal: 48 samples at 48 kHz = 16 at 16 kHz later
    np.testing.assert_allclose(y[lag + 100:-100], ref[100:-100 - lag], atol=1e-5)


def test_simulator_echo_level_and_delay():
    ref = voice(3.0, RATE)
    sim = EchoSimulator({"echo_db": -6, "delay_ms": 50, "decay_ms": 0})
    out = sim.offline(np.zeros_like(ref), ref)
    d = int(0.05 * RATE)
    assert abs(db(out[d:]) - db(ref[:-d]) + 6) < 0.5
    assert np.abs(out[:d - 1]).max() == 0  # nothing before the delay
    live = EchoSimulator({"echo_db": -6, "delay_ms": 50, "decay_ms": 0})  # the live path gives the same
    for i in range(0, len(ref), 320):
        live.push_reference(ref[i:i + 320], i)
    frames = np.concatenate([live.add(np.zeros(512, np.float32), i) for i in range(0, len(ref) - 512, 512)])
    np.testing.assert_allclose(frames, out[:len(frames)], atol=1e-6)


def test_room_response_from_settings():
    h = room_response(delay_ms=20, decay_ms=200, level_db=10)
    assert np.argmax(np.abs(h) > 0) == int(0.02 * RATE)
    assert abs(10 * np.log10(np.sum(h ** 2)) - 10) < 1e-6


class FakePlayer:
    def __init__(self):
        self.reference = collections.deque()


def run_live_chain(seconds, person=None, echo_db=10, aec=True):
    """The live path in duplex.py, on a fake clock: Player blocks (24 kHz, 20 ms) -> ReferenceStream -> simulated
    echo + optional person -> canceller. Returns (mic as heard, cancelled mic) at 16 kHz."""
    robot = voice(seconds, 24000, seed=1)
    player, ref = FakePlayer(), ReferenceStream()
    sim = EchoSimulator({"echo_db": echo_db, "delay_ms": 60, "decay_ms": 200, "noise_db": -60})
    canceller = WebRtcAec() if aec else NoAec()
    t0 = 100.0
    for k in range(len(robot) // 480):
        player.reference.append((t0 + k * 0.02, robot[k * 480:(k + 1) * 480]))
    heard, clean = [], []
    n_frames = int(seconds * RATE) // 512 - 2
    for i in range(n_frames):
        t = t0 + (i + 1) * 512 / RATE
        drain(player, ref, t + 0.05, [canceller, sim])
        frame = np.zeros(512, np.float32)
        if person is not None:
            frame += person[i * 512:(i + 1) * 512]
        frame = sim.add(frame, ref.index(t - 512 / RATE))
        heard.append(frame)
        clean.append(canceller.process(frame))
    return np.concatenate(heard), np.concatenate(clean)


def test_live_chain_removes_a_loud_robot_echo_and_keeps_the_person():
    seconds = 8.0
    heard, clean = run_live_chain(seconds, echo_db=10)
    late = slice(3 * RATE, len(clean))  # after the canceller has adapted
    removed = db(heard[late]) - db(clean[late])
    assert removed > 15, removed
    # A person talking from 4 s, 5 dB under the robot's echo at the mic
    person = np.zeros(int(seconds * RATE), np.float32)
    p = voice(3.0, RATE, seed=7, syllables_hz=3.0)
    person[4 * RATE:7 * RATE] = p
    win = slice(4 * RATE + 2000, 7 * RATE - 2000)
    person *= 10 ** ((db(heard[win]) - 5 - db(person[win])) / 20)
    heard_p, clean_p = run_live_chain(seconds, person=person, echo_db=10)
    before = db(person[win]) - db(heard[win])           # person over echo at the mic: -5 dB
    after = db(clean_p[win] - clean[win]) - db(clean[win])  # person over what is left of the echo
    assert abs(before + 5) < 0.5 and after > before + 12, (before, after)


def test_echo_probe_you_test_reports_the_k1_requirement():
    """bench/echo_probe.py step 4 on a made-up recording: the robot's echo at -25 dB, you 8 dB louder."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parents[1] / "bench"))
    from echo_probe import you_test
    from speech.echo import EchoSimulator

    robot = voice(6.0, RATE, seed=1)
    sim = EchoSimulator({"echo_db": 0, "delay_ms": 40, "decay_ms": 150, "noise_db": -70})
    s_speech = slice(RATE, 7 * RATE)
    v = np.zeros(14 * RATE, np.float32)
    v[s_speech] = robot
    m = sim.offline(np.zeros_like(v), v)
    s_you = slice(8 * RATE, 14 * RATE)
    on = np.flatnonzero(np.abs(v) > 1e-3)
    echo_db = db(m[on])
    you = voice(6.0, RATE, seed=9, syllables_hz=3.0)
    m[s_you] += you * 10 ** ((echo_db + 8 - db(you)) / 20)
    r = you_test(m, v, s_you, s_speech, on, m[:RATE], "1 m")
    assert abs(r["you_over_robot_voice_db"] - 8) < 2.0, r
    assert r["you_over_leftover_db"] > 15 and r["you_kept_db"] > -6, r
