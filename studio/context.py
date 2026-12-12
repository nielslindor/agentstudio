"""Read local session envelopes. Never return transcripts or raw tool names."""

import json
import os
from collections import Counter
from pathlib import Path

from .core import digest, encode, home, load, lock, require, save


def audit(file):
    counts = Counter()
    declarations = set()
    usages, legacy, models = [], [], set()
    window = 0
    with Path(file).open("rb") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                counts["incomplete_lines"] += 1
                continue
            if not isinstance(entry, dict) or not isinstance(entry.get("payload"), dict):
                continue
            p = entry["payload"]
            kind = entry.get("type")
            if kind == "turn_context":
                counts["turns"] += 1
                if isinstance(p.get("model"), str):
                    models.add(p["model"])
            if kind == "compacted":
                counts["compactions"] += 1
            if kind == "response_item":
                t = p.get("type", "")
                if t == "additional_tools":
                    signature = digest(encode(p.get("tools")))
                    counts["tool_catalog_events"] += 1
                    counts["repeated_catalogs"] += int(signature in declarations)
                    counts["catalog_bytes"] += len(line)
                    declarations.add(signature)
                if t.endswith("call_output"):
                    counts["tool_result_bytes"] += len(line)
                    counts["tool_results"] += 1
                    counts["largest_result_bytes"] = max(counts["largest_result_bytes"], len(line))
                if t == "message" and p.get("role") == "developer":
                    counts["developer_record_bytes"] += len(line)
            if kind == "token_usage_record" and p.get("usage"):
                usages.append(p["usage"])
            if kind == "event_msg" and p.get("type") == "token_count":
                info = p.get("info") or {}
                window = info.get("model_context_window") or window
                if info.get("last_token_usage"):
                    legacy.append(info["last_token_usage"])
    records = usages or legacy
    for field in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"):
        counts[field] = sum(r.get(field, 0) or 0 for r in records)
    counts["uncached_input"] = max(0, counts["input_tokens"] - counts["cached_input_tokens"])
    last = records[-1].get("input_tokens", 0) if records else 0
    advice = []
    if counts["repeated_catalogs"]:
        advice.append(
            "Compare fresh lean and full roles on the same packet. Catalogs recur in this log."
        )
    if counts["largest_result_bytes"] > 16000:
        advice.append("Keep full results on disk. Send the failing excerpt and artifact path.")
    if window and last >= 0.7 * window:
        advice.append("Start a fresh role from the issue handoff before the next large call.")
    if not records:
        advice.append("No recognized usage records. Token cost is unknown.")
    return dict(
        models=sorted(models),
        requests=len(records),
        last_input=last,
        window=window,
        usage_source="usage" if usages else "legacy" if legacy else "unknown",
        advice=advice,
        **counts,
    )


def sessions():
    return Path(os.getenv("CODEX_HOME", Path.home() / ".codex")) / "sessions"


def latest():
    files = sessions().rglob("*.jsonl")
    file = max(files, key=lambda x: x.stat().st_mtime, default=None)
    require(file, "No Codex sessions found")
    return audit(file)


def learn(p, row, outcome):
    """Observe decisions once per candidate. Never store text in the policy."""
    root = home() / "learning.json"
    with lock(root.with_suffix(".lock")):
        stats = load(root) if root.exists() else {}
        entry = stats.setdefault(family(p, row), [])
        marker = digest(p["id"] + row["id"] + row["candidate"])
        if any(s["id"] == marker for s in entry):
            return
        entry.append(
            dict(
                id=marker,
                outcome=outcome,
                attempts=row["attempts"],
                chars=row.get("packet_chars", 0),
                tokens=sum((r.get("usage") or {}).get("input_tokens", 0) for r in row["thread"]),
            )
        )
        stats[family(p, row)] = entry[-20:]
        save(root, stats)


def family(p, row):
    return digest(
        encode(
            [
                p["settings"].get("scope", p["id"]),
                row["lane"],
                sorted({Path(x).suffix for x in row["files"]}),
            ]
        )
    )


def policy(p, row):
    path = home() / "learning.json"
    history = load(path).get(family(p, row), []) if path.exists() else []
    recent = history[-5:]
    rejected = any(x["outcome"] == "reject" for x in recent)
    stable = len(recent) >= 3 and not rejected and all(x["attempts"] == 1 for x in recent)
    # A previous rejection adds review. Stable lanes can skip an optional model critique only.
    optional = p["settings"].get("critic", "adaptive")
    review = rejected or optional == "always" or not stable
    return dict(
        samples=len(history),
        critic=review,
        recent_rejection=rejected,
        mean_input=sum(x["tokens"] for x in recent) // max(len(recent), 1),
        reason="recent rejection" if rejected else "stable first passes" if not review else "verify",
    )
