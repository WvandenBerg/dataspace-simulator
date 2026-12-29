"""sth-replay/server.py against a tiny bundle.

Run with `uv run --with pytest pytest sth-replay/tests`."""

import hashlib
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "server", Path(__file__).resolve().parents[1] / "server.py"
)
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@pytest.fixture
def base(tmp_path):
    bundle, static = tmp_path / "bundle", tmp_path / "static"
    (bundle / "index").mkdir(parents=True)
    (bundle / "responses").mkdir()
    static.mkdir()
    (static / "index.html").write_text("<html><head><title>STH</title></head><body></body></html>")
    (static / "main.js").write_text("console.log('sth')")
    (static / "index.php").write_text("<?php")
    milestones = [
        {"id": "early", "at": "2026-12-27T13:00:00Z"},
        {"id": "late", "at": "2026-12-27T14:00:00Z"},
    ]
    (bundle / "milestones.json").write_text(json.dumps({"run": "r", "milestones": milestones}))
    (bundle / "origins.json").write_text(json.dumps(["http://localhost:4200"]))
    content = b'{"post": "see http:\\/\\/localhost:4200\\/id\\/specification\\/x"}'
    (bundle / "responses" / "link").write_bytes(content)
    for state in ("early", "late"):
        content = json.dumps({"state": state}).encode()
        digest = hashlib.sha256(content).hexdigest()
        (bundle / "responses" / digest).write_bytes(content)
        entry = {"status": 200, "headers": {"Content-Type": "application/json"}, "body": digest}
        index = {
            server.request_key("GET", "/api/project?b=2&a=1"): entry,
            server.request_key("GET", "/api/issue/1/show"): {
                "status": 200,
                "headers": {"Content-Type": "application/json"},
                "body": "link",
            },
        }
        (bundle / "index" / f"{state}.json").write_text(json.dumps(index))

    server.Handler.replay = server.Replay(bundle, static)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def get(url, method="GET", cookie=None, data=None):
    req = urllib.request.Request(url, method=method, data=data)
    if cookie:
        req.add_header("Cookie", cookie)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req) as res:
            return res.status, dict(res.headers), res.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), err.read()


def test_serves_the_milestone_in_the_cookie_and_the_last_without_one(base):
    # The query is matched whatever its order.
    assert json.loads(get(base + "/api/project?a=1&b=2")[2]) == {"state": "late"}
    assert json.loads(get(base + "/api/project?a=1&b=2", cookie="sth-replay-state=early")[2]) == {
        "state": "early"
    }
    assert json.loads(
        get(base + "/api/project?a=1&b=2", cookie="sth-replay-state=nonsense")[2]
    ) == {"state": "late"}


def test_state_in_a_link_sets_the_cookie(base):
    status, headers, _ = get(base + "/project/fpsl?state=early&tab=x")
    assert status == 302
    assert headers["Location"] == "/project/fpsl?tab=x"
    assert headers["Set-Cookie"].startswith("sth-replay-state=early;")


def test_refuses_writes_and_says_what_is_not_recorded(base):
    assert get(base + "/api/project", method="POST", data=b"{}")[0] == 403
    assert get(base + "/api/project", method="DELETE")[0] == 403
    status, _, body = get(base + "/api/specification")
    assert status == 404 and b"Not recorded" in body


def test_frontend_routes_get_the_page_with_the_timeline(base):
    for path in ("/", "/project/fpsl", "/index.html"):
        status, _, body = get(base + path)
        assert (
            status == 200 and b'<script src="/_replay/timeline.js" defer></script></head>' in body
        )
    assert get(base + "/main.js")[2] == b"console.log('sth')"
    assert b"<?php" not in get(base + "/index.php")[2]


def test_links_to_the_runs_sth_point_at_the_replay(base):
    _, _, body = get(base + "/api/issue/1/show")
    host = base.split("://")[1]
    assert json.loads(body) == {"post": f"see http://{host}/id/specification/x"}
