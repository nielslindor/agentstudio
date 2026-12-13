"""Machine evidence is configured outside model output, one rule per criterion."""

import json
import time

from . import gitops
from .core import digest, encode, require


def proofs(row, rules):
    require(
        isinstance(rules, list) and len(rules) == len(row["criteria"]),
        "A trusted rule is needed for every criterion",
    )
    from pathlib import Path

    files = gitops.sources(Path(row["tree"]), row["files"])
    result = []
    for criterion, rule in zip(row["criteria"], rules):
        require(rule["criterion"] == criterion, "Criterion changed. Update the trusted contract.")
        kind = rule["kind"]
        if kind == "command":
            test = row.get("test", {})
            require(
                test.get("sha") == row["candidate"] and test.get("exit") == 0,
                "No passing trusted command for this exact commit",
            )
        elif kind == "human":
            return []
        else:
            text = files[rule["file"]]
            expected = rule["value"]
            if kind == "contains":
                passed = bool(expected) and expected in text
            elif kind == "equal":
                passed = text == expected
            elif kind == "json":
                passed = encode(json.loads(text)) == encode(expected)
            else:
                raise ValueError("Unsupported rule")
            require(passed, "Contract failed. " + criterion)
        result.append(
            dict(criterion=criterion, check=kind, rule=digest(encode(rule)), sha=row["candidate"])
        )
    return result


def retrospective(p):
    waits, opened, causes = [], {}, {}
    for e in p["events"]:
        k, action = e["issue"], e["action"]
        if action in ("review", "blocked"):
            opened[k] = (e["at"], action)
        elif action in ("accept", "auto-integrated", "reject", "retry") and k in opened:
            start, why = opened.pop(k)
            waits.append(dict(issue=k, seconds=e["at"] - start, gate=why, decision=action))
    now = int(time.time())
    for k, (start, why) in opened.items():
        waits.append(dict(issue=k, seconds=now - start, gate=why, decision="pending"))
    for k, r in p["issues"].items():
        if r["state"] == "blocked" or r["attempts"] > 1:
            causes[k] = r["reason"] or "Inspect earlier check events"
    accepted = [x for x in waits if x["decision"] == "accept"]
    return dict(
        gates=sorted(waits, key=lambda x: -x["seconds"]),
        investigate=causes,
        questions=[
            dict(
                issue=x["issue"],
                criteria=p["issues"][x["issue"]]["criteria"],
                question="Which observation could become a repeatable check? Keep subjective review.",
            )
            for x in accepted
            if p["issues"][x["issue"]]["attempts"] == 1
        ],
        integrated=sum(r["state"] == "done" for r in p["issues"].values()),
        attempts=sum(r["attempts"] for r in p["issues"].values()),
    )
