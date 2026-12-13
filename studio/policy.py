"""Work eligibility, ownership changes and role selection. No model or Git execution."""

from .core import digest, encode, inbox, location, waiting


def eligible(p, row):
    return p["mode"] != "mirror" and row["state"] == "ready" and not waiting(p, row)


def transfer(p, row):
    """Offer a handoff only to an explicit external owner with an actionable delta."""
    if not eligible(p, row) or p["mode"] != "manual" or inbox(p, row).exists():
        return None
    recipient = p["settings"].get("owners", {}).get(row["lane"])
    if not recipient:
        return None
    deps = {k: p["issues"][k].get("candidate") for k in row["needs"]}
    if not all(deps.values()):
        return None
    request = dict(
        issue=row["id"],
        to=recipient,
        decision="Supply the listed files against the criteria",
        dependencies=deps,
        criteria=row["criteria"],
        files=row["files"],
        title=row["title"],
        outcome=p["outcome"],
        instructions=p["instructions"],
        feedback=row["reason"][:1200],
        revision=row.get("revision", 1),
    )
    signature = digest(encode(request))
    if signature == row.get("transferred"):
        return None
    return dict(request, signature=signature)


def admit(p):
    """External producers have exclusive ownership. A queued dependency is not a reason to run."""
    ready = [k for k, r in p["issues"].items() if eligible(p, r)]
    if p["mode"] == "mirror":
        reason = p.get("verification", {}).get("producer", "Upstream producer owns dispatch")
        return dict(
            action="skip",
            calls=0,
            reason=reason,
            resume=False,
            next="Wait for a new upstream assignment.",
        )
    if not ready:
        return dict(
            action="skip",
            calls=0,
            reason="No independent ready work.",
            resume=False,
            next="Recheck only on a changed dependency, correction or evidence.",
        )
    if p["mode"] == "manual" and all(not inbox(p, p["issues"][k]).exists() for k in ready):
        if not any(transfer(p, p["issues"][k]) for k in ready):
            return dict(
                action="skip", calls=0, resume=False, reason="Awaiting external input. No new handoff."
            )
        return dict(
            action="transfer",
            calls=0,
            resume=False,
            reason="A new assignment has an explicit recipient.",
        )
    if p["mode"] in ("manual", "demo"):
        return dict(
            action="local", calls=0, ready=ready, reason="Deterministic inputs available.", resume=False
        )
    return dict(
        action="evaluate",
        ready=ready,
        resume=False,
        reason="Evaluate eligible work against available evidence.",
    )


def route(p, row, data):
    """Spend on a critic only when it provides an additional decision."""
    from .context import policy

    decision = policy(p, row)
    settings = p["settings"]
    contracts = settings.get("contracts", {}).get(row["id"])
    direct = row.get("draft") and row["attempts"] == 1
    text = all(x.endswith((".md", ".txt")) for x in row["files"])
    independent = (
        text
        and not contracts
        and settings.get("text_review", True)
        and str(location(p["id"]) / "output") == p["target"]
    )
    if p["mode"] != "codex":
        decision.update(critic=False, reason="local checks")
    elif settings.get("critic") == "always" or decision["recent_rejection"]:
        decision.update(critic=True, reason="explicit review or recent rejection")
    elif contracts and all(x["kind"] != "human" for x in contracts):
        decision.update(critic=False, reason="trusted checks cover scope")
    elif independent:
        decision.update(critic=True, reason="independent text acceptance")
    elif direct:
        decision.update(critic=False, reason="direct draft")
    elif decision["mean_input"] > settings.get("role_input_warning", 24000) and decision["samples"] >= 2:
        decision.update(critic=False, reason="costly optional review; retain verification gate")
    decision.update(
        inherited_thread=False,
        packet_chars=len(encode(data)),
        maker=bool(p["mode"] == "codex" and not direct),
    )
    return decision
