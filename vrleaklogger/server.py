"""Local dashboard server. Bound to 127.0.0.1 only."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import report

LIVE_POINTS = 2000


def serve(store, port=8777, live=True):
    cache = {"t": 0.0, "value": None}
    lock = threading.Lock()

    def analysis():
        with lock:
            if cache["value"] is None or time.time() - cache["t"] > (20 if live else 1e9):
                cache["value"] = report.run_analysis(store)
                cache["t"] = time.time()
            return cache["value"]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body, ctype, extra=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            # Only answer requests addressed to this machine (blocks DNS-rebinding pages).
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost"):
                self.send_error(403)
                return
            url = urlparse(self.path)
            try:
                if url.path == "/":
                    self._send(report.page(), "text/html; charset=utf-8")
                elif url.path == "/api/data":
                    since = parse_qs(url.query).get("since")
                    if since:
                        data = store.export(since=float(since[0]))
                    else:
                        data = store.export(max_points=LIVE_POINTS)
                    data["live"] = live
                    self._send(json.dumps(data, separators=(",", ":")), "application/json")
                elif url.path == "/api/analysis":
                    self._send(json.dumps(analysis(), separators=(",", ":")), "application/json")
                elif url.path == "/api/report":
                    name = "vr-leak-report-%s.html" % time.strftime("%Y%m%d-%H%M%S")
                    self._send(report.build(store), "text/html; charset=utf-8",
                               {"Content-Disposition": 'attachment; filename="%s"' % name})
                else:
                    self.send_error(404)
            except (BrokenPipeError, ConnectionError):
                pass

    last = None
    for p in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            break
        except OSError as e:
            last = e
    else:
        raise last
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, "http://127.0.0.1:%d/" % httpd.server_address[1]
