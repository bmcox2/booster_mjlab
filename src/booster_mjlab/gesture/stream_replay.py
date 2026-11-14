"""A recorded speech-loop session through ``MotionStream`` on a virtual clock: no physics, no threads, no waiting.

Feeds the events ``gesture live --replay-session`` would send (``live.replay_events``: /begin, /piece, /end with their
recorded timing) to the planner exactly as ``live.live``'s planner thread does, but "now" is the event's own time, not
the wall clock. So the output depends only on the inputs and the seed (the units-file check compares two runs frame
by frame), and the time each planner call takes is measured without changing what it plans (the planner bench).

Simplifications vs ``live``: idle is topped up on a 20 ms tick between events (as the planner thread does), and the
time a plan takes does not move "now" forward.
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

FPS = 50.0


@dataclass
class ReplayStats:
    calls: list[dict] = field(default_factory=list)  # {kind, ms, turn, index}
    seconds: float = 0.0


def replay(stream, session: Path, lookahead_s: float = 3.0, margin_s: float = 0.1, pre_start: bool = True,
           gap_s: float = 1.5, max_turns: int | None = None) -> ReplayStats:
    """Drive ``stream`` through ``session``; returns per-call planner times. Read the result with
    ``stream.snapshot(stream.n_pub)``."""
    from booster_mjlab.gesture.live import replay_events

    return run_events(stream, replay_events(session, gap_s, max_turns), lookahead_s, margin_s, pre_start)


def run_events(stream, events: list[dict], lookahead_s: float = 3.0, margin_s: float = 0.1,
               pre_start: bool = True) -> ReplayStats:
    """Drive ``stream`` through events in the ``live.replay_events`` format (sorted by ``at``). A /piece body may carry
    ``pcm`` (float 16 kHz samples) instead of base64 ``audio``."""
    stats = ReplayStats()
    while stream.n < round((lookahead_s + 2.0) * FPS):
        stream.extend_idle()
    turns: dict[str, dict] = {}
    now = 0.0

    def timed(kind: str, fn, *args):
        t0, m0 = time.perf_counter(), time.monotonic()
        out = fn(*args)
        rec = {"kind": kind, "ms": 1000 * (time.perf_counter() - t0)}
        if isinstance(out, dict) and out.get("first_publish"):  # time until its first frames were published
            rec["first_ms"] = 1000 * (out["first_publish"] - m0)
        stats.calls.append(rec)
        return out

    def top_up(until: float) -> None:
        nonlocal now
        while now < until:
            nf = now * FPS
            if stream.n - nf < lookahead_s * FPS:
                timed("idle", stream.extend_idle, int(nf) + round(margin_s * FPS))
            now = min(until, now + 1 / FPS)

    for e in events:
        top_up(e["at"])
        now = e["at"]
        nf = int(now * FPS)
        body = e["body"]
        turn = turns.setdefault(body["turn"], {})
        if e["path"] == "/begin":
            turn["mood"] = stream.begin_reply(body.get("mood"), nf)
            turn["begun"] = True
            if pre_start:
                speech_s = 0.7 + max(1.0, 0.3 * len(body.get("text", "").split()))
                info = timed("pre_start", stream.pre_start, round(speech_s * FPS), nf, body.get("tags"))
                if info:
                    turn["consumed"] = info.get("consumed", [])
        elif e["path"] == "/piece":
            if "pcm" in body:
                pcm, rate = np.asarray(body["pcm"], np.float64), 16000
            else:
                pcm = np.frombuffer(base64.b64decode(body["audio"]), "<i2").astype(np.float64) / 32767
                rate = int(body["sample_rate"])
            if rate != 16000:
                g = np.gcd(rate, 16000)
                pcm = resample_poly(pcm, 16000 // g, rate // g)
            words = [(w["word"], float(w["start"]), float(w["end"])) for w in body.get("words", [])]
            if not turn.get("begun"):
                turn["mood"] = stream.begin_reply(body.get("mood"), nf)
                turn["begun"] = True
            tags = body.get("tags") or []
            if int(body["index"]) == 0 and turn.get("consumed"):
                done = {(c["tag"], c["word"]) for c in turn["consumed"]}
                tags = [t for t in tags if (t.get("tag"), t.get("word")) not in done]
            t0, m0 = time.perf_counter(), time.monotonic()
            info = stream.speak(pcm, words, round(e["play_at"] * FPS), nf, tags)
            first = 1000 * (info["first_publish"] - m0) if info and info.get("first_publish") else None
            stats.calls.append({"kind": "piece", "ms": 1000 * (time.perf_counter() - t0), "first_ms": first,
                                "turn": body["turn"],
                                "index": int(body["index"]), "audio_s": len(pcm) / 16000,
                                "stages_ms": {k[:-2]: 1000 * info[k] for k in ("features_s", "search_s", "stitch_s",
                                                                                "foot_lock_s")} if info else None})
        elif e["path"] == "/end":
            stream.end_reply(nf, nf)
    top_up(now + lookahead_s)
    stats.seconds = now
    return stats


def summarize(stats: ReplayStats) -> dict:
    out = {}
    for kind in ("piece", "pre_start", "idle"):
        ms = np.array([c["ms"] for c in stats.calls if c["kind"] == kind])
        if len(ms):
            out[kind] = {"n": int(len(ms)), "median_ms": float(np.median(ms)), "p95_ms": float(np.percentile(ms, 95)),
                         "max_ms": float(ms.max())}
            first = np.array([c["first_ms"] for c in stats.calls if c["kind"] == kind and c.get("first_ms") is not None])
            if len(first):
                out[kind] |= {"first_median_ms": float(np.median(first)), "first_max_ms": float(first.max())}
    return out
