"""The presenter's body (notes/plans/presentation_plan.md C2): where Talos looks and points during a talk.

- **Stage:** the room in stage coordinates (metres): origin at mark A, x towards the audience, y to Talos's left when it
  faces the audience, z up. Targets are places in the room, turned into head / arm angles from where Talos stands
  (``Stage.direction``), so they stay right once it can walk between marks (plan S4).
- **Style:** a preset over the generator's settings, switched with ``POST /style`` (``STYLES``).
- **Moves:** smooth changes of a held value, as a sum of minimum-jerk steps: a new move may begin while the last one is
  still going without any jump in speed.
- **GazePlan:** which spot is looked at when. Without vision the gaze sweeps the audience, moving at phrase
  boundaries. Vision (plan step 10) later replaces where the targets come from, nothing else.
- **point_pose:** the arm pose that points somewhere, by inverse kinematics over the four arm joints.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields

import numpy as np

FPS = 50.0
SHOULDER_Z = 0.72  # K1 standing: shoulder and eye height (m)
EYE_Z = 0.88
HEAD_YAW_MAX = 0.87  # 50 deg: a target further round is looked at as far as this
HEAD_PITCH = (-0.25, 0.40)  # rad, + = down
POINT_UP_MAX = np.radians(20)  # a high screen is pointed at a little below its centre; still reads as pointing at it


@dataclass
class Stage:
    screen: tuple[float, float, float] = (-0.3, 1.8, 1.4)
    """Centre of the screen (x, y, z)."""
    audience: tuple[float, float, float] = (3.0, 0.0, 1.2)
    """Centre of the audience, at eye height."""
    audience_width: float = 3.0
    marks: dict = field(default_factory=lambda: {"a": (0.0, 0.0, 15.0), "b": (0.0, 0.8, 15.0)})
    """Spots to stand on: x, y, heading (degrees, 0 = facing the audience, + = turned to Talos's left): an open stance,
    a little towards the screen."""
    mark: str = "a"
    """Where Talos stands (it can't walk yet: plan S4)."""

    @classmethod
    def parse(cls, d: dict | None) -> Stage:
        """From the speech side's ``[present.stage]``. Raises ValueError on anything it doesn't know."""
        d = dict(d or {})
        if bad := set(d) - {f.name for f in fields(cls)}:
            raise ValueError(f"unknown stage settings {sorted(bad)}")
        for k, n in (("screen", 3), ("audience", 3)):
            if k in d:
                d[k] = tuple(float(v) for v in d[k])
                if len(d[k]) != n:
                    raise ValueError(f"stage {k} needs {n} numbers")
        if "marks" in d:
            d["marks"] = {str(k).lower(): tuple(float(v) for v in m) for k, m in d["marks"].items()}
            if any(len(m) != 3 for m in d["marks"].values()):
                raise ValueError("a stage mark needs x, y, heading")
        s = cls(**d)
        s.mark = s.mark.lower()
        if s.mark not in s.marks:
            raise ValueError(f"no stage mark {s.mark!r}")
        return s

    def spots(self, n: int = 5) -> list[tuple[float, float, float]]:
        """n places across the middle 80% of the audience, right to left as Talos sees them."""
        x, y, z = self.audience
        return [(x, y + f * self.audience_width, z) for f in np.linspace(-0.4, 0.4, n)]

    def direction(self, target, height: float) -> tuple[float, float]:
        """(yaw, elevation) in rad of a place, seen from ``height`` above Talos's mark in its own heading (yaw + = left)."""
        x, y, heading = self.marks[self.mark]
        dx, dy = target[0] - x, target[1] - y
        yaw = np.arctan2(dy, dx) - np.radians(heading)
        return float(np.arctan2(np.sin(yaw), np.cos(yaw))), float(np.arctan2(target[2] - height, np.hypot(dx, dy)))

    def head(self, target) -> tuple[float, float]:
        """Head joint angles (yaw, pitch) that look at a place, within what the neck should hold."""
        yaw, up = self.direction(target, EYE_Z)
        return float(np.clip(yaw, -HEAD_YAW_MAX, HEAD_YAW_MAX)), float(np.clip(-up, *HEAD_PITCH))


@dataclass(frozen=True)
class Style:
    arm_gain: float = 1.0  # arm amplitude around the rest pose
    emph_gain: float = 0.15  # extra amplitude on an {emph} word
    activity: float = 0.0  # livelier gestures picked from the library (sd of the intensity target, like a mood's)
    by_time: bool = False  # gesture limits per time (a talk's long slides) instead of per reply
    stage: bool = False  # held gaze, {look:...} and {point:screen}
    sweep: bool = True  # with stage: the gaze wanders over the audience; False = it stays on the middle (one person asks)


STYLES = {
    "conversation": Style(),
    # Rated by Boston 2026-12-22 (plan C2, E6 rounds 1-3). Smaller (1.15, activity 0) looked stagnant; bigger (1.30, 0.8) too
    # quick, with gestures that didn't fit the words.
    "presenter": Style(arm_gain=1.25, emph_gain=0.20, activity=0.35, by_time=True, stage=True),
    # Questions (plan P4): a conversation's arms, and the head stays with the room's middle, where the asker is assumed to be
    # until vision (step 10) knows better.
    "qa": Style(stage=True, sweep=False),
}


def min_jerk(x) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x ** 3 * (10 - 15 * x + 6 * x ** 2)


def move_frames(delta: float, speed: float, lo_s: float, hi_s: float) -> float:
    """Frames for a minimum-jerk move of ``delta`` rad that peaks at ``speed`` rad/s, within lo_s..hi_s."""
    return float(np.clip(1.875 * abs(delta) / speed, lo_s, hi_s) * FPS)


class Moves:
    """A value (vector) that is held, and moved now and then: the sum of its minimum-jerk steps."""

    KEEP = 40 * FPS  # finished steps older than this are folded into the base

    def __init__(self, dim: int):
        self.base = np.zeros(dim)
        self.steps: list[tuple[float, float, np.ndarray]] = []  # (start frame, frames, change)

    def at(self, frames) -> np.ndarray:
        f = np.asarray(frames, float)
        out = np.repeat(self.base[None], len(f), 0)
        for start, n, delta in self.steps:
            out += min_jerk((f - start) / n)[:, None] * delta
        return out

    @property
    def target(self) -> np.ndarray:
        return self.base + sum((d for _, _, d in self.steps), np.zeros_like(self.base))

    def drop_from(self, frame: float) -> None:
        """Forget steps that begin at or after ``frame``; one under way finishes."""
        self.steps = [s for s in self.steps if s[0] < frame]

    def to(self, start: float, frames: float, value) -> None:
        """From ``start``, move to ``value``. Replaces whatever was planned to begin later."""
        self.drop_from(start)
        delta = np.asarray(value, float) - self.target
        if np.any(np.abs(delta) > 1e-9):
            self.steps.append((float(start), max(float(frames), 1.0), delta))
        while self.steps and self.steps[0][0] + self.steps[0][1] < start - self.KEEP:
            self.base = self.base + self.steps.pop(0)[2]


class GazePlan:
    """Where the head looks, and until when at least. Writes into ``moves`` (yaw, pitch, weight): weight 1 = the gaze is
    held, and the gesture's own head motion is turned down."""

    DWELL_S = (2.0, 4.0)  # on one spot of the audience (first guess; track G's G3 measures presenters)
    OVERDUE_S = 1.5  # no phrase boundary for this long after that: move at any word
    LOOK_S = 1.5  # a {look:screen} glance, at least; it ends at the next phrase boundary or {look:audience}
    LEAD_S = 0.2  # eyes move a little before the words
    SPEED = 3.0  # rad/s, peak

    def __init__(self, moves: Moves, seed: int = 0):
        self.moves = moves
        self.rng = np.random.default_rng(seed + 1000)  # its own: gaze must not change which gestures are picked
        self.stage = Stage()
        self.on = False
        self.hold = False  # stay on the middle of the audience instead of sweeping it (Style.sweep)
        self.plan: list[tuple[float, float, str]] = []  # (from frame, until frame, target, see look())

    @property
    def until(self) -> float:
        return self.plan[-1][1] if self.plan else -1e9

    def drop_from(self, frame: float) -> None:
        self.plan = [p for p in self.plan if p[0] < frame]
        self.moves.drop_from(frame)

    def look(self, target: str, start: float, dwell_s: float = 0.0, until: float | None = None) -> None:
        """``target``: a spot of the audience ("0".."4"), "screen", or "point" (the screen, while an arm points at it)."""
        self.drop_from(start)
        place = self.stage.screen if target in ("screen", "point") else self.stage.spots()[int(target)]
        goal = np.array([*self.stage.head(place), 1.0])
        n = move_frames(np.linalg.norm(goal[:2] - self.moves.target[:2]), self.SPEED, 0.4, 0.9)
        self.moves.to(start, n, goal)
        self.plan = self.plan[-50:] + [(float(start), float(start + n + dwell_s * FPS if until is None else until), target)]

    def sweep(self, start: float, slow: float = 1.0) -> None:
        """On to another spot of the audience, more often a near one (``hold``: back to the middle, and stay there)."""
        n = len(self.stage.spots())
        if self.hold:
            if not self.plan or self.plan[-1][2] != str(n // 2):
                self.look(str(n // 2), start)
            return
        i, now = np.arange(n), self.plan[-1][2] if self.plan else "screen"
        if now in ("screen", "point"):  # back to the room: around the middle first
            p = np.exp(-np.abs(i - n // 2) / 1.0)
        else:
            p = np.exp(-np.abs(i - int(now)) / 3.0) * (i != int(now))  # round 1: with 1.5 the head hardly moved in some stretches
        self.look(str(self.rng.choice(n, p=p / p.sum())), start, slow * self.rng.uniform(*self.DWELL_S))

    def fill(self, phrases: list[float], words: list[float], looks: list[tuple[float, str, float | None]],
             slow: float = 1.0) -> None:
        """Plan one stretch, in the order things happen. ``phrases`` = frames where a phrase begins, ``words`` = where any
        word does, ``looks`` = the script's own: (frame, "screen" / "audience" / "point", until (point only))."""
        events = [(f, 1, "phrase", None) for f in phrases] + [(f, 2, "word", None) for f in words]
        for f, _, kind, until in sorted(events + [(f, 0, k, u) for f, k, u in looks], key=lambda e: e[:2]):
            pointing = bool(self.plan) and self.plan[-1][2] == "point" and f < self.until
            if kind == "point":
                self.look("point", f, until=until)
            elif kind == "screen":
                if not pointing:
                    self.look("screen", f, self.LOOK_S)
            elif kind == "audience":
                self.sweep(self.until if pointing else f, slow)
            elif f >= self.until + (self.OVERDUE_S * FPS if kind == "word" else 0) \
                    and not any(f <= g[0] < f + FPS for g in looks):  # the script moves the gaze in a moment anyway
                self.sweep(f, slow)


def phrase_starts(words: list[tuple[str, float, float]], pause_s: float = 0.12) -> list[float]:
    """Seconds where a phrase begins inside a piece: after a pause or a comma."""
    return [b[1] for a, b in zip(words, words[1:]) if b[1] - a[2] >= pause_s or a[0].rstrip().endswith((",", ";", ":", ".", "?", "!"))]


def point_pose(model, side: str, yaw: float, up: float, limits: dict[str, tuple[float, float]],
               rest: dict[str, float], margin: float = 0.1, bend: float = np.radians(12)) -> tuple[dict[str, float], float]:
    """Joint angles of the ``side`` arm that point in a direction (rad, in the trunk's frame): the forearm along it, the
    upper arm a little further out, so the elbow (which bends forward) isn't locked. Of all such poses (an arm straight out to the side can twist
    freely) the one nearest to ``rest``, the arm's calm pose. Returns ({joint: angle}, forearm's angle off the direction)."""
    import mujoco
    from scipy.optimize import least_squares

    S = side.title()
    names = [f"{S}_Shoulder_Pitch", f"{S}_Shoulder_Roll", f"{S}_Elbow_Pitch", f"{S}_Elbow_Yaw"]
    adr = [model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)] for n in names]
    lo, hi = (np.array([limits[n][k] for n in names]) + s * margin for k, s in ((0, 1), (1, -1)))
    trunk, upper, hand = (mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, n) for n in ("Trunk", f"{S}_Arm_3", f"{side}_hand_link"))
    along = np.array([0.0, 1.0 if side == "left" else -1.0, 0.0])  # both arm links point sideways at zero angles
    calm = np.array([rest[n] for n in names])
    data = mujoco.MjData(model)
    up = min(up, POINT_UP_MAX)

    def unit(y):
        return np.array([np.cos(up) * np.cos(y), np.cos(up) * np.sin(y), np.sin(up)])

    want, want_upper = unit(yaw), unit(yaw + bend * along[1])

    def links(q):
        data.qpos[:] = model.qpos0
        data.qpos[adr] = q
        mujoco.mj_kinematics(model, data)
        R = data.xmat[trunk].reshape(3, 3).T
        return R @ data.xmat[upper].reshape(3, 3) @ along, R @ data.xmat[hand].reshape(3, 3) @ along

    def cost(q):
        a, b = links(q)
        return np.concatenate([3 * (b - want), a - want_upper, 0.05 * (q - calm)])

    starts = (calm, calm * [1, 0, 1, 1], np.array([-1.5, 0, 0, 0]))
    best = min((least_squares(cost, np.clip(q0, lo + 1e-3, hi - 1e-3), bounds=(lo, hi)) for q0 in starts), key=lambda r: r.cost)
    _, b = links(best.x)
    return dict(zip(names, best.x.tolist())), float(np.arccos(np.clip(b @ want, -1, 1)))
