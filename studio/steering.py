"""Bind every input line to observable criteria and invalidate only affected work."""

from . import agents, gitops
from .core import (
    event,
    location,
    lock,
    read,
    require,
    save,
    validate,
)
from .intent import clauses

TEXT = agents.TEXT
LINK = agents.obj(line={"type": "integer"}, kind=TEXT, issue=TEXT, criterion=TEXT)
BINDINGS = agents.array(LINK)
CHANGE = agents.obj(line={"type": "integer"}, kind=TEXT, issue=TEXT, criterion=TEXT, replaces=TEXT)
PATCH = agents.obj(changes=agents.array(CHANGE), additions=agents.PLAN["properties"]["issues"])
GUIDE = (
    " Account for every numbered user line, numbered starting at 1. Split compound requests "
    "into separate bindings. kind is requirement, instruction or thought. For requirements and "
    "instructions, issue is an exact issue id and criterion is an exact criterion from that issue. "
    "Only optional ideas are thoughts with empty issue and criterion."
)
agents.ROLES["steer"] = (
    PATCH,
    "Interpret follow-up steering as an incremental change to the supplied "
    "work. Never regenerate unrelated work. For a new deliverable use additions with fresh IDs and unique "
    "paths. For existing work put the new testable criterion directly into changes. Use replaces only for "
    "an explicit correction, copying the entire obsolete criterion exactly, otherwise an empty string. "
    "Do not turn speculation, questions or examples into requested changes. "
    "Apply broad operating constraints to every affected issue. Do not lose earlier requirements."
    + GUIDE,
)


def numbered(raw):
    return [{"line": n, "text": text} for n, text in enumerate(clauses(raw), 1)]


def bind(raw, links, issues, revision=1):
    lines = clauses(raw)
    require(
        lines and {x["line"] for x in links} == set(range(1, len(lines) + 1)),
        "Unmapped input. Cover every source line before dispatch.",
    )
    bound = []
    for link in links:
        k, criterion, kind = link["issue"], link["criterion"], link["kind"]
        require(kind in ("requirement", "instruction", "thought"), "Unknown intent category")
        if kind == "thought":
            require(not k and not criterion, "Thoughts must be separate from acceptance")
        else:
            require(
                k in issues and criterion in issues[k]["criteria"], "Link to an exact owned criterion"
            )
        bound.append(dict(source=lines[link["line"] - 1], revision=revision, **link))
    return bound


def progress(p):
    rows = []
    for link in p.get("trace", []):
        state = (
            "superseded"
            if link.get("superseded")
            else "optional"
            if link["kind"] == "thought"
            else "open"
        )
        row = p["issues"].get(link["issue"])
        sha = None
        if state == "open" and row and row["state"] == "done" and link["criterion"] in row["criteria"]:
            i = row["criteria"].index(link["criterion"])
            if len(row.get("evidence", [])) > i and row["evidence"][i] and row.get("candidate"):
                state, sha = "covered", row["candidate"]
        rows.append(dict(link, state=state, sha=sha))
    return rows


def apply(project, raw, patch=None, contracts=None):
    """Serialize revisions with dispatch. A superseded candidate cannot be accepted."""
    require(raw.strip(), "Empty follow-up")
    gitops.scan(raw)
    with lock(location(project) / "lease"):
        p = read(project)
        require(p["mode"] != "mirror", "Steer the upstream producer")
        require(
            all(r["state"] != "running" for r in p["issues"].values()), "Recover interrupted lanes first"
        )
        if p.get("revisions") and p["revisions"][-1]["raw"] == raw:
            return p
        revision = len(p.get("revisions", [])) + 2
        fields = ("id", "lane", "title", "needs", "criteria", "files")
        rows = {k: {f: r[f] for f in fields} for k, r in p["issues"].items()}
        meta = {}
        if patch is None:
            patch, meta = agents.invoke(
                "steer",
                dict(
                    outcome=p["outcome"],
                    instructions=p["instructions"],
                    current=rows,
                    follow_up=numbered(raw),
                ),
                p["settings"],
            )
        additions = {key["id"] for key in patch["additions"]}
        require(
            not additions.intersection(rows) and len(additions) == len(patch["additions"]),
            "Duplicate issue",
        )
        for add in patch["additions"]:
            rows[add["id"]] = {f: add[f] for f in fields}
        affected = set(additions)
        for link in patch["changes"]:
            if link["kind"] == "thought":
                continue
            k, criterion, old = link["issue"], link["criterion"], link["replaces"]
            require(k in rows and criterion.strip(), "Missing issue or testable outcome")
            criteria = list(rows[k]["criteria"])
            if old:
                require(
                    old in criteria and old != criterion,
                    "Correction must identify an obsolete criterion",
                )
                criteria.remove(old)
                for previous in p.get("trace", []):
                    if (
                        previous["issue"] == k
                        and previous["criterion"] == old
                        and not previous.get("superseded")
                    ):
                        previous["superseded"] = revision
            if criterion not in criteria:
                criteria.append(criterion)
                affected.add(k)
            if old:
                affected.add(k)
            rows[k]["criteria"] = criteria
        require(additions <= {x["issue"] for x in patch["changes"]}, "Unrequested new work")
        trace = bind(raw, patch["changes"], rows, revision)
        mapped = {(x["issue"], x["criterion"]) for x in trace}
        require(
            all((k, c) in mapped for k in additions for c in rows[k]["criteria"]),
            "New scope must be attributable to supplied input",
        )
        validate(
            dict(
                outcome=p["outcome"],
                instructions=p["instructions"],
                thoughts=p["thoughts"],
                issues=list(rows.values()),
            )
        )
        while True:
            expanded = affected | {k for k, r in rows.items() if affected.intersection(r["needs"])}
            if expanded == affected:
                break
            affected = expanded
        archive = {}
        for k in sorted(affected):
            old = p["issues"].get(k)
            if old:
                archive[k] = old
                if old["criteria"] != rows[k]["criteria"]:
                    p["settings"].get("contracts", {}).pop(k, None)
            p["issues"][k] = dict(
                rows[k],
                state="ready",
                attempts=0,
                thread=[],
                reason="",
                revision=revision,
                branch=f"studio/{project}/{k}-v{revision}",
            )
        if contracts:
            require(set(contracts) <= affected, "Only revise checks in changed scope")
            p["settings"].setdefault("contracts", {}).update(contracts)
        save(location(project) / "history" / f"before-{revision}.json", archive)
        p.setdefault("trace", []).extend(trace)
        p.setdefault("revisions", []).append(
            dict(raw=raw, revision=revision, affected=sorted(affected), meta=meta)
        )
        event(p, "steering", revision=revision, affected=sorted(affected))
        return p
