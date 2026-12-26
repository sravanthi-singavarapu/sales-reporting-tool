"""Security and functional tests for the localhost web dashboard."""

from __future__ import annotations

import base64
import http.client
import json
import sys
import threading
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from sales_reporter.web import create_server


class TestSecureWeb(unittest.TestCase):
    def setUp(self) -> None:
        self.server, self.state, self.password = create_server(
            host="127.0.0.1",
            port=0,  # OS-assigned ephemeral port
            username="admin",
            password="TestStrongPassword!99",
        )
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.state.cleanup()

    def _req(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req_headers = dict(headers or {})
        if data is not None:
            req_headers.setdefault("Content-Type", "application/json")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=data, headers=req_headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, dict(resp.getheaders()), raw
        finally:
            conn.close()

    def _login(self) -> tuple[str, str]:
        status, headers, raw = self._req(
            "/api/login",
            method="POST",
            body={"username": "admin", "password": self.password},
        )
        self.assertEqual(status, 200)
        set_cookie = headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        cookie_pair = set_cookie.split(";", 1)[0]
        csrf = json.loads(raw.decode("utf-8"))["csrf_token"]
        return cookie_pair, csrf

    def test_security_headers_and_unauthenticated_blocked(self) -> None:
        status, headers, _ = self._req("/")
        self.assertEqual(status, 200)
        self.assertIn("Content-Security-Policy", headers)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")

        status, _, _ = self._req("/api/report")
        self.assertEqual(status, 401)
        status, _, _ = self._req("/api/files/cleaned_orders.csv")
        self.assertEqual(status, 401)

    def test_login_csrf_upload_download_and_traversal_protection(self) -> None:
        cookie, csrf = self._login()

        # CSRF required on state-changing POST
        status, _, _ = self._req("/api/run-sample", method="POST", body={}, headers={"Cookie": cookie})
        self.assertEqual(status, 403)

        # Bad filename / path traversal rejected
        status, _, _ = self._req("/api/files/../README.md", headers={"Cookie": cookie})
        self.assertEqual(status, 403)

        status, _, _ = self._req(
            "/api/upload-and-run",
            method="POST",
            headers={"Cookie": cookie, "X-CSRF-Token": csrf},
            body={"files": [{"name": "evil.exe", "content_b64": base64.b64encode(b"bad").decode()}]},
        )
        self.assertEqual(status, 400)

        # Valid CSV upload works and reconciles
        csv_text = (
            "order_id,order_date,product,category,quantity,unit_price,discount,order_status\n"
            "W1,2026-10-01,Laptop Stand,Accessories,2,40.00,10.00,Completed\n"
            "W2,2026-10-02,Mouse Pad,Accessories,1,15.00,0.00,Cancelled\n"
        )
        status, _, raw = self._req(
            "/api/upload-and-run",
            method="POST",
            headers={"Cookie": cookie, "X-CSRF-Token": csrf},
            body={
                "files": [
                    {
                        "name": "web_test.csv",
                        "content_b64": base64.b64encode(csv_text.encode("utf-8")).decode("ascii"),
                    }
                ]
            },
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertEqual(payload["overall"]["net_sales"], "70.00")
        self.assertEqual(payload["overall"]["cancelled_orders"], "1")
        self.assertEqual(payload["overall"]["reconciled"], "yes")

        # Allowed download works with attachment & nosniff
        status, headers, file_bytes = self._req(
            "/api/files/cleaned_orders.csv",
            headers={"Cookie": cookie},
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("attachment;", headers.get("Content-Disposition", ""))
        self.assertIn(b"Laptop Stand", file_bytes)

        # Logout revokes session
        status, _, _ = self._req("/api/logout", method="POST", headers={"Cookie": cookie, "X-CSRF-Token": csrf})
        self.assertEqual(status, 200)
        status, _, _ = self._req("/api/report", headers={"Cookie": cookie})
        self.assertEqual(status, 401)

    def test_login_rate_limiting(self) -> None:
        for _ in range(5):
            status, _, _ = self._req(
                "/api/login",
                method="POST",
                body={"username": "admin", "password": "wrong"},
            )
            self.assertEqual(status, 401)

        status, _, raw = self._req(
            "/api/login",
            method="POST",
            body={"username": "admin", "password": self.password},
        )
        self.assertEqual(status, 429)
        self.assertIn("Too many failed attempts", json.loads(raw.decode("utf-8"))["error"])


if __name__ == "__main__":
    unittest.main()
