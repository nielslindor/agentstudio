"""Executive view. Distinguish generated candidates, integrated work and business results."""
from decimal import Decimal
from .core import waiting, require


def brief(p, ledger=None):
    rows = list(p["issues"].values())
    done = [r for r in rows if r["state"] == "done"]
    ready = [r for r in rows if r["state"] == "ready" and not waiting(p, r)]
    reviews = [r for r in rows if r["state"] == "review"]
    blocked = [r for r in rows if r["state"] == "blocked" and not waiting(p, r)]
    active = [r for r in rows if r["state"] == "running"]
    calls = [e for row in rows for e in row["thread"] if e.get("usage")]
    if p.get("intake") and p["intake"] not in calls:
        calls.append(p["intake"])
    totals = {k: sum((e.get("usage") or {}).get(k, 0) for e in calls)
              for k in ("input_tokens", "cached_input_tokens", "output_tokens")}
    net = None
    if ledger:
        require(ledger["project"] == p["id"] and ledger["period"] and ledger["currency"],
                "Use one project, currency and period")
        revenue, costs = [Decimal(str(ledger[k])) for k in ("revenue", "costs")]
        require(revenue.is_finite() and costs.is_finite(), "Invalid ledger")
        net = dict(amount=str(revenue-costs), currency=ledger["currency"], period=ledger["period"])
    if p["mode"] == "mirror":
        human = sum(len(r["human"]) for r in rows)
        parked = sum(len(r["parked"]) for r in rows)
        headline = f"{human} independent checks · {parked} parked tasks"
        action = p.get("verification", {}).get("producer", "Check the upstream producer before dispatch.")
        if p.get("holds"):
            hold = p["holds"][0]
            status = "missing" if not hold["found"] else ", ".join(
                [name for name, flag in [("detached", hold["detached"]), ("local edits", hold["dirty"])] if flag]) or "present"
            action = f"{len(hold['affected'])} tasks depend on worktree {hold['worktree']} ({status}). {hold['next']}"
    elif len(done) == len(rows):
        headline, action = "Integrated locally", "All recorded criteria have evidence. No further work scheduled."
    elif ready:
        headline, action = "Ready to build", "Run " + ", ".join(r["title"] for r in ready[:3])
    elif active:
        headline, action = "In production", "The coordinator is working on " + active[0]["title"]
    elif blocked:
        headline, action = "Delivery paused", blocked[0]["reason"]
    else:
        headline, action = "Candidate ready", "Verify outstanding criteria on " + reviews[0]["title"]
    return dict(headline=headline, next=action, integrated=len(done), total=len(rows), runnable=len(ready),
                review=len(reviews), blocked=len(blocked) + len(p.get("holds", [])), measured_usage=totals if calls else None, net=net,
                shipped=[r["title"] for r in done], forecast=None)
