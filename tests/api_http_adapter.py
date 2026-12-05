"""The test-only local HTTP adapter on the API layer (plan 3E): page tests run the pages in Chromium over it.

Never imported by the entry point and never packaged (static rule, tests/test_static_api.py): it lives under tests/.
It binds 127.0.0.1 on a port from TEST_PORTS only (owner 12/05 08:11), serves app/web, and passes
POST /api/call {action, params, request_id} to the same Dispatcher the desktop bridge uses (bounded pool, typed
errors). GET /api/events returns and clears the progress events queued since the last poll.
"""
import json
import mimetypes
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from modules.api.dispatcher import MAX_PAYLOAD_BYTES, Dispatcher
from modules.api.errors import BAD_REQUEST, PAYLOAD_TOO_LARGE, refusal

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "app" / "web"
TEST_PORTS = range(9200, 9220)


class _Server(ThreadingHTTPServer):
    """Holds its port alone. HTTPServer sets SO_REUSEADDR, which on Windows lets a second server bind a port that is
    already in use, so two test workers could share 9200 and answer each other's pages."""

    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class _Handler(BaseHTTPRequestHandler):
    server_version = "TestAdapter"

    def log_message(self, *_args):          # quiet: tests read results, not access logs
        pass

    def _send(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/api/call":
            self._send(404, refusal(BAD_REQUEST, action="(http adapter)"))
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_PAYLOAD_BYTES + 4096:
            self.rfile.read(length)
            self._send(200, refusal(PAYLOAD_TOO_LARGE, action="(http adapter)"))
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self._send(200, refusal(BAD_REQUEST, action="(http adapter)"))
            return
        future = self.server.dispatcher.submit(body.get("action"), body.get("params"), body.get("request_id"))
        self._send(200, future.result())

    def do_GET(self):
        if self.path == "/api/events":
            with self.server.events_lock:
                events, self.server.events[:] = list(self.server.events), []
            self._send(200, events)
            return
        relative = self.path.split("?", 1)[0].lstrip("/") or "index.html"
        target = (WEB_DIR / relative).resolve()
        if WEB_DIR.resolve() not in target.parents or not target.is_file():
            self._send(404, b"not found", "text/plain")
            return
        self._send(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] or "application/octet-stream")


class TestAdapter:
    """with TestAdapter(master_db_path) as adapter: ... adapter.url ..."""

    __test__ = False                         # not a pytest test class

    def __init__(self, master_db_path, registry=None, dispatcher=None):
        self.dispatcher = dispatcher or Dispatcher(master_db_path, registry)
        self.server = None
        self.thread = None

    def __enter__(self):
        last_error = None
        for port in TEST_PORTS:
            try:
                self.server = _Server(("127.0.0.1", port), _Handler)
                break
            except OSError as error:
                last_error = error
        else:
            raise RuntimeError("no free port in 9200-9219") from last_error
        self.server.daemon_threads = True
        self.server.dispatcher = self.dispatcher
        self.server.events, self.server.events_lock = [], threading.Lock()

        def sink(payload):
            with self.server.events_lock:
                self.server.events.append(payload)
        self.dispatcher.events.set_sink(sink)
        self.thread = threading.Thread(target=self.server.serve_forever, name="test-adapter", daemon=True)
        self.thread.start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.dispatcher.shutdown()
