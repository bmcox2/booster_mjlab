"""Slide viewer + operator console (presentation_plan.md P2): a small web server inside the talk process.

    uv run python -m speech.present.viewer deck/test           # flip through a deck by hand (no robot, no voice)
    uv run python -m speech.present.viewer deck/test --lan     # also reachable from a phone / another laptop

- Viewer `/`: full-screen slides for the projector. Everything is loaded up front, so a slide change is instant.
- Console `/console`: for the operator: current + next slide, the line being spoken, time against the plan, buttons.

The talk controller (P3b) uses SlideServer:
    server.show(3, at=t)        slide 3 at time.monotonic() == t, e.g. when a word plays (no `at` = now); 0 = black
    server.cancel()             forget slide changes that haven't happened yet (pause, barge-in)
    server.update(state="slide", line="Hi, I'm Talos.")     what the console shows
    server.commands.get()       the operator's button presses (COMMANDS)

How a flip lands on a word: the browser learns the offset between its clock and time.monotonic() here (GET /time), the
server sends each change `lead_s` early together with its exact time, and the browser waits for that moment. It then
reports when the slide was really on the screen, which goes to the log. Messages to the pages use Server-Sent Events:
one long HTTP response the server keeps adding to, and browsers reconnect to it by themselves.

Standard library only. Without --lan only this computer can connect; with it, the console needs the key in its link
(commands from this computer don't).
"""

import argparse
import hmac
import ipaddress
import json
import math
import mimetypes
import queue
import secrets
import socket
import threading
import time
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from speech.present.deck import Deck, DeckError, load_deck

STATIC = Path(__file__).parent / "static"
COMMANDS = ("start", "pause", "resume", "next", "back", "hand_up", "qa", "end")
STATES = ("ready", "opening", "slide", "closing_talk", "qa", "closing", "done", "paused", "aside")
PORT = 8770
LEAD_S = 0.2  # a slide change is sent this early (Wi-Fi delay + decoding the image)
PING_S = 2.0  # how soon a closed page is noticed
MAX_BODY = 4096


class TalkLog:
    """talk.jsonl: one JSON object per line, `t` = seconds since the log was opened."""

    def __init__(self, path: Path):
        self.t0 = time.monotonic()
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(path, "a", encoding="utf-8", buffering=1)  # line by line: complete after a crash too

    def __call__(self, event: str, **fields) -> None:
        with self._lock:
            if not self._file.closed:
                self._file.write(json.dumps({"t": round(time.monotonic() - self.t0, 3), "event": event, **fields}) + "\n")

    def close(self) -> None:
        with self._lock:
            self._file.close()


@dataclass
class _Flip:
    slide: int
    at: float
    sent: bool = False


class SlideServer:
    def __init__(self, deck: Deck, host: str = "127.0.0.1", port: int = PORT, lead_s: float = LEAD_S, log=None):
        self.deck, self.host, self.lead_s = deck, host, lead_s
        self.log = log or (lambda event, **fields: None)
        self.key = secrets.token_urlsafe(6)
        self.id = secrets.token_hex(4)  # a page that reconnects to a restarted server reloads itself
        self.commands: queue.Queue[str] = queue.Queue()
        self.touches = 0  # button presses (exit criterion E1: 0)
        self.slide = 1
        self._status = {"state": "ready", "line": "", "started_at": None, "ended_at": None,
                        "slide": 1, "slide_at": time.monotonic(), "screens": 0}
        self._flips: list[_Flip] = []
        self._clients: dict[queue.Queue, bool] = {}  # message queue -> is it a console
        self._cond = threading.Condition()  # guards everything above
        self._closed = False
        self.files = {f"/{f}": deck.path(f) for s in deck.slides for f in (s.image, s.video) if f}
        self._http = ThreadingHTTPServer((host, port), _handler(self))
        self._http.daemon_threads = True
        self.port = self._http.server_address[1]
        self._threads = [threading.Thread(target=self._http.serve_forever, daemon=True),
                         threading.Thread(target=self._flip_loop, daemon=True)]
        for t in self._threads:
            t.start()

    # --- for the talk controller ---

    def show(self, slide: int, at: float | None = None) -> None:
        """Show a slide (0 = black) at time.monotonic() == `at`, or now."""
        if not 0 <= slide <= len(self.deck.slides):
            raise ValueError(f"no slide {slide} (the deck has {len(self.deck.slides)})")
        with self._cond:
            self._flips.append(_Flip(slide, time.monotonic() if at is None else at))
            self._flips.sort(key=lambda f: f.at)
            self._advance()  # "now" has happened when this returns, so two quick Nexts count twice
            self._cond.notify_all()

    def cancel(self) -> None:
        """Drop the slide changes that are still ahead."""
        with self._cond:
            self._advance()  # one that is due by now has happened
            if any(f.sent for f in self._flips):
                self._broadcast("cancel", {})
            self._flips.clear()

    def update(self, state: str | None = None, line: str | None = None) -> None:
        """Tell the console what is going on. The talk's clock starts with the first state after "ready"."""
        if state is not None and state not in STATES:
            raise ValueError(f"unknown state '{state}' (known: {', '.join(STATES)})")
        with self._cond:
            s, now = self._status, time.monotonic()
            if line is not None:
                s["line"] = line
            if state is not None:
                s["state"] = state
                if state == "ready":
                    s.update(started_at=None, ended_at=None)
                elif s["started_at"] is None:
                    s.update(started_at=now, slide_at=now)  # slide 1 was up before the talk began
                s["ended_at"] = (s["ended_at"] or now) if state == "done" else None
            self._send_status()

    @property
    def state(self) -> str:
        return self._status["state"]

    def close(self) -> None:
        with self._cond:
            if self._closed:
                return
            self._closed = True
            for q in self._clients:
                q.put(None)
            self._cond.notify_all()
        self._http.shutdown()
        self._http.server_close()

    def urls(self) -> dict[str, str]:
        """Links to open: here, and from other devices when the server listens on the network."""
        out = {"viewer": f"http://127.0.0.1:{self.port}/", "console": f"http://127.0.0.1:{self.port}/console"}
        if self.host not in ("127.0.0.1", "localhost"):
            base = f"http://{lan_address() if self.host == '0.0.0.0' else self.host}:{self.port}"
            out |= {"viewer (network)": f"{base}/", "console (network)": f"{base}/console?key={self.key}"}
        return out

    # --- inside (call with the lock held) ---

    def _broadcast(self, event: str, data: dict, consoles_only: bool = False) -> None:
        for q, is_console in self._clients.items():
            if is_console or not consoles_only:
                q.put((event, data))

    def _send_status(self) -> None:
        self._broadcast("status", dict(self._status), consoles_only=True)

    def _advance(self) -> float | None:
        """Send and carry out the slide changes that are due -> when to look again."""
        now = time.monotonic()
        for f in self._flips:
            if not f.sent and f.at - self.lead_s <= now:
                f.sent = True
                self._broadcast("slide", {"slide": f.slide, "at": f.at})
        while self._flips and self._flips[0].at <= now:
            f = self._flips.pop(0)
            self.slide = f.slide
            self._status.update(slide=f.slide, slide_at=f.at)
            self._send_status()
        return min((f.at if f.sent else f.at - self.lead_s for f in self._flips), default=None)

    def _flip_loop(self) -> None:
        with self._cond:
            while not self._closed:
                wake = self._advance()
                self._cond.wait(None if wake is None else max(0.0, wake - time.monotonic()))

    # --- for the web pages ---

    def connect(self, console: bool) -> queue.Queue:
        q: queue.Queue = queue.Queue()
        with self._cond:
            self._advance()
            q.put(("hello", {"id": self.id}))
            q.put(("slide", {"slide": self.slide, "at": 0}))
            for f in self._flips:
                if f.sent:
                    q.put(("slide", {"slide": f.slide, "at": f.at}))
            self._clients[q] = console
            self._count_screens()
            if self._closed:
                q.put(None)
        return q

    def disconnect(self, q: queue.Queue) -> None:
        with self._cond:
            self._clients.pop(q, None)
            self._count_screens()

    def _count_screens(self) -> None:
        self._status["screens"] = sum(not console for console in self._clients.values())
        self._send_status()

    def command(self, name: str) -> None:
        with self._cond:
            self.touches += 1
        self.log("touch", command=name)
        self.commands.put(name)

    def shown(self, slide: int, at: float, shown_at: float) -> None:
        """A viewer reports when a timed slide change was really on its screen."""
        self.log("flip", slide=slide, late_ms=round((shown_at - at) * 1000, 1))


def _is_loopback(address: str) -> bool:
    return ipaddress.ip_address(address.partition("%")[0]).is_loopback


def lan_address() -> str:
    """This computer's address on the network (connecting a UDP socket sends nothing)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def _handler(server: SlideServer) -> type[BaseHTTPRequestHandler]:
    slides = [asdict(s) for s in server.deck.slides]
    public = {"title": server.deck.title, "slides": [{k: s[k] for k in ("n", "image", "video")} for s in slides]}
    full = {"title": server.deck.title, "budget_s": server.deck.budget_s, "slides": slides}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: dict, code: int = 200) -> None:
            self._send(code, json.dumps(data).encode(), "application/json")

        def _allowed(self, query: dict) -> bool:
            """The console is for this computer, or for whoever has the link with the key."""
            if _is_loopback(self.client_address[0]):
                return True
            return hmac.compare_digest(query.get("key", [""])[0].encode(), server.key.encode())

        def do_GET(self):  # noqa: N802
            url = urlsplit(self.path)
            path, query = url.path, parse_qs(url.query)
            if path.startswith("/console") and not self._allowed(query):
                self._send(403, b"Open the console with the link printed in the terminal (it has a key).", "text/plain")
            elif path in ("/", "/console"):
                page = STATIC / ("viewer.html" if path == "/" else "console.html")
                self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            elif path == "/time":
                self._json({"t": time.monotonic()})
            elif path in ("/deck.json", "/console/deck.json"):
                self._json(public if path == "/deck.json" else full)
            elif path in ("/events", "/console/events"):
                self._events(console=path != "/events")
            elif path in server.files and server.files[path].is_file():  # only files the deck lists
                self._send(200, server.files[path].read_bytes(), mimetypes.guess_type(path)[0] or "image/webp")
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):  # noqa: N802
            url = urlsplit(self.path)
            try:
                length = int(self.headers.get("Content-Length", 0))
                # Another website open in this browser can't send this type here without asking first
                if self.headers.get_content_type() != "application/json" or not 0 <= length <= MAX_BODY:
                    raise ValueError("expected a small JSON body")
                body = json.loads(self.rfile.read(length))
                if url.path == "/console/command":
                    if not self._allowed(parse_qs(url.query)):
                        return self._json({"error": "wrong key"}, 403)
                    if body["command"] not in COMMANDS:
                        raise ValueError("unknown command")
                    server.command(body["command"])
                elif url.path == "/shown":
                    slide, at, shown_at = int(body["slide"]), float(body["at"]), float(body["shown_at"])
                    if not (math.isfinite(at) and math.isfinite(shown_at)):
                        raise ValueError("bad time")
                    server.shown(slide, at, shown_at)
                else:
                    return self._json({"error": "not found"}, 404)
            except (ValueError, KeyError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            self._json({"ok": True})

        def _events(self, console: bool) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            messages = server.connect(console)
            try:
                self.wfile.write(b"retry: 500\n\n")  # ms until the browser reconnects
                while True:
                    try:
                        item = messages.get(timeout=PING_S)
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")  # fails when the page is gone
                        continue
                    if item is None:
                        return
                    self.wfile.write(f"event: {item[0]}\ndata: {json.dumps(item[1])}\n\n".encode())
            except OSError:
                pass
            finally:
                server.disconnect(messages)

        def handle(self):
            try:
                super().handle()
            except ConnectionError:  # the page was closed in the middle of a download
                pass

        def log_message(self, *args):
            pass

    return Handler


def drive_by_hand(server: SlideServer, command: str) -> None:
    """The console's buttons without a talk controller: flip the slides, run the clock."""
    if command in ("next", "back"):
        server.show(min(max(server.slide + (1 if command == "next" else -1), 1), len(server.deck.slides)))
    elif command == "start":
        server.show(1)
        server.update(state="slide")
    elif command == "end":
        server.show(0)
        server.update(state="done")
    elif server.state not in ("ready", "done"):
        server.update(state={"pause": "paused", "resume": "slide", "hand_up": "aside", "qa": "qa"}[command])


def main() -> None:
    parser = argparse.ArgumentParser(description="Show a built deck and flip through it from the console.")
    parser.add_argument("deck", type=Path, help="deck folder (built with speech.present.deck)")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--lan", action="store_true", help="let other devices on the network connect (phone console)")
    parser.add_argument("--log", type=Path, help="write button presses and slide timing to this .jsonl file")
    args = parser.parse_args()
    log = TalkLog(args.log) if args.log else None
    try:
        server = SlideServer(load_deck(args.deck), "0.0.0.0" if args.lan else "127.0.0.1", args.port, log=log)
    except DeckError as e:
        raise SystemExit(str(e)) from None
    except OSError as e:
        raise SystemExit(f"can't use port {args.port} ({e.strerror}): is another viewer running? Try --port") from None
    print(f"{server.deck.title}: {len(server.deck.slides)} slides")
    for name, url in server.urls().items():
        print(f"  {name + ':':<19} {url}")
    print("F or a click = full screen in the viewer. Ctrl-C stops.")
    try:
        while True:
            command = server.commands.get()
            print(f"  [{command}]")
            drive_by_hand(server, command)
    except KeyboardInterrupt:
        print()
    finally:
        server.close()
        if log:
            log.close()


if __name__ == "__main__":
    main()
