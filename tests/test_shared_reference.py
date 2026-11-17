"""Shared-memory reference (src/booster_mjlab/deploy/shared_reference.py): writer and reader in
different processes, stale / missing detection, and LiveReference's fade, hold, ease and heading."""

import math
import multiprocessing as mp
import time

import numpy as np

from booster_mjlab.deploy.shared_reference import LiveReference, ReferenceReader, ReferenceWriter

NAMES = [f"j{i}" for i in range(22)]
DT = 0.02


def frames(k0: int, n: int):
    k = np.arange(k0, k0 + n, dtype=np.float64)[:, None]
    jp = 0.01 * k + np.arange(22) * 1e-3
    jv = np.full((n, 22), 0.5)
    aq = np.tile([1.0, 0.0, 0.0, 0.0], (n, 1))
    return jp, jv, aq


def _writer_process(path: str, t0: float, seconds: float) -> None:
    w = ReferenceWriter(NAMES, DT, t0, path=path, capacity=256)
    end = time.monotonic() + seconds
    written = 0
    while time.monotonic() < end:
        k_now = int((time.monotonic() - t0) / DT)
        upto = k_now + 50  # keep 1 s ahead
        if upto > written:
            w.write(written, *frames(written, upto - written))
            written = upto
        w.beat()
        time.sleep(0.005)
    w.close()


def test_two_processes(tmp_path):
    path = tmp_path / "ref"
    t0 = time.monotonic()
    p = mp.get_context("spawn").Process(target=_writer_process, args=(str(path), t0, 1.5))
    p.start()
    for _ in range(200):  # wait for the writer to create the file
        if path.with_suffix(".json").exists():
            break
        time.sleep(0.01)
    time.sleep(0.05)
    r = ReferenceReader(path, NAMES)
    oks = 0
    for _ in range(40):
        now = time.monotonic()
        got = r.read(now)
        if got.status == "ok":
            oks += 1
            expect = frames(got.k, 1)[0][0]
            assert np.allclose(got.joint_pos, expect)
        time.sleep(0.02)
    assert oks >= 35
    p.join()
    assert r.read().status == "closed"


def test_stale_and_missing(tmp_path):
    t0 = time.monotonic()
    w = ReferenceWriter(NAMES, DT, t0, path=tmp_path / "ref", capacity=128)
    w.write(0, *frames(0, 10))
    r = ReferenceReader(tmp_path / "ref", NAMES, stale_s=0.2)
    assert r.read(t0 + 5 * DT).status == "ok"
    assert r.read(time.monotonic() + 1.0).status == "stale"  # writer silent for a second
    patient = ReferenceReader(tmp_path / "ref", NAMES, stale_s=10.0)
    assert patient.read(t0 + 20 * DT).status == "missing"  # frame 20 not written yet
    try:
        ReferenceReader(tmp_path / "ref", list(reversed(NAMES)))
        raise AssertionError("joint order mismatch not caught")
    except ValueError:
        pass


def test_live_reference_fade_hold_ease_heading(tmp_path):
    t0 = time.monotonic()
    w = ReferenceWriter(NAMES, DT, t0, path=tmp_path / "ref", capacity=1024)
    w.write(0, *frames(0, 200))  # 4 s of frames
    standing = np.zeros(22)
    live = LiveReference(tmp_path / "ref", NAMES, standing, fade_in_s=1.0, hold_s=0.5, ease_s=1.0, stale_s=10.0)
    robot_q = np.array([math.cos(0.3), 0, 0, math.sin(0.3)])  # robot faces yaw 0.6 rad
    start_pos = np.full(22, 0.2)

    jp, jv, aq, state = live.step(t0, start_pos, robot_q)
    assert state == "fade_in" and np.allclose(jp, start_pos)  # starts exactly where the robot is
    yaw = math.atan2(2 * (aq[0] * aq[3]), 1 - 2 * aq[3] ** 2)
    assert abs(yaw - 0.6) < 1e-9  # the reference faces where the robot faces
    _, _, _, state = live.step(t0 + 2.0, start_pos, robot_q)
    assert state == "tracking"
    jp, _, _, _ = live.step(t0 + 3.0, start_pos, robot_q)
    assert np.allclose(jp, frames(150, 1)[0][0])

    # Frames run out at 4 s: hold the last frame, then ease to standing.
    last = live.step(t0 + 3.98, start_pos, robot_q)[0]
    jp, jv, _, state = live.step(t0 + 4.2, start_pos, robot_q)
    assert state == "hold" and np.allclose(jp, last) and not jv.any()
    _, _, _, state = live.step(t0 + 4.6, start_pos, robot_q)
    assert state == "hold"  # 0.4 s into the 0.5 s hold
    _, _, _, state = live.step(t0 + 4.8, start_pos, robot_q)
    assert state == "ease"
    jp, _, _, state = live.step(t0 + 6.0, start_pos, robot_q)
    assert state == "standing" and np.allclose(jp, standing)

    # The stream comes back: fade in again from standing.
    w.write(200, *frames(200, 400))
    jp, _, _, state = live.step(t0 + 6.5, start_pos, robot_q)
    assert state == "fade_in" and np.allclose(jp, standing, atol=1e-6)
    assert [e[1] for e in live.events] == ["attached", "fade_in", "tracking", "hold", "ease", "standing", "fade_in"]


def test_one_unreadable_frame_is_a_blip_not_a_fade(tmp_path):
    """A frame the reader can't get (caught mid-write, or not written yet) for one control step: hold that
    step, then straight back to tracking with the stream's own frame (no 2 s fade-in)."""
    t0 = time.monotonic()
    w = ReferenceWriter(NAMES, DT, t0, path=tmp_path / "ref", capacity=1024)
    w.write(0, *frames(0, 300))
    live = LiveReference(tmp_path / "ref", NAMES, np.zeros(22), fade_in_s=1.0, stale_s=10.0)
    pos, q = np.zeros(22), np.array([1.0, 0, 0, 0])
    live.step(t0, pos, q)
    assert live.step(t0 + 2.0, pos, q)[3] == "tracking"
    before = live.step(t0 + 3.0, pos, q)[0]
    w.stamp[151] = -1  # frame 151 unreadable
    jp, jv, _, state = live.step(t0 + 3.02, pos, q)
    assert state == "hold" and np.allclose(jp, before) and not jv.any()
    jp, jv, _, state = live.step(t0 + 3.04, pos, q)
    assert state == "tracking" and np.allclose(jp, frames(152, 1)[0][0]) and jv.any()
    # A longer gap (0.2 s) still fades back in.
    w.stamp[160:170] = -1
    assert live.step(t0 + 3.2, pos, q)[3] == "hold"
    assert live.step(t0 + 3.4, pos, q)[3] == "fade_in"


def test_reader_waits_for_a_write_in_progress(tmp_path):
    """The sequence number is odd while the writer works: the reader waits (a few ms at most) instead of
    giving up, and only reports "torn" if the write never finishes."""
    import threading

    from booster_mjlab.deploy.shared_reference import _SEQ

    t0 = time.monotonic()
    w = ReferenceWriter(NAMES, DT, t0, path=tmp_path / "ref", capacity=256)
    w.write(0, *frames(0, 100))
    r = ReferenceReader(tmp_path / "ref", NAMES, stale_s=10.0)
    w.header[_SEQ] += 1  # a write begins...

    def finish():
        time.sleep(0.002)
        w.header[_SEQ] += 1  # ...and ends 2 ms later

    th = threading.Thread(target=finish)
    th.start()
    assert r.read(t0 + 0.5).status == "ok"
    th.join()
    w.header[_SEQ] += 1  # a write that never ends (the writer died mid-write)
    assert r.read(t0 + 0.5).status == "torn"


def test_writer_restart_and_late_start(tmp_path):
    """The robot's loop may start first, and the planner may restart: no crash, re-attach, re-align."""
    path = tmp_path / "ref"
    live = LiveReference(path, NAMES, np.zeros(22), fade_in_s=0.1, hold_s=0.1, ease_s=0.1, attach_every_s=0.0)
    q = np.array([1.0, 0, 0, 0])
    now = time.monotonic()
    assert live.step(now, np.zeros(22), q)[3] == "hold"  # no writer yet: hold where the robot is
    w1 = ReferenceWriter(NAMES, DT, now, path=path, capacity=256)
    w1.write(0, *frames(0, 100))
    assert live.step(time.monotonic(), np.zeros(22), q)[3] == "fade_in"
    first_reader = live.reader
    w1.close()
    t1 = time.monotonic()
    assert live.step(t1, np.zeros(22), q)[3] == "hold"  # closed
    w2 = ReferenceWriter(NAMES, DT, t1, path=path, capacity=256)  # restart: new file renamed into place
    w2.write(0, *frames(0, 100))
    jp, _, _, state = live.step(t1 + 0.05, np.zeros(22), q)
    assert live.reader is not first_reader and state == "fade_in"
    assert not list(tmp_path.glob("*.tmp*"))  # no temporary files left behind


def test_booster_deploy_copy_is_identical():
    """booster_deploy's k1_gesture_live imports its own copy of shared_reference.py (the robot's system Python
    can't import booster_mjlab). Skipped when booster_deploy isn't checked out next to this repo."""
    from pathlib import Path

    import pytest

    ours = Path(__file__).parents[1] / "src/booster_mjlab/deploy/shared_reference.py"
    theirs = Path(__file__).parents[2] / "booster_deploy/tasks/gesture_tracking/shared_reference.py"
    if not theirs.exists():
        pytest.skip(f"no {theirs}")
    assert ours.read_text() == theirs.read_text(), f"copy it: cp {ours} {theirs}"
