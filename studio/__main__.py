"""CLI for headless, desktop and container use."""

import argparse
import json
import sys
import time
from pathlib import Path

from . import (
    context,
    engine,
    github,
    gitops,
    intake,
    intent,
    kickback,
    observer,
    policy,
    quality,
    replay,
    report,
    session,
    steering,
)
from .core import (
    create,
    digest,
    home,
    inbox,
    load,
    projects,
    read,
    require,
    save,
    waiting,
)


def summary(p):
    return dict(
        id=p["id"],
        outcome=p["outcome"],
        mode=p["mode"],
        target=p["target"],
        issues=[
            dict(
                id=k,
                state=r["state"],
                waiting=waiting(p, r),
                lane=r["lane"],
                candidate=r.get("candidate"),
                tree=r.get("tree"),
                reason=r["reason"],
            )
            for k, r in p["issues"].items()
        ],
    )


def cli():
    parser = argparse.ArgumentParser(prog="python -m studio", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    s = sub.add_parser("pin")
    s.add_argument("file", type=Path)
    s = sub.add_parser("resolve")
    s.add_argument("session")
    s.add_argument("--follow", type=int, default=0, help="Seconds to wait for the active turn")
    s.add_argument("--after", type=int, default=0, help="Require a turn starting after this line")
    s = sub.add_parser("trace")
    s.add_argument("name")
    s.add_argument("session", type=Path)
    s.add_argument("--mapping", type=Path)
    s = sub.add_parser("steer")
    s.add_argument("project")
    s.add_argument("file", type=Path)
    s.add_argument("--patch", type=Path)
    s.add_argument("--settings", type=Path)
    for name in ("replay", "demo", "hooks", "doctor"):
        sub.add_parser(name)
    for name in ("capture", "init"):
        s = sub.add_parser(name)
        s.add_argument("file", type=Path, help="UTF-8 raw brief or structured plan")
        s.add_argument("--target", type=Path)
        s.add_argument("--settings", type=Path)
        if name == "capture":
            s.add_argument("--force", action="store_true")
        else:
            s.add_argument("--manual", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("project", nargs="?")
    s = sub.add_parser("audit")
    s.add_argument("file", type=Path, nargs="?")
    s = sub.add_parser("kickback")
    s.add_argument("root", type=Path)
    s.add_argument("--test", action="store_true")
    s.add_argument("--thread")
    s = sub.add_parser("release")
    s.add_argument("manifest", type=Path)
    s.add_argument("--watch", type=int, default=0, help="maximum seconds")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=7331)
    for name in (
        "coverage",
        "brief",
        "retro",
        "certify",
        "run",
        "watch",
        "diagnose",
        "trees",
        "handoff",
        "submit",
        "decide",
        "diff",
    ):
        s = sub.add_parser(name)
        s.add_argument("project")
        if name in ("certify", "handoff", "submit", "decide", "diff"):
            s.add_argument("issue")
        if name == "brief":
            s.add_argument("--ledger", type=Path)
        if name == "certify":
            s.add_argument("sha")
            s.add_argument("settings", type=Path)
        if name == "submit":
            s.add_argument("file", type=Path)
        if name == "decide":
            s.add_argument("decision", choices="accept park retry reject retire refresh".split())
            s.add_argument("--sha", default="")
            s.add_argument("--note", default="")
            s.add_argument("--evidence", action="append", default=[])
        if name == "run":
            s.add_argument("--jobs", type=int, default=3)
            s.add_argument("--limit", type=int, default=8)
        if name == "watch":
            s.add_argument("--seconds", type=int, default=600)
            s.add_argument("--quiet", type=int, default=120)
    a = parser.parse_args()
    action = a.action
    if action == "pin":
        return {"file": str(a.file.resolve()), "sha256": digest(a.file.read_text(encoding="utf-8-sig"))}
    if action == "resolve":
        return session.export(a.session, a.follow, a.after)
    if action == "replay":
        return replay.replay()
    if action == "trace":
        record = intent.capture(a.name, intent.messages(a.session))
        if a.mapping:
            record = intent.reconcile(a.name, load(a.mapping))
        out = home() / "intent" / (a.name + ".md")
        out.write_text(intent.markdown(record), encoding="utf-8")
        return dict(intent.view(record), file=str(out))
    if action == "coverage":
        return steering.progress(read(a.project))
    if action == "steer":
        p = steering.apply(
            a.project,
            a.file.read_text(encoding="utf-8-sig"),
            load(a.patch) if a.patch else None,
            load(a.settings).get("contracts") if a.settings else None,
        )
        return summary(p)
    if action == "serve":
        from .web import serve

        return serve(a.port)
    if action == "doctor":
        import shutil

        return dict(
            python=sys.version.split()[0],
            git=shutil.which("git"),
            codex=shutil.which("codex"),
            storage=str(home()),
            hooks=observer.hooks(int(time.time()), 120),
        )
    if action == "hooks":
        return {"configuration": str(observer.hook_config())}
    if action == "audit":
        return context.audit(a.file) if a.file else context.latest()
    if action == "release":
        return github.release(load(a.manifest), a.watch)
    if action == "status":
        return read(a.project) if a.project else [summary(p) for p in projects()]
    if action == "demo":
        return summary(intake.demo())
    if action == "kickback":
        return report.brief(kickback.sync(a.root, a.test, a.thread))
    if action in ("capture", "init"):
        settings = load(a.settings) if a.settings else {}
        require("_pulse" not in settings, "Reserved key")
        if action == "capture":
            return summary(
                intake.capture(a.file.read_text(encoding="utf-8-sig"), settings, a.target, a.force)
            )
        return summary(
            create(
                load(a.file), target=a.target, mode="manual" if a.manual else "codex", settings=settings
            )
        )
    if action == "brief":
        return report.brief(read(a.project), load(a.ledger) if a.ledger else None)
    if action == "retro":
        return quality.retrospective(read(a.project))
    if action == "certify":
        return summary(engine.certify(a.project, a.issue, a.sha, load(a.settings)))
    if action == "run":
        return summary(engine.run(a.project, a.limit, a.jobs))
    if action == "diagnose":
        return observer.diagnose(a.project)
    if action == "watch":
        return observer.watch(a.project, a.quiet, seconds=a.seconds)
    if action == "trees":
        return gitops.inventory(read(a.project))
    if action == "decide":
        return summary(engine.decide(a.project, a.issue, a.decision, a.sha, a.note, a.evidence))
    p = read(a.project)
    row = p["issues"][a.issue]
    if action == "handoff":
        return policy.transfer(p, row) or {"action": "skip", "reason": "No new eligible transfer"}
    if action == "diff":
        tree = gitops.verify_tree(p, row)
        print(gitops.git(tree, "diff", "--no-ext-diff", row["base"], row["candidate"]))
        return
    if action == "submit":
        require(p["mode"] == "manual" and row["state"] in ("ready", "blocked"), "Not accepting input")
        files = load(a.file)
        gitops.inspect_files(row, files)
        save(inbox(p, row), files)
        return {"received": list(files)}


if __name__ == "__main__":
    try:
        result = cli()
        if result is not None:
            print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, KeyError, OSError, TypeError) as e:
        print(f"studio: {e}", file=sys.stderr)
        sys.exit(2)
