"""Context gestures: what the robot *says* shapes its motion, on top of the audio-driven beats
(notes/plans/context_gesture_plan.md).

The speech loop's LLM marks words with tags (``{wave}``, ``{point:you}``, ``{emph}``, ``{mood:sad}``...);
the speech loop strips them before TTS and sends them with each piece, already timed to their word.
This module holds everything the generator needs to act on them, apart from the planning itself
(``stream.MotionStream.speak``):

- **Data:** each library take's emotion (BEAT fixes it by take number) and BEAT2's semantic
  annotations (``sem/``: gesture type, time span and trigger word per gesture).
- **Rules:** which tags are known, how often each may happen (``RateLimiter``). The LLM is never
  trusted with rates; a tag that breaks a rule is dropped and logged, and the beats carry on.
- **Style:** per mood, how retrieval and the motion change (``MOODS``); smooth head and arm-size
  modulation applied to the reference frames as they are published (``Modulation``).

Three layers (the plan's names): 1 named gestures (a library unit forced onto the tagged word),
2 emphasis (one word gets a bigger stroke exactly on its accent), 3 mood (the whole reply).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from booster_mjlab.gesture.stage import Moves

DATA = Path.home() / "robotics/data"
SEM_DIR = DATA / "BEAT2/beat_english_v2.0.0/sem"
NAMED_FILE = Path(__file__).with_name("named_gestures.json")
FPS = 50.0

# BEAT: "64 [questions] were for neutral emotions, and the remaining seven had eight questions each"; the
# take number decides the emotion. Checked 2026-11-13 against BEAT v1's per-take label files (identical
# for Wayne, Lawrence, Miranda). Sadness has 6 takes (81-86), the rest 8. Conversation takes are neutral.
EMOTION_TAKES = ((1, 64, "neutral"), (65, 72, "happiness"), (73, 80, "anger"), (81, 86, "sadness"),
                 (87, 94, "contempt"), (95, 102, "surprise"), (103, 110, "fear"), (111, 118, "disgust"))

NAMED = ("wave", "wave:long", "point:you", "point:me", "big", "arms_up")  # library units placed on a word
HEAD = ("nod", "shake")  # made in code: added to the head joints
POINT = "point:screen"  # a talk's tag (gesture/stage.py): an arm pose laid over the motion, counted like a named gesture
TAGS = NAMED + HEAD + ("emph", POINT)


def take_emotion(take: str) -> str:
    """'9_miranda_0_81_81' -> 'sadness'. Conversation takes ('<id>_<name>_1_...') are neutral."""
    parts = take.split("_")
    if len(parts) < 4 or parts[2] != "0":
        return "neutral"
    n = int(parts[3])
    for lo, hi, emo in EMOTION_TAKES:
        if lo <= n <= hi:
            return emo
    return "neutral"


def load_sem(take: str, sem_dir: Path = SEM_DIR) -> list[dict]:
    """BEAT2 semantic rows of one take: {label, kind (beat / deictic / iconic / metaphoric / other),
    level (l / m / h), start, end (s), score, word}. File format (tab-separated, no header):
    ``04_deictic_h  4.035  4.702  0.667  0.4  for me``. Missing file: []."""
    path = sem_dir / f"{take}.txt"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        p = line.split("\t")
        if len(p) < 5:
            continue
        label = p[0].strip()
        name = label.split("_", 1)[1] if "_" in label and label[:2].isdigit() else label
        kind, _, level = name.partition("_")
        if kind not in ("deictic", "iconic", "metaphoric", "beat"):
            kind = "other"  # need_cut, habit, nogesture: not gestures
        try:
            rows.append({"label": label, "kind": kind, "level": level, "start": float(p[1]), "end": float(p[2]),
                         "score": float(p[4]), "word": p[5].strip().lower() if len(p) > 5 else ""})
        except ValueError:
            continue
    return rows


# ------------------------------------------------------------------------------------------- moods


@dataclass(frozen=True)
class MoodStyle:
    """How one mood changes the motion. Starting values from library v0 (2026-11-13): happy takes
    move hands ~1.4x faster than neutral, sad ones 0.7-0.9x with hands 2-17 cm lower (all three
    speakers). Xu et al. (RO-MAN 2013): amplitude, hand height, head up/down and speed matter most."""

    emotion: str | None  # library takes preferred by retrieval (None: no preference)
    activity: float  # shift of the intensity target (sd of the take's unit activity)
    stretch: float  # preferred log time-stretch: < 0 = units played faster, > 0 = slower
    gain: float  # arm amplitude around the rest pose (1 = unchanged)
    head_pitch: float  # rad added to head pitch (+ = looking down)


MOODS = {
    "neutral": MoodStyle(None, 0.0, 0.0, 1.0, 0.0),
    "happy": MoodStyle("happiness", 0.5, -0.07, 1.10, -0.05),
    "sad": MoodStyle("sadness", -0.7, 0.07, 0.85, 0.09),
    "excited": MoodStyle("happiness", 1.0, -0.10, 1.15, -0.05),
    "calm": MoodStyle(None, -0.3, 0.05, 0.95, 0.0),
}


@dataclass
class ContextCfg:
    enabled: bool = True
    """Off: tags are ignored (logged as dropped), the motion is beats only."""
    force_mood: str | None = None
    """Testing only (plan M3): every reply gets this mood, whatever its tag says."""
    moods: tuple[str, ...] = ("happy", "sad")
    """Moods acted on; others fall back to neutral (``excited`` / ``calm`` exist but wait for the viewer test)."""
    named_file: Path = NAMED_FILE
    # Layer 1: named gestures
    stroke_lead_s: float = 0.1
    """The stroke lands this long before its word starts (strokes come with or just before the word)."""
    snap_s: float = 0.15
    """... then moves to the nearest audio accent within this distance (the beat)."""
    min_prep_s: float = 0.3
    """At least this much of the gesture's preparation must fit before the stroke, or it is dropped."""
    min_gap_s: float = 0.3
    """A beat segment shorter than this next to a named gesture is absorbed into the gesture instead."""
    # Rates (the LLM is not trusted with these)
    max_named_per_reply: int = 2
    max_named_per_piece: int = 1
    max_emph_per_reply: int = 1
    max_head_per_reply: int = 2
    cooldown_s: dict = field(default_factory=lambda: {"wave": 20.0, "wave:long": 20.0, "point:me": 20.0, "default": 10.0})
    """Seconds before the same tag may play again (wave 20: a greeting and a goodbye in a short chat both play)."""
    rate_scale: float = 1.0
    """Multiplies the per-reply limits and divides the cooldowns (2 = the "dense" test version)."""
    # Presenter style: a slide is one long "reply" (~100 words), so these replace the per-reply limits. The speech side's
    # present/script.py (NAMED_GAP_S) warns by the same rules at rehearsal.
    named_gap_s: float = 8.0
    emph_gap_s: float = 4.0
    head_gap_s: float = 6.0
    # {point:screen}
    point_hold_s: float = 1.3
    point_speed: float = 3.5
    """Peak joint speed (rad/s) of the arm on its way to the point and back."""
    point_late_s: float = 0.4
    """A point that can't arrive within this long after its word is dropped."""
    point_life: float = 0.1
    """Share of the gesture's own arm motion left during the hold, so the arm isn't frozen."""
    point_other_arm: float = 0.3
    """Size of the other arm's gestures meanwhile: nearly resting, as people do (at 0.6 it jittered beside a still point)."""
    gaze_own_head: float = 0.4
    """Share of the gesture's own head motion left while a gaze is held."""
    max_gain: float = 0.4
    """Arm amplitude never grows by more than this in total (style + mood + emphasis)."""
    # Layer 2: emphasis
    emph_activity: float = 1.0
    emph_timing_mult: float = 4.0
    emph_reach_w: float = 0.5
    emph_before_activity: float = -0.5
    emph_after_activity: float = -0.8
    """The segment after the emphasis: calm, so the stroke gets a visible hold (contrast)."""
    emph_gain: float = 0.15
    emph_gain_s: float = 0.4
    emph_head_dip: float = 0.07
    emph_head_dip_s: float = 0.35
    # Head gestures
    nod_amp: float = 0.14
    nod_s: float = 0.8
    shake_amp: float = 0.2
    shake_s: float = 1.0
    # Layer 3: mood
    w_mood: float = 0.6
    mood_ramp_s: float = 1.0
    mood_decay_s: float = 5.0

    def limit(self, n: int) -> int:
        return max(1, int(round(n * self.rate_scale)))

    def cooldown(self, tag: str) -> float:
        return self.cooldown_s.get(tag, self.cooldown_s["default"]) / self.rate_scale

    def mood(self, name: str | None) -> MoodStyle:
        return MOODS[name] if name in MOODS and name in self.moods else MOODS["neutral"]


class RateLimiter:
    """Per reply counts and per tag cooldowns, on the timeline's clock (seconds)."""

    def __init__(self, cfg: ContextCfg):
        self.cfg = cfg
        self.last: dict[str, float] = {}
        self.by_time = False  # presenter style: gaps in seconds instead of counts per reply
        self.new_reply()

    def new_reply(self) -> None:
        self.named = self.emph = self.head = 0

    def check(self, tag: str, t: float, piece_named: int = 0) -> str | None:
        """Why ``tag`` at time ``t`` must be dropped, or None if it may play (then call ``commit``)."""
        c = self.cfg
        if not c.enabled:
            return "disabled"
        if tag not in TAGS:
            return "unknown"
        named = NAMED + (POINT,)
        if self.by_time:
            group, gap = ((named, c.named_gap_s) if tag in named else (HEAD, c.head_gap_s) if tag in HEAD
                          else (("emph",), c.emph_gap_s))
            if tag in named and piece_named >= c.limit(c.max_named_per_piece):
                return "piece_limit"
            if t - max(self.last.get(g, -1e9) for g in group) < gap / c.rate_scale:
                return "too_soon"
        elif tag in named:
            if self.named >= c.limit(c.max_named_per_reply):
                return "reply_limit"
            if piece_named >= c.limit(c.max_named_per_piece):
                return "piece_limit"
        elif tag == "emph" and self.emph >= c.limit(c.max_emph_per_reply):
            return "reply_limit"
        elif tag in HEAD and self.head >= c.limit(c.max_head_per_reply):
            return "reply_limit"
        if tag != "emph" and t - self.last.get(tag, -1e9) < c.cooldown(tag):
            return "cooldown"
        return None

    def commit(self, tag: str, t: float) -> None:
        if tag in NAMED + (POINT,):
            self.named += 1
        elif tag == "emph":
            self.emph += 1
        elif tag in HEAD:
            self.head += 1
        self.last[tag] = t

    def forget_after(self, t: float) -> None:
        """The reply was cut at ``t``: tags planned for later never played."""
        self.last = {k: v for k, v in self.last.items() if v <= t}


def load_named(path: Path = NAMED_FILE) -> dict[str, list[dict]]:
    """``named_gestures.json``: tag -> variants. A variant is either a library unit window
    ``{"clip": <library clip name>, "a": frame, "b": frame, "stroke": frame from a, "side": ...}``
    (50 fps frames of that clip) or an external GMR clip ``{"pkl": path, ...}`` (same keys)."""
    if not path.exists():
        return {}
    d = json.loads(path.read_text())
    return {k: v for k, v in d.get("gestures", {}).items() if v}


# ------------------------------------------------------------------------------------------- modulation


def _bump(t: np.ndarray, center: float, half: float) -> np.ndarray:
    """Smooth 0 -> 1 -> 0 bump (raised cosine) over [center - half, center + half]."""
    x = np.clip((t - center) / half, -1.0, 1.0)
    return 0.5 * (1 + np.cos(np.pi * x))


class Modulation:
    """Smooth changes laid on the reference as it is published: arm amplitude (``gain``) and head
    offsets. Mood is a piecewise-linear level (keyframes, held after the last one); emphasis, nods
    and shakes are short events. All functions of the frame number only, so re-publishing a frame
    always gives the same value."""

    def __init__(self) -> None:
        self.keys: list[tuple[float, float, float]] = [(0.0, 0.0, 0.0)]  # (frame, gain - 1, head pitch)
        self.events: list[tuple[str, float, float, float]] = []  # (kind, center frame, amplitude, length frames)
        # Body duck (barge-in, notes/plans/barge_in_plan.md B3): 0 = off, 1 = arms at duck_gain of their size and the head
        # held at head_hold. Piecewise linear like the mood, smoothed (smoothstep) where it is used.
        self.duck_keys: list[tuple[float, float]] = [(0.0, 0.0)]
        self.duck_gain = 0.4
        self.head_hold: np.ndarray | None = None
        # Presenter style (gesture/stage.py): arm amplitude, held gaze (head yaw, pitch, weight), pointing weight per arm
        self.style_gain = Moves(1)
        self.gaze = Moves(3)
        self.point = {"left": Moves(1), "right": Moves(1)}

    def duck_level(self, f) -> np.ndarray:
        k = np.array(self.duck_keys)
        w = np.interp(np.asarray(f, float), k[:, 0], k[:, 1])
        return w * w * (3 - 2 * w)

    def set_duck(self, start: float, ramp: float, target: float) -> None:
        """From frame ``start``, move the duck from where it is to ``target`` (0 or 1) over ``ramp`` frames."""
        w0 = float(np.interp(start, *np.array(self.duck_keys).T))
        self.duck_keys = [k for k in self.duck_keys if k[0] < start] + [(start, w0), (start + max(ramp, 1.0), target)]

    def level(self, f: float) -> tuple[float, float]:
        k = np.array(self.keys)
        return float(np.interp(f, k[:, 0], k[:, 1])), float(np.interp(f, k[:, 0], k[:, 2]))

    def set_mood(self, start: float, ramp: float, gain: float, head_pitch: float) -> None:
        """From frame ``start``, move from the current level to (gain, head pitch) over ``ramp`` frames."""
        g0, h0 = self.level(start)
        self.keys = [k for k in self.keys if k[0] < start] + [(start, g0, h0), (start + max(ramp, 1.0), gain - 1.0, head_pitch)]

    def add(self, kind: str, center: float, amp: float, length: float) -> None:
        self.events.append((kind, center, amp, length))
        if len(self.events) > 64:  # old events never matter again
            self.events = self.events[-64:]

    def drop_after(self, frame: float) -> None:
        """Forget events that start at or after ``frame`` (barge-in: the reply they belonged to was cut).
        Events already under way finish, so the head and arms don't jump."""
        def start(e):
            kind, c, _, n = e
            return c - n / 4 if kind in ("nod", "shake") else c - n / 2
        self.events = [e for e in self.events if start(e) < frame]
        self.gaze.drop_from(frame)
        for m in self.point.values():
            m.drop_from(frame)
            if m.target[0] > 0:  # the arm is up, or on its way: down again
                m.to(frame, 0.7 * FPS, 0.0)

    def at(self, frames: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(gain - 1 per frame, head offset (yaw, pitch) per frame)."""
        f = np.asarray(frames, float)
        k = np.array(self.keys)
        gain = np.interp(f, k[:, 0], k[:, 1]) + self.style_gain.at(f)[:, 0]
        head = np.zeros((len(f), 2))
        head[:, 1] = np.interp(f, k[:, 0], k[:, 2])
        for kind, c, amp, n in self.events:
            if f[-1] < c - n or f[0] > c + n:
                continue
            if kind == "gain":
                gain = gain + amp * _bump(f, c, n / 2)
            elif kind == "dip":  # one smooth dip of the head, deepest at c
                head[:, 1] += amp * _bump(f, c, n / 2)
            elif kind == "nod":  # two dips, the first deepest at c
                t = (f - (c - n / 4)) / n
                m = (t >= 0) & (t <= 1)
                head[m, 1] += amp * 0.5 * (1 - np.cos(4 * np.pi * t[m])) * np.where(t[m] < 0.5, 1.0, 0.6)
            elif kind == "shake":  # yaw left-right twice, eased in and out
                t = (f - (c - n / 4)) / n
                m = (t >= 0) & (t <= 1)
                head[m, 0] += amp * np.sin(4 * np.pi * t[m]) * np.sin(np.pi * t[m])
        return gain, head
