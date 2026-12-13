"""Loopback desk. Only CLI operators can authorize checks, targets and publication."""

import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import context, engine, gitops, intake, observer, quality, report, steering
from .core import home, load, projects, read, require

TOKEN = secrets.token_urlsafe(32)
JOBS = {}
BUSY = threading.Lock()


def background(fn):
    require(BUSY.acquire(blocking=False), "The desk is already dispatching a request")
    ident = secrets.token_hex(8)
    JOBS[ident] = {"state": "running"}

    def execute():
        try:
            p = fn()
            JOBS[ident] = {"state": "finished", "id": p["id"]}
        except Exception as e:
            JOBS[ident] = {"state": "error", "error": str(e)[:800]}
        finally:
            BUSY.release()

    threading.Thread(target=execute, daemon=True).start()
    return {"job": ident}


def call(route, data):
    if route == "list":
        return [dict(id=p["id"], outcome=p["outcome"], mode=p["mode"]) for p in projects()]
    if route == "demo":
        return intake.demo()["id"]
    if route == "capture":
        return background(lambda: intake.capture(data["raw"]))
    if route == "job":
        return JOBS[data["job"]]
    if route == "context":
        return context.latest()
    if route == "releases":
        return [load(x) for x in (home() / "github").glob("*.json")]
    p = read(data["id"])
    uid = p["id"]
    if route == "detail":
        return dict(project=p, coverage=steering.progress(p), report=report.brief(p), retro=quality.retrospective(p))
    if route == "steer":
        return background(lambda: steering.apply(uid, data["raw"]))
    if route == "observe":
        return dict(issues=observer.diagnose(uid), hooks=observer.hooks(int(time.time()), 120))
    if route == "trees":
        return gitops.inventory(p)
    if route == "run":
        return background(lambda: engine.run(uid))
    row = p["issues"][data["issue"]]
    if route == "diff":
        tree = gitops.verify_tree(p, row)
        return gitops.git(tree, "diff", "--no-ext-diff", row["base"], row["candidate"])[:80000]
    if route == "decide":
        engine.decide(
            uid,
            row["id"],
            data["action"],
            data.get("sha", ""),
            data.get("note", ""),
            data.get("evidence", []),
        )
        return True
    raise ValueError("Unknown route")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, mime="application/json", status=200):
        content = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; "
            "object-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'",
        )
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def valid(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        files = {
            "/": ("desk.html", "text/html"),
            "/ui.css": ("ui.css", "text/css"),
            "/ui.js": ("ui.js", "text/javascript"),
        }
        if not self.valid() or self.path not in files:
            return self.send("{}", status=404)
        name, mime = files[self.path]
        self.send(
            Path(__file__).with_name(name).read_text(encoding="utf-8").replace("__TOKEN__", TOKEN), mime
        )

    def do_POST(self):
        try:
            require(
                self.valid()
                and self.headers.get("X-Desk") == TOKEN
                and self.headers.get("Origin") == "http://" + self.headers["Host"],
                "Invalid origin",
            )
            size = int(self.headers["Content-Length"])
            require(0 < size <= 100000, "Request too large")
            data = json.loads(self.rfile.read(size))
            self.send(json.dumps(call(self.path[1:], data)))
        except Exception as e:
            self.send(json.dumps({"error": str(e)[:800]}), status=400)


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
