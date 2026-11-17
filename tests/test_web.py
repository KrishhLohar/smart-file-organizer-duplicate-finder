"""Exercise browser routes against a real loopback test server."""

import json
from http.client import HTTPConnection
from threading import Thread

import pytest

from smartfiles.web import Server


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "sample"
    root.mkdir()
    (root / "a.txt").write_bytes(b"same")
    (root / "b.md").write_bytes(b"same")
    with Server(0, root) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield server, root
        finally:
            server.shutdown()
            thread.join()


def request(server, method, path, body=None, headers=None):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def action(server, path, payload, token):
    status, _, body = request(
        server,
        "POST",
        f"/api/{path}",
        json.dumps(payload),
        {
            "Content-Type": "application/json",
            "Origin": server.origin,
            "X-Smartfiles-Token": token,
        },
    )
    return status, json.loads(body)


def test_assets_and_session(workspace):
    server, root = workspace
    for path, marker in (
        ("/", b"Organization plan"),
        ("/app.css", b".sidebar"),
        ("/app.js", b"renderTable"),
    ):
        status, headers, body = request(server, "GET", path)
        assert status == 200 and marker in body
        assert headers["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    status, _, body = request(server, "GET", "/api/session")
    session = json.loads(body)
    assert status == 200 and session["root"] == str(root.resolve())
    assert len(session["token"]) >= 32


def test_preview_apply_and_journal(workspace):
    server, root = workspace
    token = server.workspace.token
    status, response = action(server, "scan", {"root": str(root)}, token)
    plan = response["plan"]
    assert status == 200 and response["count"] == 2
    assert plan["duplicates"][0]["paths"] == ["a.txt", "b.md"]
    assert not (root / "_Organized").exists()
    bad = {"plan_id": plan["plan_id"], "confirmed": False}
    assert action(server, "apply", bad, token)[0] == 400
    assert (root / "a.txt").exists()
    (root / "b.md").write_bytes(b"changed")
    valid = {"plan_id": plan["plan_id"], "confirmed": True}
    status, report = action(server, "apply", valid, token)
    assert (
        status == 200 and report["counts"]["moved"] == report["counts"]["skipped"] == 1
    )
    assert not (root / "a.txt").exists()
    assert (root / "_Organized" / "Documents" / "a.txt").read_bytes() == b"same"
    assert (root / "b.md").read_bytes() == b"changed"
    assert action(server, "apply", valid, token)[0] == 400
    status, recovery = action(server, "recover", {"run_id": report["run_id"]}, token)
    assert status == 200 and recovery["command"] == "recover"
    assert recovery["results"] == []


def test_latest_plan_and_browser_request_checks(workspace):
    server, root = workspace
    token = server.workspace.token
    payload = {"root": str(root)}
    assert action(server, "scan", payload, "wrong-token")[0] == 403
    status, _, _ = request(
        server,
        "POST",
        "/api/scan",
        json.dumps(payload),
        {
            "Content-Type": "application/json",
            "X-Smartfiles-Token": token,
            "Origin": "http://localhost",
        },
    )
    assert status == 403
    assert (
        request(server, "GET", "/api/session", headers={"Host": "localhost"})[0] == 403
    )
    first = action(server, "scan", payload, token)[1]["plan"]["plan_id"]
    (root / "b.md").write_bytes(b"updated")
    latest = action(server, "scan", payload, token)[1]["plan"]["plan_id"]
    assert first != latest
    assert (
        action(server, "apply", {"plan_id": first, "confirmed": True}, token)[0] == 400
    )
    assert (root / "a.txt").exists()
