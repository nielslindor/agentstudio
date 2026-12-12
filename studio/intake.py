"""Choose the smallest useful route before scheduling work."""

from . import agents, gitops, steering
from .core import (
    create,
    digest,
    encode,
    event,
    location,
    projects,
    require,
    save,
    validate,
)

ROUTE = agents.obj(
    plan=agents.PLAN,
    bindings=steering.BINDINGS,
    draft=agents.array(agents.obj(path=agents.TEXT, content=agents.TEXT)),
)
agents.ROLES["intake"] = (
    ROUTE,
    agents.ROLES["planner"][1] + " For a small self-contained text or "
    "code deliverable, produce one issue AND complete draft files now. For a question give the answer "
    "as a single answer.md draft. If complex, uncertain, multi-owner or dependent on existing code, "
    "leave draft empty. Do not invent project facts. Avoid busywork, speculative tasks and unnecessary files."
    + steering.GUIDE,
)


def capture(raw, settings=None, target=None, force=False):
    settings = settings or {}
    require(raw.strip(), "Write the outcome you want")
    gitops.scan(raw)
    fingerprint = digest(encode([raw.strip(), settings, str(target)]))
    if not force:
        match = next((p for p in projects() if p.get("request") == fingerprint), None)
        if match:
            return match
    result, meta = agents.invoke(
        "intake", {"brain_dump": steering.numbered(raw), "existing_project": bool(target)}, settings
    )
    plan, draft = result["plan"], [] if target else result["draft"]
    trace = steering.bind(raw, result["bindings"], {r["id"]: r for r in plan["issues"]})
    require(any(x["kind"] != "thought" for x in trace), "No actionable requirements")
    mapped = {(x["issue"], x["criterion"]) for x in trace}
    require(
        all((r["id"], c) in mapped for r in plan["issues"] for c in r["criteria"]),
        "Unattributed scope. Every criterion must trace to supplied input.",
    )
    validate(plan)
    p = create(plan, raw, target, settings=settings)
    p.update(request=fingerprint, intake=meta, trace=trace)
    route = "lanes"
    if draft and len(plan["issues"]) == 1:
        row = next(iter(p["issues"].values()))
        files = {f["path"]: f["content"] for f in draft}
        try:
            gitops.inspect_files(row, files)
        except (ValueError, SyntaxError):
            row["reason"] = "First draft did not meet file checks. Produce a complete replacement."
        else:
            save(location(p["id"]) / "draft.json", files)
            row["draft"] = True
            route = "direct"
    event(p, route)
    return p


def demo():
    p = create(
        dict(
            outcome="Field notes / launch kit",
            instructions="Bring a notebook and a pencil. Meet at the north gate at dawn.",
            thoughts="A map could help in a later edition.",
            issues=[
                dict(
                    id="invite",
                    title="Walk invitation",
                    lane="editorial",
                    files=["invite.md"],
                    needs=[],
                    criteria=["List the meeting point and time."],
                ),
                dict(
                    id="pack",
                    title="Packing list",
                    lane="logistics",
                    files=["pack.md"],
                    needs=[],
                    criteria=["Name both supplies."],
                ),
                dict(
                    id="guide",
                    title="Pocket guide",
                    lane="editorial",
                    files=["guide.md"],
                    needs=["invite", "pack"],
                    criteria=["Include the place, time and supplies."],
                ),
            ],
        ),
        mode="demo",
    )

    p["settings"]["contracts"] = {
        key: [
            dict(
                criterion=row["criteria"][0],
                kind="contains",
                file=row["files"][0],
                value=p["instructions"],
            )
        ]
        for key, row in p["issues"].items()
    }
    event(p, "demo contracts")
    return p
