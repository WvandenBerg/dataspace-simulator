#!/usr/bin/env python3
"""Serve a recorded, read-only replay of an STH project, made by scripts/sth-replay.py.

    python3 sth-replay/server.py --bundle .local/runs/<run>/sth-replay --static <frontend>

Serves the STH frontend build in --static, and for /api and /id the responses recorded for
the milestone in the `sth-replay-state` cookie (the last milestone when there is none), with
the STH addresses in the bundle's origins.json replaced by the replay's own address. Any
page URL with `?state=<milestone>` sets that cookie, so a link can open a given milestone.
Adds a timeline bar to the frontend to move between milestones. Writes get 403 and requests
that were not recorded 404. Keeps no state: the milestone is in the visitor's cookie.
Only the standard library; listens on $PORT (8080).
"""

import argparse
import gzip
import hashlib
import json
import mimetypes
import os
import urllib.parse
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

COOKIE = "sth-replay-state"
HERE = Path(__file__).resolve().parent
BACKEND_PREFIXES = ("/api/", "/id/")
COMPRESSIBLE = (
    "text/",
    "application/json",
    "application/javascript",
    "application/ld+json",
    "image/svg",
)
# Responses that can hold STH's address as text; spreadsheets are zipped.
TEXTUAL = ("text/", "application/json", "application/ld+json", "application/rdf", "application/n-")


def request_key(method: str, url: str, body: bytes | str | None = None) -> str:
    """How a request is found again: method, path and sorted query, and for a body its hash."""
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.urlencode(
        sorted(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    )
    key = f"{method.upper()} {parts.path}" + (f"?{query}" if query else "")
    if body:
        if isinstance(body, str):
            body = body.encode()
        key += " #" + hashlib.sha256(body).hexdigest()[:16]
    return key


class Replay:
    def __init__(self, bundle: Path, static: Path):
        self.bundle, self.static = bundle, static
        self.milestones = json.loads((bundle / "milestones.json").read_text())
        self.ids = [m["id"] for m in self.milestones["milestones"]]
        self.index = {i: json.loads((bundle / "index" / f"{i}.json").read_text()) for i in self.ids}
        origins = bundle / "origins.json"
        self.origins = json.loads(origins.read_text()) if origins.exists() else []
        page = (static / "index.html").read_text()
        tag = '<script src="/_replay/timeline.js" defer></script>'
        self.index_html = page.replace("</head>", f"{tag}</head>", 1).encode()
        self.timeline_js = (HERE / "timeline.js").read_bytes()
        self.compressed: dict[str, bytes] = {}

    def state(self, cookie_header: str | None) -> str:
        cookie = SimpleCookie(cookie_header or "")
        chosen = cookie[COOKIE].value if COOKIE in cookie else None
        return chosen if chosen in self.index else self.ids[-1]

    def recorded(self, state: str, key: str):
        found = self.index[state].get(key)
        if not found:
            return None
        return (
            found["status"],
            found["headers"],
            (self.bundle / "responses" / found["body"]).read_bytes(),
        )

    def rebase(self, content: bytes, origin: str) -> bytes:
        """Points links to the STH the responses came from at the replay instead. STH's JSON
        escapes slashes, so both forms are replaced."""
        for old in self.origins:
            content = content.replace(old.encode(), origin.encode())
            escaped = old.replace("/", "\\/")
            content = content.replace(escaped.encode(), origin.replace("/", "\\/").encode())
        return content

    def static_file(self, path: str) -> Path | None:
        target = (self.static / path.lstrip("/")).resolve()
        if (
            self.static.resolve() not in target.parents
            or not target.is_file()
            or target.suffix == ".php"
        ):
            return None
        return target


class Handler(BaseHTTPRequestHandler):
    replay: Replay
    server_version = "sth-replay"

    def do_GET(self):
        self.handle_request()

    def do_HEAD(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def do_PUT(self):
        self.handle_request()

    def do_PATCH(self):
        self.handle_request()

    def do_DELETE(self):
        self.handle_request()

    def handle_request(self):
        r = self.replay
        parts = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None

        if parts.path.startswith(BACKEND_PREFIXES):
            found = r.recorded(
                r.state(self.headers.get("Cookie")), request_key(self.command, self.path, body)
            )
            if found:
                status, headers, content = found
                origin = self.origin()
                if headers.get("Content-Type", "").startswith(TEXTUAL):
                    content = r.rebase(content, origin)
                if "Location" in headers:
                    location = r.rebase(headers["Location"].encode(), origin).decode()
                    headers = {**headers, "Location": location}
                return self.send(
                    status, content, {**headers, "Cache-Control": "no-store", "Vary": "Cookie"}
                )
            if self.command in ("GET", "HEAD"):
                return self.send_json(404, "Not recorded in this replay of Semantic Treehouse.")
            return self.send_json(403, "This is a read-only replay of Semantic Treehouse.")

        if self.command not in ("GET", "HEAD"):
            return self.send_json(403, "This is a read-only replay of Semantic Treehouse.")
        if parts.path == "/_replay/timeline.js":
            return self.send(
                200, r.timeline_js, {"Content-Type": "text/javascript", "Cache-Control": "no-cache"}
            )
        if parts.path == "/_replay/milestones.json":
            content = json.dumps(r.milestones).encode()
            return self.send(
                200, content, {"Content-Type": "application/json", "Cache-Control": "no-cache"}
            )

        query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        state = [v for k, v in query if k == "state"]
        if state:
            rest = urllib.parse.urlencode([(k, v) for k, v in query if k != "state"])
            headers = {"Location": parts.path + (f"?{rest}" if rest else "")}
            if state[0] in r.index:
                headers["Set-Cookie"] = (
                    f"{COOKIE}={state[0]}; Path=/; SameSite=Lax; Max-Age=31536000"
                )
            return self.send(302, b"", headers)

        target = r.static_file(parts.path)
        if target and target.name != "index.html":
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            return self.send(
                200,
                target.read_bytes(),
                {"Content-Type": kind, "Cache-Control": "public, max-age=3600"},
                cache_key=str(target),
            )
        # Angular routes, and index.html itself, get the page with the timeline.
        return self.send(
            200,
            r.index_html,
            {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-cache"},
            cache_key="index.html",
        )

    def origin(self) -> str:
        """The replay's address as the visitor sees it (Cloud Run ends TLS in front of it)."""
        scheme = (self.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip()
        return f"{scheme}://{self.headers.get('Host', 'localhost')}"

    def send_json(self, status: int, message: str):
        content = json.dumps({"error": message, "message": message, "errors": [message]}).encode()
        self.send(
            status, content, {"Content-Type": "application/json", "Cache-Control": "no-store"}
        )

    def send(self, status: int, content: bytes, headers: dict, cache_key: str | None = None):
        kind = headers.get("Content-Type", "")
        if (
            len(content) > 1024
            and "gzip" in (self.headers.get("Accept-Encoding") or "")
            and kind.startswith(COMPRESSIBLE)
        ):
            if cache_key:
                content = self.replay.compressed.setdefault(cache_key, gzip.compress(content))
            else:
                content = gzip.compress(content)
            headers = {**headers, "Content-Encoding": "gzip"}
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def log_message(self, fmt, *args):
        if os.environ.get("REPLAY_LOG"):
            super().log_message(fmt, *args)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--bundle", type=Path, required=True, help="the sth-replay folder of a run")
    p.add_argument("--static", type=Path, required=True, help="the STH frontend build")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    args = p.parse_args()
    Handler.replay = Replay(args.bundle, args.static)
    print(f"Serving {len(Handler.replay.ids)} milestones on :{args.port}", flush=True)
    ThreadingHTTPServer(("", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
