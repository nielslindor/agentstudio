"""A read-only bridge to KICKBACK's existing director. No production dispatch."""
import json
import subprocess
import sys
from pathlib import Path

from .core import create, digest, encode, event, load, location, lock, projects, read, require, save


def snapshot(root):
    root = Path(root).resolve()
    require((root / "sbox-game.sbproj").is_file() and (root / "Assets/scenes/amsterdam.scene").is_file(),
            "Choose the Amsterdam project root, not a nested template")
    tickets = load(root / "Studio/Tickets.json")
    work = load(root / "Studio/Dispatch.json")
    ids = {x["id"] for x in tickets}
    require(len(ids) == len(tickets) and all(t["ticket"] in ids for t in work), "Unknown or duplicate ticket")
    require(len({x["id"] for x in work}) == len(work), "Duplicate task")
    rows = []
    for t in tickets:
        rows.append(dict(id=t["id"].lower(), title=t["title"], lane=t["owner"], criteria=t["criteria"],
                         needs=[x.lower() for x in t["requires"]], files=[t["id"] + ".md"]))
    plan = dict(outcome="KICKBACK / Amsterdam", instructions="Use the upstream producer and independent QA. "
                "A PS1 game that tried to look realistic.", thoughts="Read-only evidence and retest map.", issues=rows)
    return plan, tickets, work


def sync(root, test=False):
    root = Path(root).resolve()
    plan, tickets, work = snapshot(root)
    fingerprint = digest(encode([tickets, work]))
    report = {}
    if test:
        for key, args in [("producer", ["tools/studio.py", "--brief"]),
                          ("suite", ["-m", "unittest", "discover", "-s", "tools", "-p", "test_studio.py"])]:
            proc = subprocess.run([sys.executable, "-B", *args], cwd=root,
                                  capture_output=True, timeout=90)
            require(proc.returncode == 0, "Upstream " + key + " failed. Snapshot not applied.")
            report[key] = (proc.stdout + proc.stderr).decode(errors="replace").strip()[-800:]
        require("Ran " in report["suite"] and "OK" in report["suite"], "No producer tests found")
        require(digest(encode(snapshot(root)[1:])) == fingerprint, "Board changed during verification")
    found = next((p for p in projects() if p["mode"] == "mirror" and p["target"] == str(root)), None)
    if found:
        from .core import validate
        validate(plan)
        p = found
    else:
        p = create(plan, target=root, mode="mirror")
    with lock(location(p["id"]) / "lease"):
        if p.get("fingerprint") == fingerprint and (not test or p.get("verification") == report):
            return p
        p.update(fingerprint=fingerprint, verification=report, issues={})
        for row, ticket in zip(plan["issues"], tickets):
            tasks = [x for x in work if x["ticket"] == ticket["id"]]
            human = [x for x in tasks if x.get("human")]
            parked = [x for x in tasks if x.get("parked")]
            delivered = [x for x in tasks if x.get("evidence")]
            row.update(upstream=ticket["state"], state="done" if ticket["state"] == "Done" else
                       "review" if human or ticket["state"] == "Review" else "blocked",
                       reason=ticket["next"], thread=[], attempts=0, human=human, parked=parked,
                       delivered=len(delivered), tasks=len(tasks), branch="", files=[])
            p["issues"][row["id"]] = row
        save(location(p["id"]) / "snapshots" / (fingerprint + ".json"),
             dict(tickets=tickets, dispatch=work, verification=report))
        event(p, "verified mirror" if test else "read-only snapshot", fingerprint=fingerprint)
        return p
