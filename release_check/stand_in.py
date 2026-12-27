"""Answers like the crash service of Blazium Games, on this computer only.

It keeps what it receives. The answer has the fields of the real one: the engine
takes the upload addresses from it.

It speaks HTTPS and reads files late and in small steps, as a server far away does.
Without both, a fault of the engine up to 0.9.142 stays hidden: it lost every dump
over 64 KB (blazium-games/games_internal#994)."""

import http.server
import json
import pathlib
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid

PORT = 8377


def certificate(folder):
    """A new certificate for "localhost". Only the small game trusts it."""
    openssl = shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
    cert, key = pathlib.Path(folder, "stand_in.crt"), pathlib.Path(folder, "stand_in.key")
    config = pathlib.Path(folder, "stand_in.cnf")
    config.write_text("[req]\nprompt=no\ndistinguished_name=name\nx509_extensions=more\n[name]\nCN=localhost\n"
                      "[more]\nsubjectAltName=DNS:localhost\nbasicConstraints=critical,CA:true\n")
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-config", str(config),
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    return cert, key


class StandIn:
    def __init__(self, cert, key):
        self.reports, self.files, self.other, self.errors = [], {}, [], []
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
                if self.path == "/api/v1/public/errors":
                    stand_in.errors.append({"headers": dict(self.headers), "batch": json.loads(body)})
                    return self._answer(202, {"ok": True, "accepted": 1})
                if self.path != "/api/v1/public/crashes":
                    stand_in.other.append("POST " + self.path)
                    return self._answer(404, {"error": {"code": 4040}})
                report = json.loads(body)
                uid = uuid.uuid4().hex
                stand_in.reports.append({"uid": uid, "headers": dict(self.headers), "report": report})
                uploads = {kind: {"url": f"https://localhost:{PORT}/upload/{uid}/{kind}", "method": "PUT"}
                           for kind in ("dump", "log") if report.get("has_" + kind)}
                self._answer(201, {"ok": True, "id": uid, "build_id": report.get("build_id"), "origin": "player",
                                   "uploads": uploads, "support_code": "ABCD-1234"})

            def do_PUT(self):
                left, parts = int(self.headers.get("Content-Length") or 0), []
                time.sleep(0.5)
                while left > 0:
                    time.sleep(0.02)
                    part = self.rfile.read(min(left, 16384))
                    if not part:
                        break
                    parts.append(part)
                    left -= len(part)
                body = b"".join(parts)
                stand_in.files[self.path.removeprefix("/upload/")] = body
                self._answer(200, {"ok": True})

            def do_GET(self):
                stand_in.other.append("GET " + self.path)
                self._answer(404, {"error": {"code": 4040}})

            def log_message(self, *args):
                pass

        class Server(http.server.ThreadingHTTPServer):
            # On Windows "localhost" is the IPv6 address first.
            address_family, _, _, _, address = socket.getaddrinfo("localhost", PORT, type=socket.SOCK_STREAM)[0]

            def server_bind(self):
                # Small buffers and packets, or a dump fits into the memory of the network at once.
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
                if sys.platform == "linux":
                    self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 536)
                super().server_bind()

        self.server = Server(Server.address, Handler)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        # The handshake belongs to the thread of the connection, not to the one that accepts.
        self.server.socket = tls.wrap_socket(self.server.socket, server_side=True, do_handshake_on_connect=False)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
