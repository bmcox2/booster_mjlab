"""The body's style for a talk (presentation_plan.md C2): what is sent to `gesture live`, and when."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from speech.config import load_config
from speech.gesture import GestureClient
from speech.present.run import body_style


def test_body_style_comes_from_the_card_and_the_room():
    style = body_style(load_config())
    assert style["name"] == "presenter" and 1.0 < style["arm_gain"] <= 1.3
    assert len(style["stage"]["screen"]) == 3 and style["stage"]["mark"] in style["stage"]["marks"]
    json.dumps(style)
    assert body_style({}) == {"name": "presenter", "stage": {}}


def test_style_is_sent_in_order_and_before_quitting():
    got = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._ok({"ok": True, "live": True})

        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self._ok({"ok": True})

        def _ok(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        g = GestureClient({"enabled": True, "url": f"http://127.0.0.1:{server.server_port}"})
        g.style({"name": "presenter"})
        g.live_event("end", {"played": []})
        g.style({"name": "conversation"}, wait_s=5.0)
        assert [p for p, _ in got] == ["/style", "/end", "/style"] and got[-1][1] == {"name": "conversation"}
    finally:
        server.shutdown()
    GestureClient({"enabled": False}).style({"name": "presenter"}, wait_s=5.0)  # no service: nothing to wait for
