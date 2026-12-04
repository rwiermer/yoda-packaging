#!/usr/bin/env python3
"""A minimal DataCite REST API for the VM test: accepts drafts and updates, logs each call."""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class H(BaseHTTPRequestHandler):
    def _answer(self, code, body=None):
        n = int(self.headers.get("Content-Length") or 0)
        if n:
            self.rfile.read(n)
        print(f"{self.command} {self.path}", flush=True)
        data = json.dumps(body or {"data": {}}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/vnd.api+json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._answer(200 if self.path.startswith(("/dois/", "/clients/", "/heartbeat")) else 404)

    def do_POST(self):
        self._answer(201 if self.path == "/dois" else 404)

    def do_PUT(self):
        self._answer(200 if self.path.startswith("/dois/") else 404)

    def log_message(self, *a):
        pass


HTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8099), H).serve_forever()
