#!/usr/bin/env python3
"""SSAGAESA (싸게사) – zero-dependency dev/preview server.

Serves the static site from web/ plus a tiny JSON API:
    GET  /api/deals      -> {meta, deals[], feedback{}}
    GET  /api/feedback   -> {id: {works, expired, streak}}
    POST /api/feedback   -> {id, vote: "works"|"expired"} -> updated counts + streak
    GET  /api/health     -> {ok, deals, generated_at}
    POST /api/subscribe  -> email list signup (same contract as the Vercel function;
                            503 not_configured until RESEND_* env vars are set)
    POST /api/unsubscribe-> email list opt-out

Run:  python3 server.py [--port 8080]
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import posixpath
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")
DATA_DIR = os.path.join(ROOT, "data")
DEALS_PATH = os.path.join(DATA_DIR, "deals.json")
FEEDBACK_PATH = os.path.join(DATA_DIR, "feedback.json")

_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# storage
# --------------------------------------------------------------------------- #

def load_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def feedback() -> Dict[str, Dict[str, int]]:
    return load_json(FEEDBACK_PATH, {})


# --------------------------------------------------------------------------- #
# handler
# --------------------------------------------------------------------------- #

class Handler(SimpleHTTPRequestHandler):
    server_version = "SSAGAESA/0.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    # --- helpers ----------------------------------------------------------- #
    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: str, content_type: str) -> None:
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            self._send_json({"error": "not found"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # --- routes ------------------------------------------------------------ #
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        path = posixpath.normpath(parsed.path)

        if path == "/api/deals":
            payload = load_json(DEALS_PATH, {"meta": {}, "deals": []})
            payload["feedback"] = feedback()
            self._send_json(payload)
            return
        if path == "/api/feedback":
            self._send_json(feedback())
            return
        if path == "/unsubscribe":
            query = parse_qs(parsed.query)
            email = (query.get("email") or [""])[0]
            location = "/unsubscribe.html" + (f"?email={email}" if email else "")
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if path == "/api/health":
            payload = load_json(DEALS_PATH, {"meta": {}, "deals": []})
            self._send_json(
                {
                    "ok": True,
                    "deals": len(payload.get("deals", [])),
                    "generated_at": payload.get("meta", {}).get("generated_at"),
                    "now": datetime.now(timezone.utc).isoformat(),
                }
            )
            return

        # tells the front-end that this deployment has the feedback API
        if path == "/data/runtime.json":
            self._send_json({"api": True, "now": datetime.now(timezone.utc).isoformat()})
            return

        # data files are public so the site also works as a static export
        if path.startswith("/data/"):
            file_path = os.path.join(DATA_DIR, path[len("/data/"):])
            if not os.path.abspath(file_path).startswith(DATA_DIR):
                self._send_json({"error": "forbidden"}, 403)
                return
            ctype = mimetypes.guess_type(file_path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("json"):
                ctype += "; charset=utf-8"
            self._send_file(file_path, ctype)
            return

        # pretty deal URLs: /d/<slug> -> SPA (index.html renders the detail view)
        if path == "/" or path.startswith("/d/"):
            self._send_file(os.path.join(WEB_DIR, "index.html"), "text/html; charset=utf-8")
            return

        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        if parsed.path in ("/api/subscribe", "/api/unsubscribe"):
            self._handle_email(parsed.path)
            return
        if parsed.path != "/api/feedback":
            self._send_json({"error": "not found"}, 404)
            return

        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 4096:
            self._send_json({"error": "bad request"}, 400)
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json({"error": "invalid json"}, 400)
            return

        deal_id = str(body.get("id") or "")
        vote = str(body.get("vote") or "")
        if not deal_id or vote not in ("works", "expired"):
            self._send_json({"error": "id and vote ('works'|'expired') are required"}, 400)
            return

        deals = load_json(DEALS_PATH, {"deals": []}).get("deals", [])
        if not any(d.get("id") == deal_id for d in deals):
            self._send_json({"error": "unknown deal"}, 404)
            return

        with _LOCK:
            store = feedback()
            entry = store.setdefault(deal_id, {"works": 0, "expired": 0, "streak": 0})
            entry[vote] = int(entry.get(vote, 0)) + 1
            # 연속 "안 돼요": expired 표가 들어오면 +1, works 표가 들어오면 0
            entry["streak"] = int(entry.get("streak", 0) or 0) + 1 if vote == "expired" else 0
            entry["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            write_json(FEEDBACK_PATH, store)

        self._send_json({"id": deal_id, "works": entry["works"], "expired": entry["expired"],
                         "streak": entry["streak"]})

    # --- email list (dev mirror of api/subscribe.js + api/unsubscribe.js) -- #
    def _handle_email(self, path: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 4096:
            self._send_json({"ok": False, "error": "bad request"}, 400)
            return
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._send_json({"ok": False, "error": "invalid json"}, 400)
            return
        email = str((body or {}).get("email") or "").strip().lower()
        if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$", email) or len(email) > 254:
            self._send_json({"ok": False, "error": "invalid_email"}, 400)
            return
        api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
        segment = (os.environ.get("RESEND_SEGMENT_ID") or "").strip()
        audience = (os.environ.get("RESEND_AUDIENCE_ID") or "").strip()
        if not api_key or (not segment and not audience):
            self._send_json({"ok": False, "error": "not_configured",
                             "message": "데일리 딜 이메일 알림은 지금 준비 중이에요. 곧 열릴게요!"}, 503)
            return

        if path == "/api/unsubscribe":
            target = f"https://api.resend.com/contacts/{email}"
            payload, method = {"unsubscribed": True}, "PATCH"
        elif segment:
            target = "https://api.resend.com/contacts"
            payload = {"email": email, "unsubscribed": False, "segments": [{"id": segment}]}
            method = "POST"
        else:
            target = f"https://api.resend.com/audiences/{audience}/contacts"
            payload = {"email": email, "unsubscribed": False}
            method = "POST"
        req = urllib.request.Request(
            target, data=json.dumps(payload).encode("utf-8"), method=method,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                status = resp.status
        except urllib.error.HTTPError as exc:
            status = exc.code
        except (urllib.error.URLError, TimeoutError, OSError):
            self._send_json({"ok": False, "error": "upstream_error"}, 502)
            return
        if 200 <= status < 300:
            self._send_json({"ok": True, "status": "subscribed" if path == "/api/subscribe" else "unsubscribed"})
        elif status in (409, 422) and path == "/api/subscribe":
            self._send_json({"ok": True, "status": "already"})
        elif status == 404 and path == "/api/unsubscribe":
            self._send_json({"ok": True, "status": "unsubscribed"})
        else:
            self._send_json({"ok": False, "error": "upstream_error"}, 502)

    def do_OPTIONS(self) -> None:  # noqa: N802 - stdlib naming
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:  # quieter default logging
        if os.environ.get("SSAGAESA_VERBOSE"):
            super().log_message(fmt, *args)


def main() -> int:
    parser = argparse.ArgumentParser(description="SSAGAESA preview server")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8080)))
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(DEALS_PATH):
        print("! data/deals.json is missing – run:  python3 collector/collect.py")

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"싸게사 · SSAGAESA running at http://{args.host}:{args.port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
