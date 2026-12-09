"""Echo probe (notes/plans/barge_in_plan.md B4): how much of its own voice does this mic hear, and can we remove it?

Plays, through the speech loop's own speaker path (same device, same Player), while recording the configured mic:
    1. nothing           -> background noise level (and noise.wav: fans, motors, for the simulator)
    2. a frequency sweep -> speaker -> mic delay, and the room response (ir.wav, for the simulator)
    3. a spoken reply    -> how loud the robot's voice is at the mic, and how much WebRTC's canceller removes
    4. you, from ~1 m    -> THE K1 REQUIREMENT (notes/plans/barge_in_plan.md): are you >= ~5 dB louder at the mic than the
                            robot's own voice? And talking over it (your recording mixed into the robot-voice one, run
                            through the canceller): how much of your voice survives, does the speech detector hear you?
                            (--no-talk skips it)

    cd speech
    uv run python bench/echo_probe.py                                     # the laptop (rehearsal)
    SPEECH_PROFILE=robot uv run python bench/echo_probe.py                # the K1, sound card mic (k1_mic)
    SPEECH_PROFILE=robot uv run python bench/echo_probe.py --source booster_sdk --stream naec
    SPEECH_PROFILE=robot uv run python bench/echo_probe.py --source booster_sdk --stream raw --channel 0   # 1, 2
    SPEECH_PROFILE=robot uv run python bench/echo_probe.py --source booster_sdk --stream naec --speaker booster_sdk
                                                       # the voice through Booster's player (naec may need it)

Writes runs/_echo_probe/<time>_<mic>/: duplex.wav (column 0 mic, column 1 what was played; the bench reads it),
noise.wav, ir.wav, report.json. To rehearse with these acoustics on the laptop + headset:
    [bargein.simulate]  enabled = true, ir = ".../ir.wav", noise = ".../noise.wav"
The spoken reply is --reply <wav> (any reply.wav from runs/) or, without it, --say <text> voiced by the TTS.
Run it at the volume of a real session (the robot: tools/robot_conversation.sh sets VOLUME; set the same first).
"""

from __future__ import annotations

import argparse
import json
import queue
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

from speech.bargein import DuplexRecorder
from speech.config import RUNS_DIR, load_config
from speech.echo import RATE, WebRtcAec
from speech.mic import open_mic
from speech.streaming import Player

PLAY_RATE = 24000


def sweep(seconds: float = 4.0, f1: float = 80.0, f2: float = 7500.0, amp: float = 0.25) -> np.ndarray:
    """Exponential sine sweep (more time at low frequencies, like Farina's measurement), faded in and out."""
    t = np.arange(int(seconds * PLAY_RATE)) / PLAY_RATE
    L = seconds / np.log(f2 / f1)
    x = np.sin(2 * np.pi * f1 * L * (np.exp(t / L) - 1))
    fade = np.minimum(1, np.minimum(t, seconds - t) / 0.05)
    return (amp * x * fade).astype(np.float32)


def deconvolve(mic: np.ndarray, played: np.ndarray, length_s: float = 0.6, f_lo: float = 100, f_hi: float = 7000):
    """Room response h with mic ≈ played * h (both 16 kHz, same time line), from the band the sweep covered."""
    n = 1 << int(np.ceil(np.log2(len(mic) + len(played))))
    X, Y = np.fft.rfft(played, n), np.fft.rfft(mic, n)
    f = np.fft.rfftfreq(n, 1 / RATE)
    band = (f >= f_lo) & (f <= f_hi)
    eps = 1e-3 * np.max(np.abs(X[band]) ** 2)
    H = np.where(band, Y * np.conj(X) / (np.abs(X) ** 2 + eps), 0)
    h = np.fft.irfft(H, n)[: int(length_s * RATE)]
    return h.astype(np.float32)


def db(x) -> float:
    return float(10 * np.log10(np.mean(np.asarray(x, np.float64) ** 2) + 1e-12))


def you_test(m: np.ndarray, v: np.ndarray, s_you: slice, s_speech: slice, voiced: np.ndarray, noise: np.ndarray,
             distance: str) -> dict:
    """Step 4: your level vs the robot's at the mic, and what the canceller leaves of you when you talk over it (your
    recording added into the robot-voice section, both through a fresh canceller, with and without you)."""
    from speech.vad import FRAME, SpeechDetector

    you = m[s_you]
    vad = SpeechDetector()
    probs = np.array([vad.prob(you[i:i + FRAME].astype(np.float32)) for i in range(0, len(you) - FRAME + 1, FRAME)])
    talk = np.concatenate([you[i * FRAME:(i + 1) * FRAME] for i in np.flatnonzero(probs >= 0.5)]) if (probs >= 0.5).any() \
        else you
    out = {"distance": distance, "you_at_mic_dbfs": round(db(talk), 1),
           "you_over_robot_voice_db": round(db(talk) - db(m[voiced]), 1) if len(voiced) else None}
    # Talking over it: you start 1 s into the robot's reply
    mix = m.copy()
    a = s_speech.start + RATE
    n = min(len(you), s_speech.stop - a)
    yours = np.zeros_like(m)
    yours[a:a + n] = you[:n]
    with_you = WebRtcAec().offline((mix + yours).astype(np.float32), v.astype(np.float32))
    without = WebRtcAec().offline(mix.astype(np.float32), v.astype(np.float32))
    win = slice(a, a + n)
    added = with_you[win] - without[win]
    vad = SpeechDetector()
    talk_frames = [i for i in range(0, n - FRAME + 1, FRAME) if probs[min(i // FRAME, len(probs) - 1)] >= 0.5]
    heard = [vad.prob(with_you[a + i:a + i + FRAME]) >= 0.5 for i in range(0, n - FRAME + 1, FRAME)]
    heard_on_talk = [heard[i // FRAME] for i in talk_frames if i // FRAME < len(heard)]
    out.update(you_kept_db=round(db(added) - db(yours[win]), 1),
               you_over_leftover_db=round(db(added) - db(without[win]), 1),
               you_heard_frames_pct=round(100 * float(np.mean(heard_on_talk)) if heard_on_talk else 0.0, 1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["sounddevice", "booster_sdk"], help="override [audio] mic_source")
    ap.add_argument("--stream", choices=["naec", "raw"], help="booster_sdk: which stream")
    ap.add_argument("--channel", type=int, help="booster_sdk raw: which of the 3 channels")
    ap.add_argument("--speaker", choices=["sounddevice", "booster_sdk"], help="override [audio] speaker_output")
    ap.add_argument("--reply", type=Path, help="a reply WAV to play (default: --say through the TTS)")
    ap.add_argument("--say", default="Hello, I'm Talos. I'm checking how well I can hear you while I talk. "
                                      "This sentence is long enough to measure my own echo.")
    ap.add_argument("--noise-s", type=float, default=4.0)
    ap.add_argument("--no-talk", action="store_true", help="skip step 4 (you reading a sentence from ~1 m)")
    ap.add_argument("--distance", default="1 m", help="how far you stand, for the report")
    args = ap.parse_args()

    from speech.audio import find_device

    cfg = load_config()
    audio = dict(cfg["audio"])
    for key, val in (("mic_source", args.source), ("sdk_stream", args.stream), ("sdk_channel", args.channel),
                     ("speaker_output", args.speaker)):
        if val is not None:
            audio[key] = val
    source = audio.get("mic_source", "sounddevice")
    mic_name = source if source == "sounddevice" else f"sdk_{audio.get('sdk_stream', 'naec')}" + (
        f"{audio.get('sdk_channel', 0)}" if audio.get("sdk_stream") == "raw" else "")
    if audio.get("speaker_output", "sounddevice") == "booster_sdk":
        mic_name += "_sdkspeaker"
    out = RUNS_DIR / "_echo_probe" / f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{mic_name}"
    out.mkdir(parents=True, exist_ok=True)

    if args.reply:
        speech_audio, rate = sf.read(args.reply, dtype="float32")
        if rate != PLAY_RATE:
            sys.exit(f"{args.reply} is {rate} Hz; replies from runs/ are {PLAY_RATE}")
    else:
        from speech.tts import TextToSpeech
        print("voicing the test sentence...")
        speech_audio, _ = TextToSpeech(cfg["tts"]).synthesize(args.say)

    frames: queue.Queue = queue.Queue()
    in_dev = None if source == "booster_sdk" else find_device(audio["input_device"], "input")
    out_dev = (None if audio.get("speaker_output", "sounddevice") == "booster_sdk"
               else find_device(audio["output_device"], "output"))
    player = Player(out_dev, PLAY_RATE, audio_cfg=audio)
    player.recording = []
    mic = open_mic(audio, in_dev, lambda f, t: frames.put((f, t)))
    marks: dict[str, float] = {}

    def play(name: str, x: np.ndarray, after_s: float = 1.0) -> None:
        print(f"  {name}: {len(x) / PLAY_RATE:.1f} s")
        marks[name + "_start"] = time.monotonic() + player.latency
        player.begin()
        player.add(x, 0)
        player.finish()
        player.wait()
        time.sleep(after_s)
        marks[name + "_end"] = time.monotonic()

    print(f"echo probe: mic {mic_name}, speaker device {out_dev} (output latency {player.latency * 1000:.0f} ms)")
    time.sleep(0.5)
    marks["noise_start"] = time.monotonic()
    print(f"  quiet: {args.noise_s:.0f} s (don't talk)")
    time.sleep(args.noise_s)
    marks["noise_end"] = time.monotonic()
    play("sweep", sweep())
    play("speech", speech_audio)
    if not args.no_talk:
        print(f"\n  YOU: stand {args.distance} from the robot and read aloud, at a normal voice, when it says GO:\n"
              f'    "Wait, hold on a second. I have a question about what you just said, can you explain it again?"')
        for k in (3, 2, 1):
            print(f"    {k}...", flush=True)
            time.sleep(1)
        print("    GO (6 s)", flush=True)
        marks["you_start"] = time.monotonic()
        time.sleep(6.0)
        marks["you_end"] = time.monotonic()
    if hasattr(mic, "info"):
        print(f"  {mic.info()}")
    mic.close()
    played = player.recording or []
    player.recording = None
    player.close()

    got = [frames.get() for _ in range(frames.qsize())]
    rec = DuplexRecorder(got[0][1] if got else time.monotonic())
    for f, t in got:
        rec.add_mic(f, t)
    duplex = rec.build(played, PLAY_RATE)
    mic_t0 = got[0][1] - len(got[0][0]) / RATE
    sl = lambda a, b: slice(max(0, int((marks[a] - mic_t0) * RATE)), int((marks[b] - mic_t0) * RATE))
    sf.write(out / "duplex.wav", duplex, RATE, subtype="PCM_16")
    m, v = duplex[:, 0].astype(np.float64), duplex[:, 1].astype(np.float64)

    noise = m[sl("noise_start", "noise_end")]
    sf.write(out / "noise.wav", noise.astype(np.float32), RATE, subtype="FLOAT")
    s_sweep = sl("sweep_start", "sweep_end")
    h = deconvolve(m[s_sweep], v[s_sweep])
    lag_ms = 1000 * int(np.argmax(np.abs(h))) / RATE
    sf.write(out / "ir.wav", h, RATE, subtype="FLOAT")
    s_speech = sl("speech_start", "speech_end")
    voiced = s_speech.start + np.flatnonzero(np.abs(v[s_speech]) > 1e-3)
    echo_db = db(m[voiced]) - db(v[voiced]) if len(voiced) else float("nan")
    clean = WebRtcAec().offline(m.astype(np.float32), v.astype(np.float32))  # the sweep first: it adapts on it
    removed = db(m[voiced]) - db(clean[voiced]) if len(voiced) else float("nan")
    report = {
        "mic": mic_name, "profile": "robot" if "k1" in str(audio.get("input_device")) else "default",
        "noise_dbfs": round(db(noise), 1),
        "robot_voice_at_mic_dbfs": round(db(m[voiced]), 1) if len(voiced) else None,
        "echo_vs_speaker_signal_db": round(echo_db, 1),
        "voice_over_noise_db": round(db(m[voiced]) - db(noise), 1) if len(voiced) else None,
        "speaker_to_mic_delay_ms": round(lag_ms, 1),
        "room_response_energy_db": round(10 * np.log10(np.sum(h.astype(np.float64) ** 2) + 1e-12), 1),
        "webrtc_removes_db": round(removed, 1),
        "residual_over_noise_db": round(db(clean[voiced]) - db(noise), 1) if len(voiced) else None,
        "output_latency_ms": round(player.latency * 1000, 1),
        "files": {"duplex": "duplex.wav", "noise": "noise.wav", "ir": "ir.wav"},
    }
    if not args.no_talk:
        report.update(you_test(m, v, sl("you_start", "you_end"), s_speech, voiced, noise, args.distance))
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print(f"\n-> {out}")
    print(f"  background noise           {report['noise_dbfs']:6.1f} dBFS")
    print(f"  robot's voice at the mic   {report['robot_voice_at_mic_dbfs']:6.1f} dBFS "
          f"({report['echo_vs_speaker_signal_db']:+.1f} dB vs what was played, "
          f"{report['voice_over_noise_db']:+.1f} dB over the noise)")
    print(f"  speaker -> mic delay       {report['speaker_to_mic_delay_ms']:6.1f} ms")
    print(f"  WebRTC canceller removes   {report['webrtc_removes_db']:6.1f} dB "
          f"(what is left: {report['residual_over_noise_db']:+.1f} dB over the noise; ~0 = as good as it gets)")
    if "you_over_robot_voice_db" in report:
        print(f"  YOU at {args.distance}                  {report['you_at_mic_dbfs']:6.1f} dBFS -> "
              f"{report['you_over_robot_voice_db']:+.1f} dB over the robot's voice: "
              f"{'PASS' if report['you_over_robot_voice_db'] >= 5 else 'FAIL'} (need >= +5)")
        print(f"  talking over it, after the canceller: your voice {report['you_kept_db']:+.1f} dB kept, "
              f"{report['you_over_leftover_db']:+.1f} dB over what's left of the robot, speech detector hears you in "
              f"{report['you_heard_frames_pct']:.0f}% of your frames")
    print(f"\nRehearse with this mic's acoustics on the laptop + headset: speech/config.toml\n"
          f"  [bargein.simulate]\n  enabled = true\n  ir = \"{out / 'ir.wav'}\"\n  noise = \"{out / 'noise.wav'}\"")


if __name__ == "__main__":
    main()
