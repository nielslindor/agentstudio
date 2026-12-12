"""Durable plans, issue graph, leases and compact handoffs."""
import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def home():
    return Path(os.getenv("STUDIO_HOME", ".studio")).resolve()


def key(value):
    require(isinstance(value, str) and re.fullmatch("[a-z0-9][a-z0-9-]{0,47}", value), "Invalid ID")
    return value


def location(project):
    return home() / "projects" / key(project)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


@contextmanager
def lock(path):
    """Kernel releases the lease on exit, including a killed CLI."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise ValueError("Busy. Another operator holds this lease.") from e
        yield


def event(p, action, issue="", **values):
    p["events"].append(dict(at=int(time.time()), action=action, issue=issue, **values))
    save(location(p["id"]) / "state.json", p)


def read(project):
    return load(location(project) / "state.json")


def projects():
    return [read(x.parent.name) for x in sorted((home() / "projects").glob("*/state.json"),
                                               key=lambda x: -x.stat().st_mtime)]


def validate(plan):
    require(isinstance(plan, dict), "Expected a plan object")
    for field in ("outcome", "instructions", "thoughts"):
        require(isinstance(plan.get(field), str), f"Missing {field}")
    require(plan["outcome"].strip(), "Name an observable outcome")
    rows = plan.get("issues")
    require(isinstance(rows, list) and 1 <= len(rows) <= 64, "Use 1–64 issues")
    remaining = {}
    paths = set()
    for row in rows:
        k = key(row["id"])
        require(k not in remaining, "Duplicate issue")
        key(row["lane"])
        require(isinstance(row["title"], str) and row["title"].strip(), "Give each issue a title")
        for field in ("needs", "criteria", "files"):
            items = row[field]
            require(isinstance(items, list) and all(isinstance(s, str) and s.strip() for s in items),
                    f"Invalid {field}")
        require(row["criteria"] and row["files"], "Define acceptance and owned paths")
        for path in row["files"]:
            safe_path(path)
            name = path.casefold()
            require(all(name != x and not name.startswith(x + "/") and not x.startswith(name + "/")
                        for x in paths), "Overlapping file ownership")
            paths.add(name)
        remaining[k] = set(row["needs"])
    done = set()
    while remaining:
        ready = {i for i, deps in remaining.items() if deps <= done}
        require(ready, "Unknown dependency or cycle")
        done.update(ready)
        for i in ready:
            del remaining[i]


def safe_path(path):
    require(len(path) <= 220, "Path too long")
    for part in path.split("/"):
        require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part)
                and not part.endswith(".")
                and not re.fullmatch(r"(?i)(con|aux|nul|prn|com\d|lpt\d)(\..*)?", part)
                and not re.search(r"(?i)(^credentials|^secrets?\.|\.(env|key|pem|pfx|p12)$)", part),
                "Unsafe or sensitive path")


def create(plan, raw="", target=None, mode="codex", settings=None):
    validate(plan)
    uid = uuid.uuid4().hex[:10]
    require(mode in ("codex", "manual", "demo", "mirror"), "Unknown engine")
    root = location(uid)
    root.mkdir(parents=True)
    p = dict(id=uid, created=int(time.time()), raw=raw, mode=mode, target=str(Path(target).resolve())
             if target else str(root / "output"), events=[], settings=settings or {},
             outcome=plan["outcome"], instructions=plan["instructions"], thoughts=plan["thoughts"],
             issues={})
    for row in plan["issues"]:
        item = {k: row[k] for k in ("id", "title", "lane", "needs", "criteria", "files")}
        item.update(state="ready", attempts=0, reason="", thread=[], branch=f"studio/{uid}/{row['id']}")
        p["issues"][row["id"]] = item
    event(p, "captured")
    return p


def waiting(p, row):
    return [i for i in row["needs"] if p["issues"][i]["state"] != "done"]


def handoff(p, row):
    return dict(project=p["id"], target=p["target"], outcome=p["outcome"], instructions=p["instructions"],
                issue={k: v for k, v in row.items() if k != "thread"}, waiting=waiting(p, row),
                recent=row["thread"][-2:], next={
                    "ready": "Resolve dependencies, then run a bounded attempt.",
                    "running": "Inspect lease and checkout before recovery.",
                    "blocked": "Resolve the recorded cause and retry.",
                    "review": "Check every criterion against this exact candidate.",
                    "done": "Integrated. Reuse the recorded evidence."}[row["state"]])
