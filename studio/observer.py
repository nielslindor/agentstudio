"""Independent, read-only diagnosis. Time alone never implies failure."""

import json
import os
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path

from . import gitops as git
from .core import (
    digest,
    home,
    inbox,
    load,
    location,
    lock,
    read,
    require,
    save,
    waiting,
)

HOOKS = (
    "SessionStart UserPromptSubmit PreToolUse PermissionRequest PostToolUse "
    "PreCompact PostCompact SubagentStart SubagentStop Stop SessionEnd"
).split()


def hook_config():
    cmd = [sys.executable, str(Path(__file__).with_name("hook.py")), str(home())]
    command = subprocess.list2cmdline(cmd) if os.name == "nt" else shlex.join(cmd)
    config = {
        "hooks": {
            name: [{"hooks": [{"type": "command", "command": command, "timeout": 5}]}] for name in HOOKS
        }
    }
    path = home() / "hooks.json"
    save(path, config)
    return path


def record_hook(payload):
    name = payload.get("hook_event_name")
    require(name in HOOKS, "Unknown hook")
    session = digest(str(payload.get("session_id", "")))[:16]
    call = digest(str(payload.get("tool_use_id") or payload.get("tool_name") or ""))[:16]
    now = time.time_ns()
    save(
        home() / "hooks" / session / f"{now}-{uuid.uuid4().hex[:8]}.json",
        dict(at=now // 10**9, event=name, call=call),
    )


def hooks(now, quiet):
    alerts = []
    for folder in (home() / "hooks").glob("*"):
        pending = {}
        for file in sorted(folder.glob("*.json")):
            item = load(file)
            if item["event"] in ("PermissionRequest", "PreToolUse"):
                pending[item["call"]] = item
            elif item["event"] == "PostToolUse":
                pending.pop(item["call"], None)
            elif item["event"] in ("Stop", "SessionEnd"):
                pending.clear()
        for item in pending.values():
            if now - item["at"] >= quiet:
                alerts.append(
                    dict(
                        session=folder.name,
                        last=item["event"],
                        age=now - item["at"],
                        next="Check the approval surface or missing tool completion.",
                    )
                )
    return alerts


def diagnose(project, quiet=120, now=None):
    now = int(time.time()) if now is None else now
    p = read(project)
    try:
        with lock(location(project) / "lease"):
            leased = False
    except ValueError:
        leased = True
    reports = {}
    root = Path(p["target"])
    tip = None
    if p["mode"] != "mirror" and (root / ".git").exists():
        try:
            tip = git.head(root)
        except Exception:
            pass

    def explain(k):
        if k in reports:
            return reports[k]
        row = p["issues"][k]
        state = row["state"]
        reason = row["reason"]
        deps = waiting(p, row)

        def result(code, proof, action, roots=None):
            reports[k] = dict(issue=k, code=code, evidence=proof, next=action, roots=roots or [k])
            return reports[k]

        if state == "done":
            return result("integrated", row.get("candidate", "upstream done"), "No action")
        if p["mode"] == "mirror":
            if row["human"]:
                return result("external-review", row["human"][0]["id"], row["human"][0]["task"])
            if row["parked"]:
                return result("external-blocker", row["parked"][0]["id"], row["parked"][0]["parked"])
            return result("upstream", row["upstream"], reason)
        if deps:
            roots = sorted({cause for dep in deps for cause in explain(dep)["roots"]})
            return result("dependency", ", ".join(deps), "Resolve " + ", ".join(roots), roots)
        if state == "running":
            if not leased:
                return result(
                    "interrupted",
                    "Running state without coordinator lease",
                    "Inspect Git, run to park interrupted work, then retry with a reason.",
                )
            pulse = location(project) / "pulse" / (k + ".json")
            last = load(pulse) if pulse.exists() else {}
            at = max(last.get("at", 0), row["started"])
            age = max(0, now - at)
            proof = (
                f"{last.get('role', 'prepare')} / {last.get('event', 'leased')} / {age}s since activity"
            )
            if age >= quiet:
                return result(
                    "quiet", proof, "Lease held. Inspect the last phase and timeout. Cause unknown."
                )
            return result("active", proof, "Allow the bounded attempt to finish.")
        if row.get("tree"):
            try:
                tree = git.verify_tree(p, row)
                if git.head(tree) != row.get("candidate", row["base"]):
                    return result(
                        "branch-moved", row["branch"], "Compare HEAD to the recorded candidate."
                    )
                git.clean(tree)
            except Exception as e:
                return result(
                    "checkout", str(e), "Check worktree list, branch and local edits. Do not reset."
                )
        if state == "blocked":
            if row.get("test", {}).get("exit"):
                return result(
                    "check-failed", row["test"], "Read checks/<sha>.log and reproduce the first failure."
                )
            if row["thread"] and row["thread"][-1].get("repeated"):
                return result(
                    "no-progress", reason, "Change the approach or split the failing criterion."
                )
            if "budget" in reason.lower():
                return result(
                    "context-limit",
                    reason,
                    "Narrow input files or split the issue without dropping criteria.",
                )
            return result("blocked", reason, "Resolve the recorded cause and retry with new evidence.")
        if state == "review":
            if tip == row["candidate"]:
                return result("reconcile", tip, "Record acceptance after checking integration.")
            if tip != row["base"]:
                return result(
                    "stale-base", str(tip), "Refresh the candidate and repeat checks before accepting."
                )
            return result("review", row["candidate"], "Inspect the diff and supply criterion evidence.")
        if p["mode"] == "manual" and not inbox(p, row).exists():
            return result(
                "awaiting-input",
                row.get("transferred", "No external assignment"),
                "Submit the owned file map to the issue inbox.",
            )
        return result("runnable", row["lane"], "Dispatch this lane.")

    for k in p["issues"]:
        explain(k)
    return list(reports.values())


def watch(project, quiet=120, interval=10, seconds=600):
    end = time.monotonic() + seconds
    previous = None
    while True:
        report = {"issues": diagnose(project, quiet), "hooks": hooks(int(time.time()), quiet)}
        signature = [(r["issue"], r["code"]) for r in report["issues"]], len(report["hooks"])
        if signature != previous:
            print(json.dumps(report, ensure_ascii=False), flush=True)
            previous = signature
        if all(r["code"] == "integrated" for r in report["issues"]) or time.monotonic() >= end:
            break
        time.sleep(min(max(interval, 1), max(0, end - time.monotonic())))
