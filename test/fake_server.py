"""시험용 GadgetBase server와 Supervisor. 실제 값은 하나도 없다."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "test-token"


def gadget(id, name, link="open", state="running", app=("keypad", "1.4.1")):
    app = app and {"name": app[0], "version": app[1]}
    return {"id": id, "name": name, "model": "test-board", "bootstrapper": "1.1.0", "link": link,
            "heard": 1798316591, "app": app, "reported": {"state": state, "app": app}, "restartWaits": False}


class FakeServer:
    def __init__(self, port=0, mqtt=None):
        self.gadgets = [gadget("a0b1c2d3e4f5", "desk"),
                        gadget("0011223344", None, link="none", state=None, app=None)]
        self.restarts = []
        self.token = TOKEN
        self.broken = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def allowed(self):
                if fake.broken:
                    self.answer(502, {})
                elif self.headers["Authorization"] != f"Bearer {fake.token}":
                    self.answer(401, {"error": "unknown token"})
                else:
                    return True

            def do_GET(self):
                if self.path == "/services/mqtt":
                    self.answer(200, {"result": "ok", "data": mqtt})
                elif self.allowed():
                    self.answer(200, {"devices": fake.gadgets})

            def do_POST(self):
                if not self.allowed():
                    return
                match = re.fullmatch(r"/gb/ha/devices/([^/]+)/restart", self.path)
                found = [g for g in fake.gadgets if match and g["id"] == match[1]]
                if not found:
                    return self.answer(404, {"error": "no such gadget"})
                fake.restarts.append(match[1])
                found[0]["restartWaits"] = True
                self.answer(200, found[0])

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
