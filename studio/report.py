"""Executive view. Distinguish generated candidates, integrated work and business results."""

from decimal import Decimal

from . import economy, policy, steering
from .core import require, waiting


def brief(p, ledger=None):
    rows = list(p["issues"].values())
    done = [r for r in rows if r["state"] == "done"]
    ready = [r for r in rows if r["state"] == "ready" and not waiting(p, r)]
    reviews = [r for r in rows if r["state"] == "review"]
    blocked = [r for r in rows if r["state"] == "blocked" and not waiting(p, r)]
    active = [r for r in rows if r["state"] == "running"]
    usage = economy.account(p)
    net = None
    if ledger:
        require(
            ledger["project"] == p["id"] and ledger["period"] and ledger["currency"],
            "Use one project, currency and period",
        )
        revenue, costs = [Decimal(str(ledger[k])) for k in ("revenue", "costs")]
        require(revenue.is_finite() and costs.is_finite(), "Invalid ledger")
        net = dict(amount=str(revenue - costs), currency=ledger["currency"], period=ledger["period"])
    if p["mode"] == "mirror":
        human = sum(len(r["human"]) for r in rows)
        parked = sum(len(r["parked"]) for r in rows)
        headline = f"{human} independent checks · {parked} parked tasks"
        action = p.get("verification", {}).get(
            "producer", "Check the upstream producer before dispatch."
        )
        if p.get("holds"):
            hold = p["holds"][0]
            status = (
                "missing"
                if not hold["found"]
                else ", ".join(
                    [
                        name
                        for name, flag in [
                            ("detached", hold["detached"]),
                            ("local edits", hold["dirty"]),
                        ]
                        if flag
                    ]
                )
                or "present"
            )
            action = f"{len(hold['affected'])} tasks depend on worktree {hold['worktree']} ({status}). {hold['next']}"
    elif len(done) == len(rows):
        headline, action = (
            "Integrated locally",
            "All recorded criteria have evidence. No further work scheduled.",
        )
    elif ready and p["mode"] == "manual" and policy.admit(p)["action"] == "skip":
        headline, action = "Waiting for files", policy.admit(p)["reason"]
    elif ready:
        headline, action = "Ready to build", "Run " + ", ".join(r["title"] for r in ready[:3])
    elif active:
        headline, action = "In production", "The coordinator is working on " + active[0]["title"]
    elif blocked:
        headline, action = "Delivery paused", blocked[0]["reason"]
    else:
        headline, action = "Candidate ready", "Verify outstanding criteria on " + reviews[0]["title"]
    return dict(
        id=p["id"],
        headline=headline,
        next=action,
        integrated=len(done),
        total=len(rows),
        runnable=len(ready),
        review=len(reviews),
        blocked=len(blocked) + len(p.get("holds", [])),
        measured_usage=usage,
        admission=policy.admit(p),
        thread_cost=p.get("thread_cost"),
        open_requirements=sum(x["state"] == "open" for x in steering.progress(p)),
        net=net,
        shipped=[r["title"] for r in done],
        forecast=None,
    )
