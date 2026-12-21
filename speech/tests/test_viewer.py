"""speech/src/speech/present/viewer.py (presentation_plan.md P2): slide changes on time, console, buttons."""

import json
import time
import urllib.error
import urllib.request

import pytest

from speech.present import viewer as v
from speech.present.deck import Deck, Slide


@pytest.fixture
def deck(tmp_path):
    (tmp_path / "slides").mkdir()
    (tmp_path / "secret.txt").write_text("no")
    slides = []
    for n in range(1, 4):
        (tmp_path / f"slides/{n:02d}.png").write_bytes(b"png%d" % n)
        slides.append(Slide(n, f"S{n}", "", f"note {n}", f"slides/{n:02d}.png", 30.0))
    return Deck("Test", 90.0, slides, {}, dir=tmp_path)


@pytest.fixture
def make(deck):
    servers = []

    def _make(**kw):
        servers.append(v.SlideServer(deck, port=0, **kw))
        return servers[-1]

    yield _make
    for s in servers:
        s.close()


def drain(q, seconds=0.0):
    """Everything in the queue after `seconds`: [(event, data)]."""
    time.sleep(seconds)
    return [q.get_nowait() for _ in range(q.qsize())]


def slides_of(messages):
    return [(e, d.get("slide")) for e, d in messages if e in ("slide", "cancel")]


def get(server, path, **kw):
    return urllib.request.urlopen(f"http://127.0.0.1:{server.port}{path}", timeout=3, **kw)


def post(server, path, body, kind="application/json"):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{server.port}{path}", data=data, headers={"Content-Type": kind})
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


# --- slide changes ---


def test_timed_change_is_sent_early_and_happens_on_time(make):
    s = make(lead_s=0.15)
    q = s.connect(console=False)
    assert slides_of(drain(q)) == [("slide", 1)]
    at = time.monotonic() + 0.4
    s.show(2, at)
    assert slides_of(drain(q, 0.1)) == [] and s.slide == 1
    assert drain(q, 0.2) == [("slide", {"slide": 2, "at": at})]
    assert s.slide == 1  # sent, but not yet due
    time.sleep(0.2)
    assert s.slide == 2


def test_changes_happen_in_time_order_and_now_by_default(make):
    s = make(lead_s=0.02)
    now = time.monotonic()
    s.show(3, now + 0.2)
    s.show(2, now + 0.1)
    time.sleep(0.15)
    assert s.slide == 2
    time.sleep(0.15)
    assert s.slide == 3
    s.show(0)
    time.sleep(0.05)
    assert s.slide == 0
    with pytest.raises(ValueError, match="no slide 4"):
        s.show(4)


def test_cancel(make):
    s = make(lead_s=0.2)
    q = s.connect(console=False)
    drain(q)
    s.show(2, time.monotonic() + 0.5)
    s.cancel()  # not sent yet: the screens never hear of it
    assert drain(q, 0.1) == []
    s.show(2, time.monotonic() + 0.15)
    assert slides_of(drain(q, 0.05)) == [("slide", 2)]
    s.cancel()
    assert slides_of(drain(q, 0.2)) == [("cancel", None)] and s.slide == 1


def test_page_opened_mid_talk_gets_the_current_and_the_coming_slide(make):
    s = make(lead_s=1.0)
    s.show(2)
    s.show(3, time.monotonic() + 0.8)
    time.sleep(0.05)
    assert slides_of(drain(s.connect(console=False))) == [("slide", 2), ("slide", 3)]


# --- console ---


def test_status(make):
    s = make()
    console, screen = s.connect(console=True), s.connect(console=False)
    last = drain(console)[-1][1]
    assert last["screens"] == 1 and last["state"] == "ready" and last["started_at"] is None
    s.update(state="opening", line="Hi.")
    first = drain(console)[-1][1]
    assert first["line"] == "Hi." and first["started_at"] == first["slide_at"]
    s.update(state="slide")
    s.show(2)
    after = drain(console, 0.05)[-1][1]
    assert after["started_at"] == first["started_at"] and after["slide_at"] > first["slide_at"] and after["slide"] == 2
    s.update(state="done")
    ended = drain(console)[-1][1]["ended_at"]
    s.update(line="")
    assert ended and drain(console)[-1][1]["ended_at"] == ended
    s.disconnect(screen)
    assert drain(console)[-1][1]["screens"] == 0
    assert all(e != "status" for e, _ in drain(screen))
    with pytest.raises(ValueError, match="unknown state"):
        s.update(state="talking")


def test_buttons_are_queued_and_logged_as_touches(make, tmp_path):
    log = v.TalkLog(tmp_path / "run" / "talk.jsonl")
    s = make(log=log)
    assert post(s, "/console/command", {"command": "start"}) == 200
    assert post(s, "/shown", {"slide": 2, "at": 10.0, "shown_at": 10.012}) == 200
    assert s.commands.get(timeout=1) == "start" and s.touches == 1
    log.close()
    lines = [json.loads(x) for x in (tmp_path / "run" / "talk.jsonl").read_text().splitlines()]
    assert [{k: x for k, x in line.items() if k != "t"} for line in lines] == [
        {"event": "touch", "command": "start"}, {"event": "flip", "slide": 2, "late_ms": 12.0}]


def test_bad_posts(make):
    s = make()
    assert post(s, "/console/command", {"command": "dance"}) == 400
    assert post(s, "/console/command", {"command": ["start"]}) == 400
    assert post(s, "/console/command", ["start"]) == 400
    assert post(s, "/console/command", b"{") == 400
    assert post(s, "/console/command", {"command": "start"}, kind="text/plain") == 400  # what another website could send
    assert post(s, "/shown", {"slide": 1, "at": float("nan"), "shown_at": 1}) == 400
    assert post(s, "/shown", b" " * (v.MAX_BODY + 1)) == 400
    assert post(s, "/nothing", {}) == 404
    assert s.commands.empty() and s.touches == 0


def test_other_devices_need_the_key(make, monkeypatch):
    monkeypatch.setattr(v, "_is_loopback", lambda address: False)
    s = make()
    for path in ("/console", "/console/deck.json", "/console/events", "/console?key=wrong"):
        with pytest.raises(urllib.error.HTTPError) as e:
            get(s, path)
        assert e.value.code == 403
    assert post(s, "/console/command", {"command": "end"}) == 403 and s.commands.empty()
    assert get(s, f"/console?key={s.key}").status == 200
    assert post(s, f"/console/command?key={s.key}", {"command": "end"}) == 200
    assert get(s, "/").status == 200  # the slides themselves are public


# --- files and events over HTTP ---


def test_serves_pages_and_only_the_decks_files(make):
    s = make()
    assert b"<html" in get(s, "/").read() and b"<html" in get(s, "/console").read()
    r = get(s, "/slides/02.png")
    assert r.read() == b"png2" and r.headers["Content-Type"] == "image/png"
    assert "note 1" not in get(s, "/deck.json").read().decode()
    assert json.load(get(s, "/console/deck.json"))["slides"][0]["notes"] == "note 1"
    assert abs(json.load(get(s, "/time"))["t"] - time.monotonic()) < 0.5
    for path in ("/secret.txt", "/slides/../secret.txt", "/slides/%2e%2e/secret.txt", "/deck.py"):
        with pytest.raises(urllib.error.HTTPError) as e:
            get(s, path)
        assert e.value.code == 404


def test_event_stream_and_closed_page(make, monkeypatch):
    monkeypatch.setattr(v, "PING_S", 0.05)
    s = make()
    r = get(s, "/events")
    assert r.headers["Content-Type"] == "text/event-stream"
    lines = [r.readline().decode().strip() for _ in range(8)]
    assert lines[:4] == ["retry: 500", "", "event: hello", f'data: {{"id": "{s.id}"}}']
    assert lines[5:7] == ["event: slide", 'data: {"slide": 1, "at": 0}']
    assert s._status["screens"] == 1
    r.close()
    deadline = time.monotonic() + 2
    while s._status["screens"] and time.monotonic() < deadline:
        time.sleep(0.02)
    assert s._status["screens"] == 0


# --- by hand ---


def test_drive_by_hand(make):
    s = make()
    seen = []
    for command in ("pause", "start", "next", "next", "next", "back", "pause", "resume", "hand_up", "qa", "end"):
        v.drive_by_hand(s, command)
        time.sleep(0.03)
        seen.append((s.state, s.slide))
    assert seen == [("ready", 1), ("slide", 1), ("slide", 2), ("slide", 3), ("slide", 3), ("slide", 2), ("paused", 2),
                    ("slide", 2), ("aside", 2), ("qa", 2), ("done", 0)]
