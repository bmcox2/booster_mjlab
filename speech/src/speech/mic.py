"""Where the microphone's sound comes from: [audio] mic_source (notes/plans/barge_in_plan.md B3/B4).

    "sounddevice"   a sound card through PortAudio ([audio] input_device): the laptop, and the K1's USB mic board
                    through the ALSA plug device k1_mic. What everything used so far.
    "booster_sdk"   the K1's Booster SDK capture stream (booster_robotics_sdk_python >= 1.6.3, AudioCaptureStream):
                    [audio] sdk_stream = "naec" (Booster's echo-cancelled mic; then [bargein] aec = "none") or "raw"
                    (16 kHz, 3 channels, "BoosterAEC"; sdk_channel picks one). UNTESTED until B4: written from the
                    SDK's own example (python_example/sdk_pybind_audio_example.py in the 1.6.3 wheel). Try it alone:
                        uv run python -m speech.mic --source booster_sdk --seconds 5 --out naec.wav

Both deliver the same thing: mono float32 frames of 512 samples (32 ms) at 16 kHz with their arrival time
(time.monotonic()), through callback(frame, t). Nothing after the source knows which one it was.
"""

from __future__ import annotations

import argparse
import time

import numpy as np

RATE = 16000
FRAME = 512


class SoundDeviceMic:
    def __init__(self, device: int | None, callback) -> None:
        import sounddevice as sd

        def cb(indata, n_frames, time_info, status):  # the audio thread: copy and hand over, nothing else
            callback(indata[:, 0].copy(), time.monotonic())

        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=FRAME, device=device,
                                     callback=cb)
        self.stream.start()

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


class Rechunker:
    """Any-sized mono 16 kHz pieces in, 512-sample frames out (each stamped when it completed)."""

    def __init__(self, callback) -> None:
        self.callback, self.buf = callback, np.zeros(0, np.float32)

    def __call__(self, x: np.ndarray, t: float) -> None:
        self.buf = np.concatenate([self.buf, x.astype(np.float32)])
        k = len(self.buf) // FRAME
        for i in range(k):  # earlier frames of this piece completed earlier
            self.callback(self.buf[i * FRAME:(i + 1) * FRAME].copy(), t - (k - 1 - i) * FRAME / RATE)
        self.buf = self.buf[k * FRAME:]


def pcm_to_float(pcm, channels: int, channel: int = 0) -> np.ndarray:
    """SDK PCM (bytes of int16, or a sequence of ints; channels interleaved) -> one channel as float32 -1..1."""
    if isinstance(pcm, (bytes, bytearray, memoryview)):
        x = np.frombuffer(pcm, np.int16)
    else:
        x = np.asarray(pcm, np.int16)
    if channels > 1:
        x = x[: len(x) // channels * channels].reshape(-1, channels)[:, channel]
    return x.astype(np.float32) / 32768.0


class BoosterSdkMic:
    """The Booster SDK's AudioCaptureStream. UNTESTED until the robot (B4)."""

    def __init__(self, cfg: dict, callback) -> None:
        import booster_robotics_sdk_python as br

        self.stream = cfg.get("sdk_stream", "naec")
        self.channel = int(cfg.get("sdk_channel", 0))
        self.dropped_warned = False
        from speech.booster_audio import manager

        self.manager = manager(cfg)  # shared with the speaker (streaming.SdkOutput)
        self.capture = self.manager.CreateCaptureStream()
        if cfg.get("sdk_device"):
            self.capture.SetPreferredDevice(cfg["sdk_device"])
        options = br.AudioCaptureStreamOptions()
        options.enable_raw_pcm = self.stream == "raw"
        options.enable_naec_pcm = self.stream == "naec"
        raw = br.PcmFormat()
        raw.channels, raw.sample_rate_hz = 3, RATE  # BoosterAEC raw default: 16 kHz, 3 channels, 16-bit
        options.requested_raw_format = raw
        rechunk = Rechunker(callback)

        def on_frame(frame):  # SDK thread
            t = time.monotonic()
            if self.stream == "naec":
                if not frame.naec_valid:
                    return
                fmt, pcm = frame.naec_format, frame.naec_pcm
            else:
                if not frame.raw_valid:
                    return
                fmt, pcm = frame.raw_format, frame.raw_pcm
            if fmt.sample_rate_hz != RATE or fmt.bits_per_sample != 16:
                raise RuntimeError(f"Booster SDK {self.stream} stream is {fmt.sample_rate_hz} Hz / "
                                   f"{fmt.bits_per_sample} bit; the speech loop needs 16 kHz / 16 bit")
            rechunk(pcm_to_float(pcm, fmt.channels, self.channel if self.stream == "raw" else 0), t)

        self.capture.SetFrameCallback(on_frame)
        self.capture.SetErrorCallback(lambda err: print(f"[mic] Booster SDK capture error {err.ret_code}: "
                                                        f"{err.ret_msg} ({err.error_category}: {err.error_detail})"))
        self.capture.Init(options)
        self.capture.Start()

    def info(self) -> str:
        i = self.capture.GetInfo()
        f = i.actual_naec_format if self.stream == "naec" else i.actual_raw_format
        return (f"state {i.state}, {self.stream} {f.sample_rate_hz} Hz / {f.channels} ch / {f.bits_per_sample} bit, "
                f"frames {i.published_frames}, dropped {i.dropped_frames}")

    def close(self) -> None:
        self.capture.Stop()
        self.capture.Destroy()


def open_mic(audio_cfg: dict, device: int | None, callback):
    """The configured mic source, delivering callback(frame512, t)."""
    kind = audio_cfg.get("mic_source", "sounddevice")
    if kind == "sounddevice":
        return SoundDeviceMic(device, callback)
    if kind == "booster_sdk":
        return BoosterSdkMic(audio_cfg, callback)
    raise ValueError(f"[audio] mic_source = {kind!r}: use 'sounddevice' or 'booster_sdk'")


def main() -> None:
    """Record from a mic source to a WAV (B4: try the SDK streams on the robot)."""
    import queue

    import soundfile as sf

    from speech.config import load_config

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["sounddevice", "booster_sdk"])
    ap.add_argument("--stream", choices=["naec", "raw"], help="booster_sdk: which stream")
    ap.add_argument("--channel", type=int, help="booster_sdk raw: which of the 3 channels")
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--out", default="mic_test.wav")
    args = ap.parse_args()
    cfg = dict(load_config()["audio"])
    for key, val in (("mic_source", args.source), ("sdk_stream", args.stream), ("sdk_channel", args.channel)):
        if val is not None:
            cfg[key] = val
    device = None
    if cfg.get("mic_source", "sounddevice") == "sounddevice":
        from speech.audio import find_device
        device = find_device(cfg["input_device"], "input")
    q: queue.Queue = queue.Queue()
    mic = open_mic(cfg, device, lambda f, t: q.put(f))
    time.sleep(args.seconds)
    if hasattr(mic, "info"):
        print(mic.info())
    mic.close()
    frames = [q.get() for _ in range(q.qsize())]
    x = np.concatenate(frames) if frames else np.zeros(0, np.float32)
    sf.write(args.out, x, RATE, subtype="PCM_16")
    rms = 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9) if len(x) else float("nan")
    print(f"{len(x) / RATE:.1f} s ({len(frames)} frames of 32 ms) from {cfg.get('mic_source', 'sounddevice')} -> "
          f"{args.out}; level {rms:.1f} dBFS")


if __name__ == "__main__":
    main()
