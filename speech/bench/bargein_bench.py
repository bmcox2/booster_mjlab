"""Barge-in bench (notes/plans/barge_in_plan.md B2/B3): replay the recorded turns through the detector with any settings.

Every turn recorded with the mic always on has duplex.wav (column 0 the mic, column 1 the robot's voice as sent to the
speaker) and bargein.json. This script runs speech.bargein.BargeInDetector over them again, so settings can be tried
without talking to the robot 28 more times.

Labels: start each real interruption with the word "wait". With --labels, the mic channel of each turn is transcribed
once (Groq, cached in labels.json next to duplex.wav) and every "wait" is a moment you started talking over it.
    catch       a stop within -0.3 .. +1.5 s of a "wait"
    false stop  any other stop (the robot heard itself, a "yeah", noise)
    false duck  a duck not near a "wait" (cheap: a short dip in volume)

    cd speech
    uv run python bench/bargein_bench.py runs/<session> [runs/<session> ...] --labels
    uv run python bench/bargein_bench.py runs/<session> --min-speech-ms 200 --confirm-ms 600 --echo-margin-db 4
    uv run python bench/bargein_bench.py runs/<session> --align      # how well the two channels line up (clap test)
    uv run python bench/bargein_bench.py runs/<session> --labels --aec none          # without echo cancelling
    uv run python bench/bargein_bench.py runs/<session> --labels --sim-echo-db 10    # as if a loud robot echo were in
                                                       # the mic (headset sessions: the mic has none of its own)

Echo cancelling (--aec, default [bargein] aec) runs on column 0 with column 1 as the reference, one canceller per
session (adapted from turn to turn, like live). The simulator (--sim-*, defaults from [bargein.simulate]) adds its echo
before that. Labels always come from the recorded mic (column 0).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from speech.bargein import BargeInDetector, playback_level
from speech.echo import EchoSimulator, make_canceller
from speech.config import load_config
from speech.vad import FRAME, SAMPLE_RATE, SpeechDetector

WAIT = re.compile(r"^(wait|stop)\b", re.I)  # "wait" as asked; "stop" too (said in the first session)
BLOCK = 320  # 20 ms at 16 kHz, like the Player's blocks
ALIGN_MS = 50  # the speaker -> mic delay every turn is lined up to before echo cancelling


def speaking_span(voice: np.ndarray) -> tuple[float, float] | None:
    """Seconds into the recording when the robot's voice starts and stops (the detector only runs in between)."""
    on = np.flatnonzero(np.abs(voice) > 1e-4)
    return None if len(on) == 0 else (on[0] / SAMPLE_RATE, on[-1] / SAMPLE_RATE)


WORDS_S = 0.35  # live, a word check's answer arrives about this long after the burst ended (Groq Whisper)


def run_turn(duplex: np.ndarray, settings: dict, aec=None, sim=None, stt=None, cache: Path | None = None,
             key: str = "") -> dict:
    """aec: an echo canceller (speech.echo.WebRtcAec; one per session, so it stays adapted from turn to turn, like
    live). sim: an EchoSimulator, adds a simulated echo of column 1 (+ noise) to the mic first. stt: resolve the
    detector's word checks like live (the burst's cancelled audio transcribed, cached in `cache` under `key` + times);
    without it a check counts as "unduck"."""
    mic, voice = duplex[:, 0].astype(np.float32), duplex[:, 1].astype(np.float32)
    if sim is not None:
        mic = sim.offline(mic, voice)
    if aec is not None:
        # Live, the canceller sees one continuous stream with one speaker -> mic delay. Each duplex.wav places the voice
        # with its own small timing error (lag 32-71 ms between turns), which would make a session-long canceller
        # re-adapt at every turn start (false stops there). So line every turn up to the same delay first.
        lag = lag_ms(np.stack([mic, voice], axis=1))
        shift = 0 if lag is None else int(round((lag - ALIGN_MS) * SAMPLE_RATE / 1000))
        ref = np.roll(voice, shift)
        if shift > 0:
            ref[:shift] = 0
        elif shift < 0:
            ref[shift:] = 0
        mic = aec.offline(mic, ref)
    span = speaking_span(voice)
    det = BargeInDetector(settings)
    if span is None:
        return {"actions": [], "span": None, "ratio_db": det.ratio_db}
    n_blocks = len(voice) // BLOCK
    levels = [((i * BLOCK) / SAMPLE_RATE, float(np.sqrt(np.mean(voice[i * BLOCK:(i + 1) * BLOCK] ** 2))))
              for i in range(n_blocks)]
    vad = SpeechDetector()
    for i in range(0, len(mic) - FRAME + 1, FRAME):
        frame = mic[i:i + FRAME]
        t = (i + FRAME) / SAMPLE_RATE
        prob = vad.prob(frame)
        if span[0] <= t <= span[1]:
            det.feed(t, float(np.sqrt(np.mean(frame * frame))), prob, playback_level(levels, t))
    return {"actions": resolve_checks(det.actions, mic, stt, cache, key), "span": span, "ratio_db": det.ratio_db}


def resolve_checks(actions: list[dict], clean: np.ndarray, stt, cache: Path | None, key: str) -> list[dict]:
    """Word checks as live: each "check" becomes "stop" / "unduck" WORDS_S later (say_stop on the transcript); after
    the first stop nothing else happens (the reply is over)."""
    from speech.bargein import say_stop

    texts = json.loads(cache.read_text()) if cache and cache.exists() else {}
    out = []
    for a in actions:
        out.append(a)
        if a["action"] != "check":
            continue
        k = f"{key}|{a['run_start']:.2f}-{a['run_end']:.2f}"
        if k not in texts and stt is not None:
            lo, hi = int((a["run_start"] - 0.2) * SAMPLE_RATE), int((a["run_end"] + 0.1) * SAMPLE_RATE)
            texts[k] = stt.transcribe(clean[max(0, lo):hi])["text"]
        text = texts.get(k, "")
        out.append({"t": round(a["t"] + WORDS_S, 3), "action": say_stop(text) if stt or k in texts else "unduck",
                    "by": "words", "text": text})
    if cache and texts:
        cache.write_text(json.dumps(texts, indent=1))
    out.sort(key=lambda a: a["t"])
    first_stop = next((a["t"] for a in out if a["action"] == "stop"), None)
    return [a for a in out if first_stop is None or a["t"] <= first_stop]


def labels(turn: Path, duplex: np.ndarray, stt) -> list[float]:
    """Moments a "wait" starts in the mic channel (seconds into duplex.wav), cached in labels.json."""
    cache = turn / "labels.json"
    if cache.exists():
        return json.loads(cache.read_text())["wait"]
    words = [w for seg in stt.transcribe(duplex[:, 0].astype(np.float32))["segments"] for w in seg.get("words", [])]
    wait = [w["start"] for w in words if WAIT.match(re.sub(r"[^\w']", "", w["word"]))]
    cache.write_text(json.dumps({"wait": wait, "words": words}))
    return wait


def speech_onsets(mic: np.ndarray, min_s: float = 0.3) -> list[float]:
    """Starts of every stretch of speech >= min_s in a mic with no echo of its own (headset), by Silero VAD."""
    vad = SpeechDetector()
    probs = np.array([vad.prob(mic[i:i + FRAME]) for i in range(0, len(mic) - FRAME + 1, FRAME)])
    on, out, start = probs >= 0.5, [], None
    for k, v in enumerate(np.append(on, False)):
        if v and start is None:
            start = k
        elif not v and start is not None:
            if (k - start) * FRAME / SAMPLE_RATE >= min_s:
                out.append(start * FRAME / SAMPLE_RATE)
            start = None
    return out


def episodes(waits: list[float], gap_s: float = 3.0) -> list[float]:
    """"wait, wait, stop" is one interruption: a "wait" within gap_s of the previous one belongs to it."""
    out = []
    for w in sorted(waits):
        if not out or w - last > gap_s:
            out.append(w)
        last = w
    return out


def lag_ms(duplex: np.ndarray, max_s: float = 0.3) -> float | None:
    """Where the robot's voice shows up in the mic, relative to where duplex.wav put it (> 0: the echo is later).
    GCC-PHAT (cross-correlation with every frequency weighted equally), so a person talking over it doesn't move
    the peak; searched over +-max_s."""
    mic, voice = duplex[:, 0].astype(np.float64), duplex[:, 1].astype(np.float64)
    if not np.any(voice):
        return None
    n = 1 << int(np.ceil(np.log2(2 * len(mic))))
    cross = np.fft.rfft(mic, n) * np.conj(np.fft.rfft(voice, n))
    xc = np.fft.irfft(cross / (np.abs(cross) + 1e-12), n)
    k = int(max_s * SAMPLE_RATE)
    window = np.concatenate([xc[-k:], xc[:k + 1]])  # lags -k .. +k
    return 1000 * (int(np.argmax(window)) - k) / SAMPLE_RATE


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sessions", nargs="+", type=Path)
    ap.add_argument("--labels", nargs="?", const="wait", choices=["wait", "vad"],
                    help='"wait": find "wait" / "stop" in the mic transcript (Groq, cached); "vad": every stretch of '
                         'speech >= 0.3 s in the recorded mic (headset sessions: the mic has no echo of its own)')
    ap.add_argument("--align", action="store_true", help="report the mic / voice lag per turn")
    for key, kind in (("threshold", float), ("min_speech_ms", int), ("confirm_ms", int), ("unduck_ms", int),
                      ("echo_margin_db", float), ("echo_ratio_db", float)):
        ap.add_argument("--" + key.replace("_", "-"), type=kind, help=f"override [bargein] {key}")
    ap.add_argument("--aec", choices=["webrtc", "none"], help="echo canceller (default: [bargein] aec)")
    ap.add_argument("--words", action="store_true",
                    help="resolve word checks like live (Groq transcribes each short burst, cached in checks.json)")
    for key, kind in (("echo_db", float), ("delay_ms", float), ("decay_ms", float), ("noise_db", float),
                      ("ir", str), ("noise", str)):
        ap.add_argument("--sim-" + key.replace("_", "-"), type=kind, help=f"simulated echo: [bargein.simulate] {key}")
    args = ap.parse_args()

    cfg = load_config()
    settings = dict(cfg.get("bargein", {}))
    for key in ("threshold", "min_speech_ms", "confirm_ms", "unduck_ms", "echo_margin_db", "echo_ratio_db"):
        if getattr(args, key) is not None:
            settings[key] = getattr(args, key)
    stt = None
    if args.labels == "wait" or args.words:
        from speech.stt import SpeechToText
        stt = SpeechToText(cfg["stt"])

    aec_kind = args.aec or settings.get("aec", "webrtc")
    sim_args = {k: getattr(args, "sim_" + k) for k in ("echo_db", "delay_ms", "decay_ms", "noise_db", "ir", "noise")
                if getattr(args, "sim_" + k) is not None}
    if sim_args:
        sim_args["enabled"] = True
    print(f"echo cancelling: {aec_kind}" + (f"; simulated echo: {sim_args}" if sim_args else ""))

    turns = sorted(t.parent for s in args.sessions for t in s.glob("turn_*/duplex.wav"))
    if not turns:
        sys.exit("no duplex.wav in those sessions (record with [bargein] shadow = true)")
    print({k: settings.get(k) for k in ("threshold", "min_speech_ms", "confirm_ms", "unduck_ms", "echo_margin_db",
                                        "echo_ratio_db")})
    print(f"{'turn':32} {'voice s':>7} {'echo dB':>7} {'waits':>5} {'ducks':>5} {'stops':>5}  result"
          + ("  lag ms" if args.align else ""))
    tot = {"turns": 0, "waits": 0, "caught": 0, "false_stops": 0, "false_ducks": 0, "stop_after_wait": []}
    ratio, aec, session = None, None, None
    for turn in turns:
        if turn.parent != session:  # a new session: a fresh canceller, like a new run of the speech loop
            session, aec = turn.parent, make_canceller(aec_kind, settings.get("aec_settings"))
            recorded = json.loads((turn / "bargein.json").read_text()).get("settings", {}).get("simulate", {})
            turn_sim = {**recorded, **sim_args} if (sim_args or recorded.get("enabled")) else None
            if turn_sim and not sim_args and recorded.get("enabled"):
                print(f"{session.name}: recorded with the simulator, re-applying {recorded}")
        duplex, rate = sf.read(turn / "duplex.wav", dtype="float32", always_2d=True)
        assert rate == SAMPLE_RATE
        settings_turn = dict(settings)
        if ratio is not None:  # the live detector carries its echo estimate from reply to reply
            settings_turn["echo_ratio_db"] = ratio
        res = run_turn(duplex, settings_turn, aec if aec_kind != "none" else None,
                       EchoSimulator(turn_sim, seed=len(str(turn))) if turn_sim else None,
                       stt if args.words else None, turn / "checks.json",
                       f"{aec_kind}|{json.dumps(turn_sim, sort_keys=True) if turn_sim else 'nosim'}")
        ratio = res["ratio_db"]
        waits = (labels(turn, duplex, stt) if args.labels == "wait"
                 else speech_onsets(duplex[:, 0]) if args.labels == "vad" else [])
        if res["span"]:
            waits = episodes([w for w in waits if res["span"][0] - 0.3 <= w <= res["span"][1]])
        stops = [a["t"] for a in res["actions"] if a["action"] == "stop"]
        ducks = [a["t"] for a in res["actions"] if a["action"] == "duck"]
        near = lambda t: any(w - 0.3 <= t <= w + 3.0 for w in waits)  # a duck / stop during the burst isn't false
        caught = [w for w in waits if any(w - 0.3 <= s <= w + 1.5 for s in stops)]
        false_stops = [s for s in stops if not near(s)]
        false_ducks = [d for d in ducks if not near(d)]
        tot["turns"] += 1
        tot["waits"] += len(waits)
        tot["caught"] += len(caught)
        tot["false_stops"] += len(false_stops)
        tot["false_ducks"] += len(false_ducks)
        for w in caught:
            tot["stop_after_wait"].append(min(s - w for s in stops if w - 0.3 <= s <= w + 1.5))
        result = ", ".join(x for x in (f"caught {len(caught)}/{len(waits)}" if waits else "",
                                       f"FALSE STOP x{len(false_stops)}" if false_stops else "",
                                       f"false duck x{len(false_ducks)}" if false_ducks else "") if x) or "ok"
        span = res["span"]
        lag = lag_ms(duplex) if args.align else None
        print(f"{turn.parent.name + '/' + turn.name:32} {span[1] - span[0] if span else 0:7.1f} {res['ratio_db']:7.1f} "
              f"{len(waits):5d} {len(ducks):5d} {len(stops):5d}  {result}"
              + (f"  {lag:+.0f}" if lag is not None else ""))
    print(f"\n{tot['turns']} turns: caught {tot['caught']}/{tot['waits']} interruptions, "
          f"{tot['false_stops']} false stops, {tot['false_ducks']} false ducks "
          f"({tot['false_ducks'] / tot['turns']:.2f} per reply)"
          + (f"; stop {np.median(tot['stop_after_wait']):.2f} s after the 'wait' starts (median)"
             if tot["stop_after_wait"] else ""))


if __name__ == "__main__":
    main()
