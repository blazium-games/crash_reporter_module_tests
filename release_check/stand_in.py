"""Answers like the crash service of Blazium Games, on this computer only.

It keeps what it receives. The answer has the fields of the real one: the engine
takes the upload addresses from it."""

import http.server
import json
import threading
import uuid

PORT = 8377


class StandIn:
    def __init__(self):
        self.reports, self.files, self.other = [], {}, []
        stand_in = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _answer(self, status, value):
                data = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = self._body()
                if self.path != "/api/v1/public/crashes":
                    stand_in.other.append("POST " + self.path)
                    return self._answer(404, {"error": {"code": 4040}})
                report = json.loads(body)
                uid = uuid.uuid4().hex
                stand_in.reports.append({"uid": uid, "headers": dict(self.headers), "report": report})
                uploads = {kind: {"url": f"http://127.0.0.1:{PORT}/upload/{uid}/{kind}", "method": "PUT"}
                           for kind in ("dump", "log") if report.get("has_" + kind)}
                self._answer(201, {"ok": True, "id": uid, "build_id": report.get("build_id"), "origin": "player",
                                   "uploads": uploads, "support_code": "ABCD-1234"})

            def do_PUT(self):
                body = self._body()
                stand_in.files[self.path.removeprefix("/upload/")] = body
                self._answer(200, {"ok": True})

            def do_GET(self):
                stand_in.other.append("GET " + self.path)
                self._answer(404, {"error": {"code": 4040}})

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
