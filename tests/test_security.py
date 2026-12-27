"""Local API request-boundary hardening tests."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import server  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SecurityBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.orig_data_dir = db.DATA_DIR
        self.orig_db_path = db.DB_PATH
        self.orig_server_db = server.DB_PATH
        self.orig_port = server.PORT
        self.orig_quit = server.QUIT_HANDLER
        self.temp_dir = tempfile.mkdtemp(prefix="timearc-sec-")
        db.DATA_DIR = self.temp_dir
        db.DB_PATH = os.path.join(self.temp_dir, "usage.db")
        server.DB_PATH = db.DB_PATH
        db.init_db()
        self.port = _free_port()
        server.PORT = self.port
        self.quits = []
        server.QUIT_HANDLER = lambda: self.quits.append(1)
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", self.port), server.Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        server.QUIT_HANDLER = self.orig_quit
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        server.PORT = self.orig_port
        server.DB_PATH = self.orig_server_db
        db.DATA_DIR = self.orig_data_dir
        db.DB_PATH = self.orig_db_path
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, hdrs, raw
        finally:
            conn.close()

    def _json_request(self, method, path, body=None, headers=None):
        status, _, raw = self._request(method, path, body=body, headers=headers)
        return status, json.loads(raw.decode("utf-8"))

    def test_forged_host_rejected_on_get_and_post(self):
        for host in ("evil.example", f"localhost.evil.com:{self.port}",
                     f"127.0.0.1:{self.port + 1}"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("GET", "/api/health", headers={"Host": host})
            r = c.getresponse()
            body = json.loads(r.read())
            c.close()
            self.assertEqual((r.status, body["error"]), (403, "Forbidden host"), host)
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("POST", "/api/quit", body=b"{}",
                      headers={"Host": host, "Content-Type": "application/json"})
            r = c.getresponse()
            body = json.loads(r.read())
            c.close()
            self.assertEqual((r.status, body["error"]), (403, "Forbidden host"), host)
        self.assertEqual(self.quits, [])
        # static route too
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/", headers={"Host": "evil.example"})
        self.assertEqual(c.getresponse().status, 403)
        c.close()
        # valid hosts still work
        for host in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("GET", "/api/health", headers={"Host": host})
            self.assertEqual(c.getresponse().status, 200, host)
            c.close()

    def test_cross_site_origin_rejected(self):
        for origin in ("http://evil.example", "null", f"https://127.0.0.1:{self.port}",
                       f"http://127.0.0.1:{self.port + 1}"):
            status, body = self._json_request(
                "POST", "/api/quit", body=b"{}",
                headers={"Content-Type": "application/json", "Origin": origin})
            self.assertEqual((status, body["error"]), (403, "Forbidden origin"), origin)
        self.assertEqual(self.quits, [])
        # A valid same-machine origin works, including for GET.
        status, body = self._json_request(
            "POST", "/api/quit", body=b"{}",
            headers={"Host": f"localhost:{self.port}",
                     "Content-Type": "application/json",
                     "Origin": f"http://localhost:{self.port}"})
        self.assertEqual((status, body.get("ok")), (200, True))
        self.assertEqual(len(self.quits), 1)
        status, _ = self._json_request(
            "GET", "/api/health", headers={"Origin": f"http://evil.example"})
        self.assertEqual(status, 403)

    def test_rejected_post_reads_body_before_responding(self):
        # A body left unread on a rejected POST made Windows reset the
        # connection, so the client sometimes saw a network error instead of
        # the 403 JSON the server sent. The server must consume the body
        # (bounded) before answering.
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            body = b'{"pad":"' + b"a" * 4000 + b'"}'
            head = (
                f"POST /api/quit HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Origin: http://evil.example\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n\r\n"
            ).encode("ascii")
            sock.sendall(head + body[:16])
            sock.settimeout(0.4)
            with self.assertRaises(socket.timeout):
                sock.recv(4096)
            sock.settimeout(10)
            sock.sendall(body[16:])
            resp = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                resp += chunk
        finally:
            sock.close()
        first_line, _, rest = resp.partition(b"\r\n")
        self.assertIn(b"403", first_line)
        self.assertIn(b"Forbidden origin", rest)
        self.assertEqual(self.quits, [])

    def test_post_requires_json_content_type(self):
        for headers in ({"Content-Type": "text/plain"},
                        {"Content-Type": "application/x-www-form-urlencoded"},
                        {"Content-Length": "2"}):
            status, body = self._json_request("POST", "/api/quit", body=b"{}",
                                              headers=headers)
            self.assertEqual(status, 415, headers)
            self.assertIn("application/json", body["error"])
        self.assertEqual(self.quits, [])
        status, body = self._json_request(
            "POST", "/api/quit", body=b"{}",
            headers={"Content-Type": "application/json; charset=utf-8"})
        self.assertEqual((status, body.get("ok")), (200, True))
        self.assertEqual(len(self.quits), 1)
        # Empty POST with a JSON content type is validation, never a 500.
        status, body = self._json_request(
            "POST", "/api/settings", body=None,
            headers={"Content-Type": "application/json"})
        self.assertEqual((status, body["error"]), (400, "No settings provided"))
        status, body = self._json_request(
            "POST", "/api/settings", body=b"{}",
            headers={"Content-Type": "application/json"})
        self.assertEqual((status, body["error"]), (400, "No settings provided"))

    def test_oversized_body_rejected(self):
        payload = json.dumps({"profile_name": "a" * 65537}).encode("utf-8")
        self.assertGreater(len(payload), 65536)
        status, body = self._json_request(
            "POST", "/api/settings", body=payload,
            headers={"Content-Type": "application/json"})
        self.assertEqual(status, 413, body)
        self.assertFalse(body["ok"])
        self.assertEqual(db.get_setting("profile_name"), "Local user")

    def test_no_host_header_rejected(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as sock:
            sock.sendall(b"GET /api/health HTTP/1.0\r\n\r\n")
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        first_line = b"".join(chunks).split(b"\r\n", 1)[0]
        self.assertIn(b"403", first_line, first_line)

    def test_api_responses_have_security_headers(self):
        status, headers, _ = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertNotIn("access-control-allow-origin", headers)


if __name__ == "__main__":
    unittest.main()
