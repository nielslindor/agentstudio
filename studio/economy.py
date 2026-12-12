"""Admission control. Decide whether work exists before choosing a model."""

from .core import load, location
from .session import locate, resolve


def assess(report, limit=32000):
    turns = [t for t in report["turns"] if t["requests"]]
    if not turns:
        return dict(pressure="unknown", reason="No request-level telemetry. Do not estimate price.")
    last = turns[-1]
    u = last["usage"]
    first = last.get("first_input") or 0
    cached = last.get("first_cached")
    cold = first - cached if cached is not None else None
    peak = max(first, last.get("last_input") or 0)
    high = peak > limit
    previous = turns[-2].get("last_input") if len(turns) > 1 else None
    return dict(
        pressure="high" if high else "ordinary",
        turn=last["number"],
        requests=last["requests"],
        reason="Prior context exceeds the configured threshold."
        if high
        else "Within the configured threshold.",
        threshold=limit,
        first_input=first,
        first_cached=cached,
        cold_start=cold,
        previous_last_input=previous,
        last_input=last.get("last_input"),
        turn_input=u.get("input_tokens"),
        turn_cached=u.get("cached_input_tokens"),
        turn_uncached=u.get("uncached_input"),
        turn_output=u.get("output_tokens"),
        recorded_edits=last["counts"].get("event_msg.item_completed.FileChange", 0),
        actual_price=None,
    )


def inspect_thread(source, limit=32000):
    return assess(resolve(locate(source)), limit)


def account(p):
    """Report spend at every dispatch, including rejected and superseded attempts."""
    rows = list(p["issues"].values())
    for file in (location(p["id"]) / "history").glob("before-*.json"):
        rows.extend(load(file).values())
    calls = [x for r in rows for x in r.get("thread", []) if x.get("usage")]
    calls.extend(x["meta"] for x in p.get("revisions", []) if x.get("meta", {}).get("usage"))
    if p.get("intake", {}).get("usage") and p["intake"] not in calls:
        calls.append(p["intake"])
    if not calls:
        return None
    result = {
        k: sum(c["usage"].get(k, 0) for c in calls)
        for k in ("input_tokens", "cached_input_tokens", "output_tokens")
    }
    result["uncached_input"] = max(0, result["input_tokens"] - result["cached_input_tokens"])
    result["requests_recorded"] = len(calls)
    result["price"] = None
    return result
