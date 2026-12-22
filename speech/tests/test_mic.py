"""Mic sources (speech/mic.py): the frames every source must deliver, and the Booster SDK adapter against a fake SDK
shaped like booster_robotics_sdk_python 1.6.3 (python_example/sdk_pybind_audio_example.py).

    cd speech && uv run --with pytest pytest tests -q
"""

import queue
import sys
import time
import types

import numpy as np

from speech.mic import FRAME, BoosterSdkMic, Rechunker, open_mic, pcm_to_float


def test_rechunker_makes_512_sample_frames_with_times():
    out = []
    r = Rechunker(lambda f, t: out.append((f, t)))
    r(np.arange(160, dtype=np.float32), 1.0)  # 10 ms pieces, like the SDK
    assert out == []
    for k in range(1, 7):
        r(np.arange(160 * k, 160 * (k + 1), dtype=np.float32), 1.0 + 0.01 * k)
    assert len(out) == 2
    np.testing.assert_array_equal(out[0][0], np.arange(512))
    np.testing.assert_array_equal(out[1][0], np.arange(512, 1024))
    assert all(len(f) == FRAME for f, _ in out)


def test_pcm_to_float_takes_one_interleaved_channel():
    pcm = np.array([[100, -200, 300], [400, -500, 600]], np.int16).ravel()
    np.testing.assert_allclose(pcm_to_float(pcm.tobytes(), 3, 1), [-200 / 32768, -500 / 32768])
    np.testing.assert_allclose(pcm_to_float(list(pcm), 3, 2), [300 / 32768, 600 / 32768])
    np.testing.assert_allclose(pcm_to_float(pcm.tobytes(), 1), pcm / 32768)


def fake_sdk(rate=16000):
    """A stand-in for booster_robotics_sdk_python with the attributes speech/mic.py uses."""
    br = types.ModuleType("booster_robotics_sdk_python")
    state = {"net_if": None, "started": False, "options": None}

    class Factory:
        def Init(self, domain, net_if):
            state["net_if"] = net_if

    class ChannelFactory:
        @staticmethod
        def Instance():
            return Factory()

    class Fmt:
        def __init__(self, ch=1):
            self.sample_rate_hz, self.channels, self.bits_per_sample = rate, ch, 16

    class Capture:
        def SetPreferredDevice(self, d): state["device"] = d
        def SetFrameCallback(self, fn): state["on_frame"] = fn
        def SetErrorCallback(self, fn): state["on_error"] = fn
        def Init(self, options): state["options"] = options
        def Start(self): state["started"] = True
        def Stop(self): state["started"] = False
        def Destroy(self): pass

        def GetInfo(self):
            return types.SimpleNamespace(state="running", published_frames=3, dropped_frames=0,
                                         actual_naec_format=Fmt(), actual_raw_format=Fmt(3))

    class AudioManager:
        def Init(self): pass
        def CreateCaptureStream(self): return Capture()

    class SdkPlayer:
        def Init(self, opts): state["player_opts"] = opts
        def Start(self): state["playing"] = True
        def PushPcmStream(self, data): state.setdefault("pushed", []).append(bytes(data))
        def Stop(self): state["playing"] = False
        def Destroy(self): pass

    AudioManager.CreatePlayer = lambda self: SdkPlayer()
    br.PlayerInitOptions = lambda: types.SimpleNamespace(source_type=None, source_uri="", sample_rate_hz=0, channels=0,
                                                         bits_per_sample=0)
    br.AudioSourceType = types.SimpleNamespace(kPcmStream="pcm_stream")
    br.ChannelFactory, br.AudioManager = ChannelFactory, AudioManager
    br.AudioCaptureStreamOptions = lambda: types.SimpleNamespace(enable_raw_pcm=False, enable_naec_pcm=False,
                                                                 requested_raw_format=None)
    br.PcmFormat = lambda: types.SimpleNamespace(sample_rate_hz=16000, channels=1, bits_per_sample=16)

    def frame(naec=None, raw=None):
        return types.SimpleNamespace(frame_seq=0, timestamp_ms=0, naec_valid=naec is not None, naec_format=Fmt(),
                                     naec_pcm=b"" if naec is None else naec.tobytes(), raw_valid=raw is not None,
                                     raw_format=Fmt(3), raw_pcm=b"" if raw is None else raw.tobytes())

    return br, state, frame


def test_booster_sdk_mic_naec_and_raw(monkeypatch):
    from speech import booster_audio
    booster_audio.reset()
    br, state, frame = fake_sdk()
    monkeypatch.setitem(sys.modules, "booster_robotics_sdk_python", br)
    got = []
    mic = open_mic({"mic_source": "booster_sdk", "sdk_stream": "naec", "sdk_net_if": "lo"}, None,
                   lambda f, t: got.append(f))
    assert isinstance(mic, BoosterSdkMic) and state["started"] and state["net_if"] == "lo"
    assert state["options"].enable_naec_pcm and not state["options"].enable_raw_pcm
    for k in range(4):  # 4 x 10 ms = 640 samples -> one 512-sample frame
        state["on_frame"](frame(naec=np.full(160, 3277 * (k + 1), np.int16)))
    assert len(got) == 1 and abs(got[0][0] - 0.1) < 1e-3
    assert "dropped 0" in mic.info()
    mic.close()

    got.clear()
    mic = open_mic({"mic_source": "booster_sdk", "sdk_stream": "raw", "sdk_channel": 2}, None, lambda f, t: got.append(f))
    assert state["options"].enable_raw_pcm and state["options"].requested_raw_format.channels == 3
    raw = np.zeros((512, 3), np.int16)
    raw[:, 2] = 16384
    state["on_frame"](frame(raw=raw.ravel()))
    assert len(got) == 1 and np.allclose(got[0], 0.5)  # channel 2 only


def test_player_through_the_booster_sdk(monkeypatch):
    """streaming.Player with speaker_output = "booster_sdk": a thread pushes 16-bit PCM at real-time pace, the
    Player's own bookkeeping (start times, levels) still works."""
    import time
    from speech import booster_audio
    from speech.streaming import Player
    booster_audio.reset()
    br, state, _ = fake_sdk()
    monkeypatch.setitem(sys.modules, "booster_robotics_sdk_python", br)
    p = Player(None, 24000, audio_cfg={"speaker_output": "booster_sdk", "sdk_output_latency_ms": 100,
                                       "sdk_output_ahead_ms": 60})
    assert state["playing"] and state["player_opts"].sample_rate_hz == 24000 and state["player_opts"].channels == 1
    assert abs(p.latency - 0.16) < 1e-9
    p.begin()
    p.add(np.full(2400, 0.5, np.float32), 0)  # 0.1 s
    p.finish()
    t0 = time.monotonic()
    assert p.done.wait(1.0) and 0 in p.started_at
    pcm = np.frombuffer(b"".join(state["pushed"]), np.int16)
    assert (pcm == int(0.5 * 32767)).sum() == 2400  # every sample of the piece went out, as 16-bit
    time.sleep(0.2)
    pushed = sum(len(b) for b in state["pushed"]) // 2 / 24000
    elapsed = time.monotonic() - t0
    assert pushed < elapsed + 0.4  # paced by the clock, not as fast as it can
    p.stream.stop()
    p.stream.close()
    assert not state["playing"]


def test_listening_can_give_up():
    from speech.vad import Listener

    x = object.__new__(Listener)  # no models, no mic
    x.frames, x.ignore_until = queue.Queue(), 0.0
    x.endpointer = types.SimpleNamespace(speaking=False)
    t = time.monotonic()
    assert x.next_utterance(timeout_s=0.2) is None and 0.15 < time.monotonic() - t < 0.6
    assert x.next_utterance(stop=lambda: True) is None
    x.endpointer.speaking = True  # someone was talking when the mic dropped out: not forever
    t = time.monotonic()
    assert x.next_utterance(timeout_s=0.2) is None and 1.9 < time.monotonic() - t < 3
