"""A deterministic end-to-end rehearsal. No model, network or credentials."""

from pathlib import Path

from . import engine, gitops, observer, steering
from .core import create, event, inbox, read, require, save


def replay():
    raw = (
        "Need the meeting time in a file, 8 please.\n"
        "Oh and a separate packing list, just boots.\n"
        "A map might be nice later."
    )

    def task(name, criterion):
        return dict(
            id=name,
            title=name.capitalize(),
            lane=name,
            files=[name + ".txt"],
            criteria=[criterion],
            needs=[],
        )

    def binding(n, name, test, kind="requirement"):
        return dict(line=n, kind=kind, issue=name, criterion=test)

    def rule(key, criterion, value):
        return [dict(criterion=criterion, kind="equal", file=key + ".txt", value=value)]

    spec = dict(
        outcome="One time and one packing list",
        instructions="Use separate files",
        thoughts="Maybe a map later",
        issues=[task("time", "08:00"), task("pack", "Boots")],
    )
    settings = dict(
        contracts={"time": rule("time", "08:00", "08:00\n"), "pack": rule("pack", "Boots", "Boots\n")}
    )
    p = create(spec, raw, mode="manual", settings=settings)
    uid = p["id"]
    links = [binding(1, "time", "08:00"), binding(2, "pack", "Boots"), binding(3, "", "", "thought")]
    try:
        steering.bind(raw, links[:2], p["issues"])
    except ValueError:
        pass
    else:
        raise ValueError("Missing line was silently dropped")
    p["trace"] = steering.bind(raw, links, p["issues"])
    event(p, "mapped")
    engine.decide(uid, "time", "park", note="Time unconfirmed. Verify against the organizer.")
    save(inbox(p, p["issues"]["pack"]), {"pack.txt": "Boots\n"})
    engine.run(uid)
    p = read(uid)
    pack = p["issues"]["pack"].get("candidate")
    require(pack and p["issues"]["pack"]["state"] == "done", "Independent work stalled")
    require(any(x["code"] == "blocked" for x in observer.diagnose(uid)), "Missing hold")
    engine.decide(uid, "time", "retry", note="Organizer confirmed 08:00")
    save(inbox(p, p["issues"]["time"]), {"time.txt": "08:00\n"})
    p = engine.run(uid)
    old = p["issues"]["time"].get("candidate")
    require(old and p["issues"]["time"]["state"] == "done", "Initial delivery failed")
    correction = "Actually move it to 9, leave the packing list alone."
    patch = dict(changes=[dict(binding(1, "time", "09:00"), replaces="08:00")], additions=[])
    p = steering.apply(uid, correction, patch, {"time": rule("time", "09:00", "09:00\n")})
    require(
        p["issues"]["pack"]["candidate"] == pack and p["issues"]["time"]["state"] == "ready",
        "Incorrect invalidation",
    )
    require(
        [x["state"] for x in steering.progress(p)] == ["superseded", "covered", "optional", "open"],
        "Stale evidence",
    )
    save(inbox(p, p["issues"]["time"]), {"time.txt": "09:00\n"})
    p = engine.run(uid)
    require(p["issues"]["time"].get("candidate") not in (old, None), "Reused stale proof")
    files = gitops.sources(Path(p["target"]), ["time.txt", "pack.txt"])
    require(files == {"time.txt": "09:00\n", "pack.txt": "Boots\n"}, "Output mismatch")
    require(all(x["state"] != "open" for x in steering.progress(p)), "Open source links")
    tip = gitops.head(p["target"])
    engine.run(uid)
    require(tip == gitops.head(p["target"]), "Idle run generated churn")
    return dict(
        project=uid,
        target=p["target"],
        result=files,
        verified=[
            "unmapped line rejected",
            "blocked lane isolated",
            "recovery after reload",
            "old proof superseded",
            "unaffected commit preserved",
            "corrected output",
            "idle rerun made no commit",
        ],
    )
