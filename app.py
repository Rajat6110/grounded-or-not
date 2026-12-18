#!/usr/bin/env python3
"""
app.py - a small web front end for grounded.py.

Standard library only, like the checker itself. Routes:

  GET  /            the page (web/index.html)
  GET  /api/cases   the example cases in cases/, with their reference text
  POST /api/check   {"reference": str, "answer": str, "required": [str]} -> report
  GET  /healthz     "ok", for the host's health check

Run it locally with `python3 app.py` and open http://localhost:8000.
The port comes from $PORT when set (Render sets it).
"""
from __future__ import annotations

import json
import os
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import grounded

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / "web" / "index.html"
CASES_DIR = ROOT / "cases"

MAX_BODY = 200_000         # bytes; a policy and an answer fit easily
MAX_REFERENCE = 100_000    # characters
MAX_ANSWER = 20_000
MAX_REQUIRED = 20


def load_cases() -> list[dict]:
    cases = []
    for path in sorted(CASES_DIR.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        cases.append({
            "id": path.stem,
            "description": case.get("description", ""),
            "question": case.get("question", ""),
            "reference": (CASES_DIR / case["reference_file"]).read_text(encoding="utf-8"),
            "answer": case["answer"],
            "required": case.get("required", []),
            "expected": case.get("expected", {}).get("overall"),
        })
    return cases


def run_check(payload: dict) -> dict:
    """Validate a request body and run the checker. Raises ValueError with a
    message meant for the person using the page."""
    if not isinstance(payload, dict):
        raise ValueError("Send a JSON object with reference and answer.")
    reference = payload.get("reference")
    answer = payload.get("answer")
    required = payload.get("required") or []
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("Add a reference document to check against.")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Add an answer to check.")
    if len(reference) > MAX_REFERENCE:
        raise ValueError(f"The reference is too long. Keep it under {MAX_REFERENCE:,} characters.")
    if len(answer) > MAX_ANSWER:
        raise ValueError(f"The answer is too long. Keep it under {MAX_ANSWER:,} characters.")
    if not isinstance(required, list) or not all(isinstance(r, str) for r in required):
        raise ValueError("Required facts must be a list of strings.")
    required = [r.strip() for r in required if r.strip()][:MAX_REQUIRED]

    report = grounded.check(reference, answer, required)
    report["reference_sentences"] = grounded.split_sentences(reference)
    return report


class Handler(BaseHTTPRequestHandler):
    server_version = "grounded-or-not"

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/cases":
            self._json(HTTPStatus.OK, load_cases())
        elif path == "/healthz":
            self._send(HTTPStatus.OK, b"ok", "text/plain; charset=utf-8")
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    do_HEAD = do_GET

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/api/check":
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY:
            self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE if length > MAX_BODY else HTTPStatus.BAD_REQUEST,
                       {"error": f"Send a JSON body under {MAX_BODY:,} bytes."})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            self._json(HTTPStatus.OK, run_check(payload))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "The request body isn't valid JSON."})
        except ValueError as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"grounded-or-not listening on http://localhost:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
