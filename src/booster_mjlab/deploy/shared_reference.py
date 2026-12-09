"""The live reference between two processes on one machine: the gesture planner writes 50 Hz frames,
the robot's control loop reads the frame for "now" (notes/archive/onboard_plan.md, step 1).

Why a file in /dev/shm: /dev/shm is RAM, not disk. Both processes map the same file into memory with
``numpy.memmap``, so the reader sees the writer's numbers without any copying or messages. It works
across Python versions (the robot's control loop runs the system Python with ROS 2; the planner runs
our uv venv), and unlike ``multiprocessing.shared_memory`` before Python 3.13, a reader exiting
doesn't delete the block.

Layout (all float64): a 16-number header, then a ring of ``capacity`` frames. Frame k lives in slot
``k % capacity`` and carries its own index (``stamp``), so the reader can tell a fresh frame from an
old one in the same slot. Each frame: joint positions and velocities (the policy's joint order) and
the trunk ("anchor") quaternion w x y z. Frame k is meant for time ``t0 + k * dt`` on
``time.monotonic()``, which all processes on one machine share.

Torn reads: the writer bumps a sequence number to odd before writing and to even after; the reader
retries if it saw an odd number or the number changed while it copied.

Restarts: a new writer builds its file under a temporary name and renames it into place, so a reader
never maps a half-made file (touching a mapped file while another process shrinks it crashes the reader
with SIGBUS, and the reader is the robot's control loop). The reader keeps the old file mapped, sees
it as closed or stale, and ``LiveReference`` attaches to the new one.

Only numpy, so this file can be copied as-is into booster_deploy (its gesture task imports it).
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DEFAULT_PATH = Path("/dev/shm/k1_gesture_reference")
MAGIC, VERSION = 20261113.0, 1.0
HEADER = 16
# header slots
_MAGIC, _VERSION, _SEQ, _T0, _DT, _N_PUB, _BEAT, _CAP, _NJ, _CLOSED, _PID = range(11)


def _sizes(capacity: int, n_joints: int) -> tuple[int, ...]:
    return (HEADER, capacity, capacity * n_joints, capacity * n_joints, capacity * 4)


def _views(mm: np.ndarray, capacity: int, n_joints: int) -> tuple[np.ndarray, ...]:
    sizes = _sizes(capacity, n_joints)
    out, o = [], 0
    for s in sizes:
        out.append(mm[o:o + s])
        o += s
    header, stamp, jp, jv, aq = out
    return header, stamp, jp.reshape(capacity, n_joints), jv.reshape(capacity, n_joints), aq.reshape(capacity, 4)


class ReferenceWriter:
    """The planner's side. ``write(k0, jp, jv, aq)`` (re)writes frames k0.. (plans can change frames
    that were already written but not yet played); ``beat()`` tells the reader the writer is alive."""

    def __init__(self, joint_names: list[str], dt: float, t0: float, path: Path = DEFAULT_PATH,
                 capacity: int = 1024):
        self.path, self.capacity, self.n_joints = Path(path), capacity, len(joint_names)
        total = sum(_sizes(capacity, self.n_joints))
        tmp = self.path.with_name(self.path.name + f".tmp{os.getpid()}")
        self.mm = np.memmap(tmp, dtype=np.float64, mode="w+", shape=(total,))
        self.mm[:] = 0.0
        self.header, self.stamp, self.jp, self.jv, self.aq = _views(self.mm, capacity, self.n_joints)
        self.stamp[:] = -1
        h = self.header
        h[_T0], h[_DT], h[_CAP], h[_NJ], h[_PID] = t0, dt, capacity, self.n_joints, os.getpid()
        h[_N_PUB], h[_BEAT], h[_VERSION], h[_MAGIC] = 0, time.monotonic(), VERSION, MAGIC  # magic last: "ready"
        self.mm.flush()
        meta = self.path.with_suffix(".json")
        meta_tmp = meta.with_name(meta.name + f".tmp{os.getpid()}")
        meta_tmp.write_text(json.dumps(
            {"version": VERSION, "joint_names": list(joint_names), "dt": dt, "t0": t0, "capacity": capacity}))
        os.replace(meta_tmp, meta)
        os.replace(tmp, self.path)  # readers see the whole new file or the old one, never half of one

    def write(self, k0: int, jp: np.ndarray, jv: np.ndarray, aq: np.ndarray) -> None:
        n = len(jp)
        if n == 0:
            return
        if n > self.capacity // 2:
            raise ValueError(f"writing {n} frames at once; the ring holds {self.capacity}")
        h = self.header
        k = np.arange(k0, k0 + n)
        s = k % self.capacity
        h[_SEQ] += 1  # odd: writing
        self.stamp[s] = -1
        self.jp[s], self.jv[s], self.aq[s] = jp, jv, aq
        self.stamp[s] = k
        h[_N_PUB] = max(h[_N_PUB], k0 + n)
        h[_SEQ] += 1  # even: done
        h[_BEAT] = time.monotonic()

    def beat(self) -> None:
        self.header[_BEAT] = time.monotonic()

    def close(self, remove: bool = False) -> None:
        self.header[_CLOSED] = 1.0
        self.mm.flush()
        if remove:
            self.path.unlink(missing_ok=True)
            self.path.with_suffix(".json").unlink(missing_ok=True)


@dataclass
class Read:
    k: int
    status: str  # "ok" | "missing" (frame k not written yet) | "stale" (writer silent) | "closed" | "torn"
    joint_pos: np.ndarray | None = None
    joint_vel: np.ndarray | None = None
    anchor_quat: np.ndarray | None = None


class ReferenceReader:
    """The control loop's side: ``read(now)`` returns the frame for that ``time.monotonic()``."""

    def __init__(self, path: Path = DEFAULT_PATH, joint_names: list[str] | None = None, stale_s: float = 0.2):
        self.path, self.stale_s = Path(path), stale_s
        self.inode = os.stat(self.path).st_ino  # which file we mapped (a restarted writer makes a new one)
        meta = json.loads(self.path.with_suffix(".json").read_text())
        if meta["version"] != VERSION:
            raise ValueError(f"{self.path}: version {meta['version']}, this reader understands {VERSION}")
        if joint_names is not None and list(joint_names) != meta["joint_names"]:
            raise ValueError(f"{self.path}: the writer's joint order differs from the policy's:\n"
                             f"  writer {meta['joint_names']}\n  policy {list(joint_names)}")
        self.joint_names, self.capacity, self.n_joints = meta["joint_names"], meta["capacity"], len(meta["joint_names"])
        total = sum(_sizes(self.capacity, self.n_joints))
        self.mm = np.memmap(self.path, dtype=np.float64, mode="r", shape=(total,))
        self.header, self.stamp, self.jp, self.jv, self.aq = _views(self.mm, self.capacity, self.n_joints)
        if self.header[_MAGIC] != MAGIC:
            raise ValueError(f"{self.path} isn't a gesture reference (or the writer hasn't finished starting)")
        self.t0, self.dt = float(self.header[_T0]), float(self.header[_DT])

    def frame_index(self, now: float) -> int:
        return int(round((now - self.t0) / self.dt))

    def writer_age(self, now: float | None = None) -> float:
        return (time.monotonic() if now is None else now) - float(self.header[_BEAT])

    def read(self, now: float | None = None) -> Read:
        now = time.monotonic() if now is None else now
        k = self.frame_index(now)
        h = self.header
        if h[_CLOSED]:
            return Read(k, "closed")
        if self.writer_age(now) > self.stale_s:
            return Read(k, "stale")
        if k < 0 or k >= h[_N_PUB]:
            return Read(k, "missing")
        s = k % self.capacity
        # The writer rewrites ~20 s of frames every 20 ms (about a millisecond of work), so a read lands inside
        # a write now and then: wait for it to finish, up to ~4 ms of the 20 ms control step.
        for _ in range(40):
            seq = h[_SEQ]
            if seq % 2:
                time.sleep(0.0001)
                continue
            stamp = self.stamp[s]
            jp, jv, aq = self.jp[s].copy(), self.jv[s].copy(), self.aq[s].copy()
            if h[_SEQ] == seq and self.stamp[s] == stamp:
                if stamp != k:
                    return Read(k, "missing")
                return Read(k, "ok", jp, jv, aq)
        return Read(k, "torn")


def _yaw(q: np.ndarray) -> float:
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def _quat_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return np.array([aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw])


def _smooth(w: float) -> float:
    w = min(max(w, 0.0), 1.0)
    return w * w * (3 - 2 * w)


class LiveReference:
    """What the robot tracks, every control step, given the shared reference and what can go wrong.

    - **Attaching:** the writer may start after the robot's loop, stop, or restart; every ``attach_every_s``
      without good frames it looks for a (new) file at ``path`` and maps it.

    - **Fade in** from the robot's own joint positions to the stream over ``fade_in_s`` (at start, and
      again whenever the stream comes back after a gap).
    - **Heading:** the stream's trunk faces its own direction; the first good frame fixes a yaw offset
      so the reference faces where the robot faces. The offset stays for the session.
    - **Stream lost** (writer stopped, frame missing, torn): hold the last frame for ``hold_s`` with zero
      velocity, then ease to the standing pose over ``ease_s`` and stand there.
    - **Blips:** a gap shorter than ``blip_s`` while tracking (one unreadable frame) goes straight back to
      tracking: the stream has moved on by a frame or two, no fade is needed. (Before 2026-11-17 every such
      frame cost a 2 s fade-in: 4 in a 7-minute rehearsal.)

    ``step(now, joint_pos, robot_quat)`` returns (joint_pos, joint_vel, anchor_quat, state), state one of
    "fade_in" | "tracking" | "hold" | "ease" | "standing"; ``events`` lists the state changes and attaches
    (for logs).
    """

    def __init__(self, path: Path, joint_names: list[str], standing_joint_pos: np.ndarray, fade_in_s: float = 2.0,
                 hold_s: float = 0.5, ease_s: float = 2.0, stale_s: float = 0.2, attach_every_s: float = 0.5,
                 blip_s: float = 0.1):
        self.path, self.joint_names, self.stale_s = Path(path), list(joint_names), stale_s
        self.attach_every_s, self.next_attach = attach_every_s, -math.inf
        self.reader: ReferenceReader | None = None
        self.standing = np.asarray(standing_joint_pos, dtype=np.float64)
        self.fade_in_s, self.hold_s, self.ease_s, self.blip_s = fade_in_s, hold_s, ease_s, blip_s
        self.was_tracking = False  # the state a hold interrupted was "tracking"
        self.yaw_q: np.ndarray | None = None
        self.state, self.since = "start", 0.0
        self.from_pos: np.ndarray | None = None  # where a fade or ease starts
        self.last: tuple[np.ndarray, np.ndarray] | None = None  # last output (joint pos, anchor quat)
        self.lost_at = 0.0
        self.events: list[tuple[float, str, str]] = []
        self.counts: dict[str, int] = {}

    def _enter(self, state: str, now: float, why: str = "") -> None:
        if state != self.state:
            self.events.append((now, state, why))
        self.state, self.since = state, now

    def _attach(self, now: float) -> None:
        """Map the file at ``path`` if there is one we haven't mapped yet. A joint-order mismatch raises:
        that writer's frames would drive the wrong joints."""
        if now < self.next_attach:
            return
        self.next_attach = now + self.attach_every_s
        try:
            inode = os.stat(self.path).st_ino
        except FileNotFoundError:
            return
        if self.reader is not None and inode == self.reader.inode:
            return
        try:
            reader = ReferenceReader(self.path, self.joint_names, self.stale_s)
        except (FileNotFoundError, json.JSONDecodeError):
            return  # caught the writer mid-start; next time
        self.reader, self.yaw_q = reader, None  # a new session faces its own way: align again
        self.events.append((now, "attached", str(self.path)))

    def step(self, now: float, joint_pos: np.ndarray, robot_quat: np.ndarray):
        if self.reader is None:
            self._attach(now)
        r = self.reader.read(now) if self.reader is not None else Read(-1, "no_writer")
        if r.status in ("closed", "stale", "no_writer"):
            old = self.reader
            self._attach(now)  # maybe a new writer is up
            if self.reader is not None and self.reader is not old:
                r = self.reader.read(now)
        self.counts[r.status] = self.counts.get(r.status, 0) + 1
        if r.status == "ok":
            if self.yaw_q is None:
                half = (_yaw(robot_quat) - _yaw(r.anchor_quat)) / 2
                self.yaw_q = np.array([math.cos(half), 0.0, 0.0, math.sin(half)])
            aq = _quat_mul(self.yaw_q, r.anchor_quat)
            if self.state == "hold" and self.was_tracking and now - self.lost_at <= self.blip_s:
                self._enter("tracking", now, "blip")
            if self.state not in ("fade_in", "tracking"):
                self.from_pos = (np.asarray(joint_pos, dtype=np.float64).copy() if self.last is None
                                 else self.last[0].copy())
                self._enter("fade_in", now)
            jp, jv = r.joint_pos, r.joint_vel
            if self.state == "fade_in":
                w = _smooth((now - self.since) / self.fade_in_s)
                jp, jv = (1 - w) * self.from_pos + w * jp, w * jv
                if w >= 1.0:
                    self._enter("tracking", now)
            self.last = (jp, aq)
            return jp, jv, aq, self.state

        # No good frame this step.
        if self.last is None:  # nothing ever arrived: stand where we are, facing where we face
            self.last = (np.asarray(joint_pos, dtype=np.float64).copy(), np.asarray(robot_quat, dtype=np.float64))
            self._enter("hold", now, r.status)
        if self.state in ("fade_in", "tracking", "start"):
            self.lost_at, self.was_tracking = now, self.state == "tracking"
            self._enter("hold", now, r.status)
        zero = np.zeros_like(self.standing)
        if self.state == "hold":
            if now - self.since < self.hold_s:
                return self.last[0], zero, self.last[1], "hold"
            self.from_pos = self.last[0].copy()
            self._enter("ease", now, r.status)
        if self.state == "ease":
            u = min(max((now - self.since) / self.ease_s, 0.0), 1.0)
            w = _smooth(u)
            jp = (1 - w) * self.from_pos + w * self.standing
            jv = (self.standing - self.from_pos) * (6 * u * (1 - u)) / self.ease_s  # d/dt of the smoothstep
            self.last = (jp, self.last[1])
            if w >= 1.0:
                self._enter("standing", now, r.status)
            return jp, jv, self.last[1], self.state
        return self.standing.copy(), zero, self.last[1], "standing"
