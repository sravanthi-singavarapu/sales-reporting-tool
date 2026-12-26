"""Secure localhost web dashboard for the Sales Data Analysis & Reporting Tool.

Built exclusively on the Python standard library with defense-in-depth defaults:
- Binds to 127.0.0.1 (localhost) by default.
- PBKDF2/scrypt password hashing (never stores plaintext passwords).
- CSPRNG session cookies with HttpOnly + SameSite=Strict.
- Per-session CSRF token validation using constant-time comparison.
- Login rate limiting (per-IP lockout after repeated failures).
- Strict HTTP security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy).
- Strict filename allowlist & size caps on CSV uploads and report downloads.
- Zero-trust isolation: uploads run inside dedicated workspace subfolders, never modifying data/raw.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .pipeline import run_pipeline

STATIC_DIR = Path(__file__).resolve().parent / "web_static"
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

MAX_REQUEST_BYTES = 12 * 1024 * 1024  # 12 MB total request cap
MAX_FILE_BYTES = 5 * 1024 * 1024      # 5 MB per CSV file
MAX_UPLOAD_FILES = 20

SESSION_TTL_SECONDS = 8 * 60 * 60     # 8 hours
RATE_LIMIT_MAX_FAILURES = 5
RATE_LIMIT_WINDOW_SECONDS = 300       # 5 minutes
RATE_LIMIT_LOCKOUT_SECONDS = 120      # 2 minutes

SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$")

DOWNLOAD_ALLOWLIST: dict[str, str] = {
    "cleaned_orders.csv": "text/csv; charset=utf-8",
    "error_report.csv": "text/csv; charset=utf-8",
    "duplicate_report.csv": "text/csv; charset=utf-8",
    "summary_overall.csv": "text/csv; charset=utf-8",
    "summary_by_day.csv": "text/csv; charset=utf-8",
    "summary_by_month.csv": "text/csv; charset=utf-8",
    "summary_by_product.csv": "text/csv; charset=utf-8",
    "summary_by_category.csv": "text/csv; charset=utf-8",
    "top_5_products.csv": "text/csv; charset=utf-8",
    "management_report.csv": "text/csv; charset=utf-8",
    "management_report.xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pandas_comparison.csv": "text/csv; charset=utf-8",
    "chart_monthly_sales.png": "image/png",
    "chart_category_contribution.png": "image/png",
    "pipeline.log": "text/plain; charset=utf-8",
}

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


def _hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )


def _read_csv_rows(path: Path, limit: int = 500) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows: list[dict[str, str]] = []
        for idx, row in enumerate(reader):
            if idx >= limit:
                break
            rows.append({str(k): ("" if v is None else str(v)) for k, v in row.items() if k is not None})
        return rows


def _sanitize_csv_filename(raw_name: str) -> str:
    base = Path(raw_name).name.strip()
    if not base.lower().endswith(".csv"):
        raise ValueError(f"Only .csv files are allowed: '{base}'")
    if not SAFE_FILENAME_RE.match(base):
        raise ValueError(f"Unsafe filename rejected: '{base}'")
    return base


@dataclass
class Session:
    token: str
    username: str
    csrf_token: str
    created_at: float
    expires_at: float
    last_output_dir: Path | None = None
    last_source_label: str = "Sample data (data/raw)"


@dataclass
class AuthState:
    username: str
    password_salt: bytes
    password_hash: bytes
    default_output_dir: Path
    sample_raw_dir: Path
    sessions: dict[str, Session] = field(default_factory=dict)
    failures: dict[str, list[float]] = field(default_factory=dict)
    lockouts: dict[str, float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    temp_dirs: list[Path] = field(default_factory=list)

    def verify_password(self, username: str, password: str) -> bool:
        user_ok = hmac.compare_digest(username, self.username)
        candidate = _hash_password(password, self.password_salt)
        pass_ok = hmac.compare_digest(candidate, self.password_hash)
        return user_ok and pass_ok

    def is_rate_limited(self, ip: str) -> int:
        """Return remaining lockout seconds (0 if allowed)."""
        now = time.monotonic()
        with self.lock:
            until = self.lockouts.get(ip, 0.0)
            if until > now:
                return int(until - now) + 1
            if ip in self.lockouts:
                del self.lockouts[ip]
            return 0

    def record_failure(self, ip: str) -> None:
        now = time.monotonic()
        with self.lock:
            recent = [t for t in self.failures.get(ip, []) if now - t < RATE_LIMIT_WINDOW_SECONDS]
            recent.append(now)
            self.failures[ip] = recent
            if len(recent) >= RATE_LIMIT_MAX_FAILURES:
                self.lockouts[ip] = now + RATE_LIMIT_LOCKOUT_SECONDS
                self.failures[ip] = []

    def clear_failures(self, ip: str) -> None:
        with self.lock:
            self.failures.pop(ip, None)
            self.lockouts.pop(ip, None)

    def create_session(self, username: str) -> Session:
        now = time.time()
        session = Session(
            token=secrets.token_urlsafe(32),
            username=username,
            csrf_token=secrets.token_urlsafe(32),
            created_at=now,
            expires_at=now + SESSION_TTL_SECONDS,
            last_output_dir=self.default_output_dir if self.default_output_dir.is_dir() else None,
        )
        with self.lock:
            self.sessions[session.token] = session
        return session

    def get_session(self, token: str | None) -> Session | None:
        if not token:
            return None
        with self.lock:
            session = self.sessions.get(token)
            if session is None:
                return None
            if session.expires_at < time.time():
                self.sessions.pop(token, None)
                return None
            return session

    def revoke_session(self, token: str | None) -> None:
        if not token:
            return
        with self.lock:
            self.sessions.pop(token, None)

    def cleanup(self) -> None:
        with self.lock:
            dirs = list(self.temp_dirs)
            self.temp_dirs.clear()
        for d in dirs:
            shutil.rmtree(d, ignore_errors=True)


def _build_report_payload(output_dir: Path, source_label: str) -> dict[str, Any]:
    overall_rows = _read_csv_rows(output_dir / "summary_overall.csv", limit=100)
    overall = {r["metric"]: r["value"] for r in overall_rows if "metric" in r}
    available_files = [
        name for name in DOWNLOAD_ALLOWLIST if (output_dir / name).is_file()
    ]
    return {
        "source_label": source_label,
        "overall": overall,
        "by_day": _read_csv_rows(output_dir / "summary_by_day.csv", limit=500),
        "by_month": _read_csv_rows(output_dir / "summary_by_month.csv", limit=120),
        "by_product": _read_csv_rows(output_dir / "summary_by_product.csv", limit=500),
        "by_category": _read_csv_rows(output_dir / "summary_by_category.csv", limit=100),
        "top_5_products": _read_csv_rows(output_dir / "top_5_products.csv", limit=5),
        "cleaned_orders": _read_csv_rows(output_dir / "cleaned_orders.csv", limit=500),
        "errors": _read_csv_rows(output_dir / "error_report.csv", limit=500),
        "duplicates": _read_csv_rows(output_dir / "duplicate_report.csv", limit=500),
        "pandas_comparison": _read_csv_rows(output_dir / "pandas_comparison.csv", limit=50),
        "available_files": available_files,
        "has_monthly_chart": (output_dir / "chart_monthly_sales.png").is_file(),
        "has_category_chart": (output_dir / "chart_category_contribution.png").is_file(),
    }


def make_handler(state: AuthState) -> type[BaseHTTPRequestHandler]:
    class SecureSalesHandler(BaseHTTPRequestHandler):
        server_version = "SalesReportWeb/1.0"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Suppress noisy default stderr logs for clean CLI output
            return

        def _is_https(self) -> bool:
            if os.environ.get("SALES_COOKIE_SECURE", "").lower() in ("1", "true", "yes"):
                return True
            proto = self.headers.get("X-Forwarded-Proto", "")
            return proto.split(",", 1)[0].strip().lower() == "https"

        def _send_security_headers(self, *, cache_no_store: bool = False) -> None:
            self.send_header("Content-Security-Policy", CSP_HEADER)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            if self._is_https():
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            if cache_no_store:
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, private")
                self.send_header("Pragma", "no-cache")

        def _send_json(
            self,
            status: int,
            payload: dict[str, Any],
            *,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._send_security_headers(cache_no_store=True)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _get_cookie_token(self) -> str | None:
            raw_cookie = self.headers.get("Cookie", "")
            if not raw_cookie:
                return None
            jar = cookies.SimpleCookie()
            try:
                jar.load(raw_cookie)
            except cookies.CookieError:
                return None
            morsel = jar.get("sr_session")
            return morsel.value if morsel else None

        def _require_auth(self, *, check_csrf: bool = False) -> Session | None:
            session = state.get_session(self._get_cookie_token())
            if session is None:
                self._send_json(401, {"error": "Authentication required."})
                return None
            if check_csrf:
                supplied = self.headers.get("X-CSRF-Token", "")
                if not supplied or not hmac.compare_digest(supplied, session.csrf_token):
                    self._send_json(403, {"error": "Invalid or missing CSRF token."})
                    return None
            return session

        def _read_json_body(self) -> dict[str, Any] | None:
            length_raw = self.headers.get("Content-Length", "0")
            try:
                length = int(length_raw)
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length header."})
                return None
            if length <= 0 or length > MAX_REQUEST_BYTES:
                self._send_json(413, {"error": "Request payload size out of allowed bounds."})
                return None
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"error": "Invalid JSON body."})
                return None
            if not isinstance(data, dict):
                self._send_json(400, {"error": "JSON body must be an object."})
                return None
            return data

        def _serve_static(self, rel_path: str) -> None:
            allowed_static = {
                "index.html": "text/html; charset=utf-8",
                "styles.css": "text/css; charset=utf-8",
                "app.js": "application/javascript; charset=utf-8",
            }
            content_type = allowed_static.get(rel_path)
            if not content_type:
                self._send_json(404, {"error": "Not found."})
                return
            target = (STATIC_DIR / rel_path).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self._send_json(404, {"error": "Not found."})
                return
            body = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self._send_security_headers(cache_no_store=(rel_path == "index.html"))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if path in ("/styles.css", "/app.js"):
                self._serve_static(path.lstrip("/"))
                return

            if path == "/api/session":
                session = state.get_session(self._get_cookie_token())
                if session is None:
                    self._send_json(200, {"authenticated": False})
                else:
                    self._send_json(
                        200,
                        {
                            "authenticated": True,
                            "username": session.username,
                            "csrf_token": session.csrf_token,
                        },
                    )
                return

            if path == "/api/report":
                session = self._require_auth()
                if session is None:
                    return
                out_dir = session.last_output_dir
                if out_dir is None or not out_dir.is_dir():
                    self._send_json(200, {"has_report": False})
                    return
                payload = _build_report_payload(out_dir, session.last_source_label)
                payload["has_report"] = True
                self._send_json(200, payload)
                return

            if path.startswith("/api/files/"):
                session = self._require_auth()
                if session is None:
                    return
                filename = path[len("/api/files/") :]
                if filename not in DOWNLOAD_ALLOWLIST:
                    self._send_json(403, {"error": "File is not allowed for download."})
                    return
                out_dir = session.last_output_dir
                if out_dir is None:
                    self._send_json(404, {"error": "No report generated yet."})
                    return
                target = (out_dir / filename).resolve()
                if not str(target).startswith(str(out_dir.resolve())) or not target.is_file():
                    self._send_json(404, {"error": "Requested report file not found."})
                    return

                qs = parse_qs(parsed.query)
                inline = qs.get("inline", ["0"])[0] == "1" and filename.endswith(".png")
                body = target.read_bytes()
                ctype = DOWNLOAD_ALLOWLIST[filename] or mimetypes.guess_type(filename)[0] or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                disposition = "inline" if inline else f'attachment; filename="{filename}"'
                self.send_header("Content-Disposition", disposition)
                self._send_security_headers(cache_no_store=True)
                self.end_headers()
                self.wfile.write(body)
                return

            self._send_json(404, {"error": "Not found."})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/api/login":
                ip = self.client_address[0]
                wait = state.is_rate_limited(ip)
                if wait > 0:
                    self._send_json(
                        429,
                        {"error": f"Too many failed attempts. Try again in {wait}s."},
                    )
                    return

                data = self._read_json_body()
                if data is None:
                    return
                username = str(data.get("username", "")).strip()
                password = str(data.get("password", ""))

                if not state.verify_password(username, password):
                    state.record_failure(ip)
                    self._send_json(401, {"error": "Invalid username or password."})
                    return

                state.clear_failures(ip)
                session = state.create_session(username)
                secure_attr = "; Secure" if self._is_https() else ""
                cookie_header = (
                    f"sr_session={session.token}; HttpOnly; SameSite=Strict{secure_attr}; Path=/; Max-Age={SESSION_TTL_SECONDS}"
                )
                self._send_json(
                    200,
                    {
                        "authenticated": True,
                        "username": session.username,
                        "csrf_token": session.csrf_token,
                    },
                    extra_headers={"Set-Cookie": cookie_header},
                )
                return

            if path == "/api/logout":
                session = self._require_auth(check_csrf=True)
                if session is None:
                    return
                state.revoke_session(session.token)
                secure_attr = "; Secure" if self._is_https() else ""
                clear_cookie = f"sr_session=; HttpOnly; SameSite=Strict{secure_attr}; Path=/; Max-Age=0"
                self._send_json(
                    200,
                    {"authenticated": False},
                    extra_headers={"Set-Cookie": clear_cookie},
                )
                return

            if path == "/api/run-sample":
                session = self._require_auth(check_csrf=True)
                if session is None:
                    return
                data = self._read_json_body() or {}
                date_order = "mdy" if data.get("date_order") == "mdy" else "dmy"
                returned_policy = "include" if data.get("returned_policy") == "include" else "exclude"

                out_dir = Path(tempfile.mkdtemp(prefix="sr_web_sample_"))
                with state.lock:
                    state.temp_dirs.append(out_dir)

                run_pipeline(
                    input_path=state.sample_raw_dir,
                    output_dir=out_dir,
                    date_order=date_order,
                    returned_policy=returned_policy,
                    with_charts=True,
                    with_pandas_compare=True,
                    export_excel=True,
                )
                session.last_output_dir = out_dir
                session.last_source_label = f"Sample data ({date_order.upper()}, returned={returned_policy})"
                payload = _build_report_payload(out_dir, session.last_source_label)
                payload["has_report"] = True
                self._send_json(200, payload)
                return

            if path == "/api/upload-and-run":
                session = self._require_auth(check_csrf=True)
                if session is None:
                    return
                data = self._read_json_body()
                if data is None:
                    return

                files = data.get("files")
                if not isinstance(files, list) or not files:
                    self._send_json(400, {"error": "Please attach at least one .csv file."})
                    return
                if len(files) > MAX_UPLOAD_FILES:
                    self._send_json(400, {"error": f"Maximum {MAX_UPLOAD_FILES} files per run."})
                    return

                date_order = "mdy" if data.get("date_order") == "mdy" else "dmy"
                returned_policy = "include" if data.get("returned_policy") == "include" else "exclude"

                run_root = Path(tempfile.mkdtemp(prefix="sr_web_upload_"))
                in_dir = run_root / "raw"
                out_dir = run_root / "out"
                in_dir.mkdir(parents=True, exist_ok=True)
                with state.lock:
                    state.temp_dirs.append(run_root)

                saved_names: list[str] = []
                try:
                    for item in files:
                        if not isinstance(item, dict):
                            raise ValueError("Invalid file entry.")
                        safe_name = _sanitize_csv_filename(str(item.get("name", "")))
                        raw_b64 = str(item.get("content_b64", ""))
                        content = base64.b64decode(raw_b64, validate=True)
                        if len(content) > MAX_FILE_BYTES:
                            raise ValueError(f"File '{safe_name}' exceeds the 5 MB limit.")
                        (in_dir / safe_name).write_bytes(content)
                        saved_names.append(safe_name)
                except ValueError as exc:
                    shutil.rmtree(run_root, ignore_errors=True)
                    self._send_json(400, {"error": str(exc)})
                    return

                run_pipeline(
                    input_path=in_dir,
                    output_dir=out_dir,
                    date_order=date_order,
                    returned_policy=returned_policy,
                    with_charts=True,
                    with_pandas_compare=True,
                    export_excel=True,
                )
                session.last_output_dir = out_dir
                session.last_source_label = (
                    f"{len(saved_names)} uploaded file(s): {', '.join(saved_names[:3])}"
                    + ("..." if len(saved_names) > 3 else "")
                )
                payload = _build_report_payload(out_dir, session.last_source_label)
                payload["has_report"] = True
                self._send_json(200, payload)
                return

            self._send_json(404, {"error": "Not found."})

    return SecureSalesHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    username: str | None = None,
    password: str | None = None,
    sample_raw_dir: Path | None = None,
    default_output_dir: Path | None = None,
) -> tuple[ThreadingHTTPServer, AuthState, str]:
    """Create a configured ThreadingHTTPServer, returning (server, state, active_password)."""
    user = username or os.environ.get("SALES_WEB_USER", "admin")
    pw = password or os.environ.get("SALES_WEB_PASSWORD") or secrets.token_urlsafe(12)

    salt = secrets.token_bytes(16)
    pw_hash = _hash_password(pw, salt)

    state = AuthState(
        username=user,
        password_salt=salt,
        password_hash=pw_hash,
        sample_raw_dir=(sample_raw_dir or (PROJECT_ROOT / "data" / "raw")).resolve(),
        default_output_dir=(default_output_dir or (PROJECT_ROOT / "output")).resolve(),
    )
    server = ThreadingHTTPServer((host, port), make_handler(state))
    return server, state, pw


def main() -> int:
    host = os.environ.get("SALES_WEB_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", os.environ.get("SALES_WEB_PORT", "8000")))
    server, state, pw = create_server(host=host, port=port)

    env_pw = bool(os.environ.get("SALES_WEB_PASSWORD"))
    print("\n=== Sales Reporting Tool — Secure Web Dashboard ===")
    print(f"URL      : http://{host}:{port}")
    print(f"Username : {state.username}")
    if env_pw:
        print("Password : (from SALES_WEB_PASSWORD environment variable)")
    else:
        print(f"Password : {pw}  (auto-generated for this session)")
    print("Security : scrypt hashing, HttpOnly+SameSite=Strict cookie, CSRF, CSP, rate limiting")
    print("Press Ctrl+C to stop.\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        server.server_close()
        state.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
