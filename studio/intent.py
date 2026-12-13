"""Trace source clauses to evidence. Never infer coverage from a closed task alone."""

import json
from pathlib import Path

from .core import home, key, load, lock, require, save


def messages(session):
    """Only explicit user text from the selected local session. No transcripts are uploaded."""
    from .session import delegation

    result = []
    with Path(session).open("rb") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or not isinstance(entry.get("payload"), dict):
                continue
            p = entry["payload"]
            incoming = delegation(p)
            if entry.get("type") == "response_item" and incoming is not None:
                result.append(incoming)
                continue
            if (
                entry.get("type") != "response_item"
                or p.get("role") != "user"
                or p.get("type") != "message"
            ):
                continue
            texts = [
                part["text"]
                for part in p.get("content", [])
                if part.get("type") == "input_text"
                and not part["text"].lstrip().startswith(("<environment_context>", "<turn_aborted>"))
            ]
            if texts:
                result.append("\n".join(texts))
    return result


def clauses(raw):
    return [s.strip() for s in raw.splitlines() if s.strip()]


def capture(name, texts):
    path = home() / "intent" / (key(name) + ".json")
    with lock(path.with_suffix(".lock")):
        record = load(path) if path.exists() else dict(messages=[], items={})
        previous = record["messages"]
        require(
            texts[: len(previous)] == previous,
            "Source diverged. Preserve this history under a separate ID.",
        )
        for n, text in enumerate(texts[len(previous) :], len(previous) + 1):
            for i, line in enumerate(clauses(text), 1):
                record["items"][f"{n}.{i}"] = dict(source=line, state="unmapped", claims=[])
        record["messages"] = texts
        save(path, record)
        return record


def reconcile(name, mapping):
    path = home() / "intent" / (key(name) + ".json")
    with lock(path.with_suffix(".lock")):
        record = load(path)
        for ref, claims in mapping.items():
            item = record["items"][ref]
            require(claims, "Empty mapping")
            for c in claims:
                require(
                    c.get("requirement")
                    and c.get("next")
                    and c.get("state") in ("verified", "partial", "open", "bounded"),
                    "Missing requirement, status or next step",
                )
                if c["state"] == "verified":
                    require(c.get("evidence"), "No evidence")
            item.update(
                claims=claims,
                state="verified" if all(c["state"] == "verified" for c in claims) else "gap",
            )
        save(path, record)
        return record


def view(record):
    claims = [claim for item in record["items"].values() for claim in item["claims"]]
    return dict(
        messages=len(record["messages"]),
        lines=len(record["items"]),
        requirements=len(claims),
        verified=sum(c["state"] == "verified" for c in claims),
        unmapped=[k for k, item in record["items"].items() if not item["claims"]],
        gaps=[c for c in claims if c["state"] != "verified"],
    )


def markdown(record):
    stats = view(record)
    lines = [
        "# Delivery audit",
        "",
        f"{stats['messages']} user messages · {stats['lines']} source lines · "
        f"{stats['verified']} of {stats['requirements']} claims verified · {len(stats['unmapped'])} unmapped",
        "",
        "## What remains",
        "",
    ]
    for c in stats["gaps"]:
        lines += [f"- **{c['requirement']}** · {c['next']}"]
    for ref, item in record["items"].items():
        lines += ["", f"## {ref} · {item['state']}", "", "> " + item["source"], ""]
        for c in item["claims"]:
            lines += [
                f"- **{c['requirement']}** · {c['state']}",
                "  " + c.get("evidence", ""),
                "  " + c["next"],
            ]
    return "\n".join(lines) + "\n"
