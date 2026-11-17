"""Loopback-only browser interface for the organizer."""

import hmac
import json
import secrets
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from socketserver import TCPServer
from threading import Lock

from .execution import execute, read_journal, reconcile
from .filesystem import directory, issue, validate_root
from .planning import canonical, inspect, validate_plan
from .reporting import finish, make_report, recorded_root

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


class Workspace:
    def __init__(self, initial_root):
        self.root = str(validate_root(initial_root)) if initial_root else ""
        self.plan = None
        self.history = deque(maxlen=10)
        self.token = secrets.token_urlsafe(32)
        self.lock = Lock()

    def scan(self, raw):
        self.plan = None
        root = validate_root(Path(raw).expanduser())
        with directory(root.parts[1:]) as fd:
            count, _, _, plan = inspect(root, fd, planning=True)
        self.root, self.plan = str(root), plan
        return {"root": self.root, "count": count, "plan": plan}

    def apply(self, plan_id, confirmed):
        plan = self.plan
        if not confirmed or plan is None:
            raise ValueError("Review the current plan and confirm the move first.")
        validate_plan(plan, plan_id)
        root = recorded_root(plan["root"], False)
        report = make_report("apply", root)
        report["plan_id"] = plan_id
        report["duplicate_groups"] = plan["duplicates"]
        report["errors"] = list(plan["scan_errors"])
        with directory(root.parts[1:]) as fd:
            self.plan = None
            try:
                execute(root, fd, plan, report)
            except OSError as exc:
                report["errors"].append(issue("", "fatal_io", exc))
        return self.add_report(report)

    def recover(self, run_id):
        previous = next(
            (item for item in self.history if item["run_id"] == run_id), None
        )
        if previous is None or not previous["journal"]:
            raise ValueError("No journal is available for this run.")
        header, entries = read_journal(previous["journal"])
        if (
            header["root"] != previous["root"]
            or header["plan_id"] != previous["plan_id"]
        ):
            raise ValueError("This journal no longer matches the run.")
        root = recorded_root(previous["root"], False)
        report = make_report("recover", root)
        report["plan_id"] = previous["plan_id"]
        with directory(root.parts[1:]) as fd:
            report["results"] = reconcile(fd, entries)
        return self.add_report(report)

    def add_report(self, report):
        finish(report)
        self.history.appendleft(report)
        return report


class Server(ThreadingHTTPServer):
    def __init__(self, port, initial_root=None):
        self.workspace = Workspace(initial_root)
        super().__init__(("127.0.0.1", port), Handler)

    def server_bind(self):
        # The server address is numeric and does not require a DNS lookup.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Filesystem paths never go in the HTTP access log.
        return

    def respond(self, status, body, mime="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def check_origin(self, require_origin=False):
        origin = self.headers.get("Origin")
        if (
            self.headers.get_all("Host") != [self.server.origin.removeprefix("http://")]
            or (origin is not None or require_origin)
            and origin != self.server.origin
        ):
            self.respond(
                403, canonical({"error": "Open the local Smartfiles address directly."})
            )
            return False
        return True

    def do_GET(self):
        if not self.check_origin():
            return
        if self.path in ASSETS:
            name, mime = ASSETS[self.path]
            self.respond(
                200, files("smartfiles").joinpath("static", name).read_bytes(), mime
            )
        elif self.path == "/api/session":
            workspace = self.server.workspace
            with workspace.lock:
                data = canonical(
                    {
                        "token": workspace.token,
                        "root": workspace.root,
                        "history": list(workspace.history),
                    }
                )
            self.respond(200, data)
        else:
            self.respond(404, canonical({"error": "Page not found."}))

    def do_POST(self):
        if not self.check_origin(require_origin=True):
            return
        workspace = self.server.workspace
        token = self.headers.get("X-Smartfiles-Token", "").encode("utf-8")
        if not hmac.compare_digest(token, workspace.token.encode("ascii")):
            self.respond(
                403, canonical({"error": "Reload the Smartfiles page and try again."})
            )
            return
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if (
                self.headers.get_content_type() != "application/json"
                or not 0 < length <= 16384
            ):
                raise ValueError("Invalid request body.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Invalid request body.")
            with workspace.lock:
                output = self.dispatch(workspace, data)
            self.respond(200, canonical(output))
        except (ValueError, OSError, RuntimeError) as exc:
            self.respond(400, canonical({"error": str(exc)}))

    def dispatch(self, workspace, data):
        if (
            self.path == "/api/scan"
            and isinstance(data.get("root"), str)
            and data["root"].strip()
        ):
            return workspace.scan(data["root"])
        if self.path == "/api/apply" and isinstance(data.get("plan_id"), str):
            return workspace.apply(data["plan_id"], data.get("confirmed") is True)
        if self.path == "/api/recover" and isinstance(data.get("run_id"), str):
            return workspace.recover(data["run_id"])
        raise ValueError("Invalid Smartfiles action or missing value.")


def serve(port, initial_root):
    with Server(port, initial_root) as server:
        print(f"Smartfiles is ready at {server.origin}", flush=True)
        server.serve_forever()
