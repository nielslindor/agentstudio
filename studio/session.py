"""Read local Codex JSONL by envelope. Keep content and secrets out of the index."""

import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from .context import audit, sessions
from .core import home, require, save

DESCRIPTIONS = {
    "session_meta": "Session origin and initial settings. Identity fields and instructions withheld.",
    "world_state": "Runtime configuration snapshot or delta. Does not establish wire costs.",
    "turn_context": "Effective turn settings including model and effort where recorded.",
    "token_usage_record": "Request-level accounting. Do not add a mirrored token_count.",
    "compacted": "History was compacted.",
    "event_msg.task_started": "Start of a turn, with the initiating trigger when available.",
    "event_msg.task_complete": "Turn ended. This does not imply project acceptance.",
    "event_msg.turn_aborted": "Work interrupted before ordinary completion.",
    "event_msg.token_count": "Usage and context window snapshot. Fallback for older logs.",
    "event_msg.thread_settings_applied": "Thread options were applied.",
    "event_msg.item_completed": "Typed activity result. May mirror a response item.",
    "response_item.message": "Conversation item. Only role and phase are indexed.",
    "response_item.additional_tools": "Tool catalog declaration. Counted once per record.",
    "response_item.function_call": "Function invocation.",
    "response_item.function_call_output": "Function result. May carry a cross-thread assignment.",
    "response_item.custom_tool_call": "Custom invocation, matched to a result by call ID.",
    "response_item.custom_tool_call_output": "Custom result. Bytes are storage measurements.",
    "response_item.reasoning": "Opaque record. Contents excluded.",
    "CommandExecution": "Command status and exit code. Nonzero can also mean no matches.",
    "FileChange": "File operation event. Does not prove a commit or acceptance.",
    "AgentMessage": "Assistant progress or final message.",
    "ImageView": "Image inspection event. Does not establish a visual verdict.",
    "Reasoning": "Opaque event. Only its occurrence is counted.",
    "FunctionCallOutput": "Tool result event, possibly a mirror of the delegation.",
}


def locate(source):
    value = str(source).removeprefix("codex://threads/")
    if Path(value).is_file():
        return Path(value)
    require(re.fullmatch(r"[a-f0-9-]{36}", value), "Expected a thread ID, Codex link or JSONL file")
    matches = list(sessions().rglob("*" + value + ".jsonl"))
    require(len(matches) == 1, "Expected exactly one matching local session")
    return matches[0]


def label(value):
    return (
        value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", value) else "other"
    )


def delegation(p):
    if p.get("type") == "function_call_output" and p.get("name") in (
        "create_thread",
        "send_message_to_thread",
    ):
        text = p.get("output")
        if isinstance(text, str) and text.strip().startswith("<codex_delegation>"):
            match = re.search(r"<input>(.*)</input>", text, re.S)
            if match:
                return match.group(1).strip()
    return None


def resolve(file):
    tags, fields, records, turns = Counter(), defaultdict(set), [], []
    calls, unmatched, aliases = {}, [], {}
    active = None
    content_hash = hashlib.sha256()
    total_bytes = 0
    with Path(file).open("rb") as stream:
        for index, line in enumerate(stream, 1):
            stamp = dict(line=index, offset=total_bytes, bytes=len(line))
            content_hash.update(line)
            total_bytes += len(line)
            records.append(stamp)
            try:
                entry = json.loads(line)
                if not isinstance(entry, dict) or not isinstance(entry.get("payload"), dict):
                    raise ValueError
            except ValueError:
                stamp["tag"] = "unreadable"
                tags["unreadable"] += 1
                continue
            p = entry["payload"]
            outer = label(entry.get("type"))
            kind = label(p.get("type")) if p.get("type") else ""
            base = outer + ("." + kind if kind else "")
            item = p.get("item") if isinstance(p.get("item"), dict) else {}
            sub = label(item.get("type")) if item.get("type") else ""
            tag = base + ("." + sub if sub else "")
            tags[tag] += 1
            fields[tag].update(label(x) for x in p)
            fields[tag].update("item." + label(x) for x in item)
            stamp.update(tag=tag, at=entry.get("timestamp"))
            if kind == "task_started":
                active = dict(
                    number=len(turns) + 1,
                    start=index,
                    at=stamp["at"],
                    status="running",
                    trigger=label((p.get("turn_attribution") or {}).get("turn_trigger")),
                    counts=Counter(),
                    usage=Counter(),
                    requests=0,
                    size=0,
                )
                turns.append(active)
                if p.get("turn_id"):
                    aliases[p["turn_id"]] = active
            current = aliases.get(p.get("turn_id"), active)
            if current:
                stamp["turn"] = current["number"]
                current["counts"][tag] += 1
                current["size"] += len(line)
            if kind == "message":
                stamp["role"] = label(p.get("role"))
            if p.get("phase") or item.get("phase"):
                stamp["phase"] = label(p.get("phase") or item.get("phase"))
            if outer == "turn_context" and current:
                current["model"] = label(p.get("model"))
                current["effort"] = label(p["effort"]) if p.get("effort") else None
            if kind in (
                "custom_tool_call",
                "function_call",
                "function_call_output",
                "custom_tool_call_output",
            ):
                if p.get("name"):
                    stamp["tool"] = label(p["name"])
                incoming = delegation(p)
                if incoming is not None:
                    stamp["delegated"] = True
                    if current:
                        current["delegated_by"] = stamp.get("tool")
                        current["instruction_chars"] = len(incoming)
                elif p.get("call_id"):
                    if kind.endswith("_output"):
                        begin = calls.pop(p["call_id"], None)
                        if begin:
                            begin["result_line"] = index
                            stamp["call_line"] = begin["line"]
                        else:
                            unmatched.append(index)
                    else:
                        calls[p["call_id"]] = stamp
            if item.get("status") or p.get("status"):
                stamp["status"] = label(item.get("status") or p.get("status"))
            if sub == "CommandExecution":
                stamp["exit"] = item.get("exit_code")
            if outer == "token_usage_record" and current:
                usage = {
                    k: v
                    for k, v in (p.get("usage") or {}).items()
                    if k.endswith("_tokens") and type(v) == int
                }
                stamp["usage"] = usage
                current["usage"].update(usage)
                current["requests"] += 1
                if current["requests"] == 1:
                    current["first_input"] = usage.get("input_tokens")
                    current["first_cached"] = usage.get("cached_input_tokens")
                current["last_input"] = usage.get("input_tokens")
            if kind in ("turn_aborted", "task_complete") and current:
                current.update(
                    end=index,
                    status="completed" if kind == "task_complete" else "aborted",
                    duration_ms=p.get("duration_ms"),
                    finished=stamp["at"],
                )
                if active is current:
                    active = None
    for t in turns:
        u = t["usage"]
        if t["requests"]:
            u["uncached_input"] = max(0, u["input_tokens"] - u["cached_input_tokens"])
    dictionary = {}
    for tag, n in tags.items():
        name = tag.rsplit(".", 1)[-1] if tag.startswith("event_msg.item_completed.") else tag
        dictionary[tag] = dict(
            count=n,
            fields=sorted(fields[tag]),
            meaning=DESCRIPTIONS.get(name, "Unclassified. Retain for inspection."),
        )
    return dict(
        lines=len(records),
        bytes=total_bytes,
        sha256=content_hash.hexdigest(),
        tags=dictionary,
        unknown=[k for k, v in dictionary.items() if v["meaning"].startswith("Unclassified")],
        unmatched_outputs=unmatched,
        pending_calls=[x["line"] for x in calls.values()],
        turns=turns,
        records=records,
    )


def export(source, follow=0, after=0):
    file = locate(source)
    deadline = time.monotonic() + follow
    while True:
        report = resolve(file)
        last = report["turns"][-1] if report["turns"] else {}
        if time.monotonic() >= deadline or (
            last.get("start", 0) > after and last.get("status") in ("completed", "aborted")
        ):
            break
        time.sleep(min(2, max(0, deadline - time.monotonic())))
    folder = home() / "sessions" / report["sha256"][:16]
    report["context"] = audit(file)
    save(folder / "index.json", report)
    lines = [
        "# Session index",
        "",
        f"{report['lines']} records · {len(report['turns'])} turns · {len(report['tags'])} tags",
        "",
        "## Turns",
        "",
        "| Turn | Lines | Trigger | Result | Requests | Input | Cached | Output |",
        "|---|---|---|---|---:|---:|---:|---:|",
    ]
    for t in report["turns"]:
        u = t["usage"]
        lines.append(
            f"| {t['number']} | {t['start']}–{t.get('end', '…')} | {t['trigger']} | {t['status']} | "
            f"{t['requests']} | {u.get('input_tokens', '?')} | {u.get('cached_input_tokens', '?')} | {u.get('output_tokens', '?')} |"
        )
    lines += ["", "## Tag dictionary", "", "| Tag | Records | Meaning |", "|---|---:|---|"]
    for name, value in sorted(report["tags"].items()):
        lines.append(f"| {name} | {value['count']} | {value['meaning']} |")
    lines += [
        "",
        "## Scope",
        "",
        "Index positions are one-based lines and zero-based byte offsets. "
        "Counts include repeated representations of one event. Tool payloads, private reasoning and messages are omitted. "
        "A completed turn does not prove delivery. Verify project evidence separately.",
    ]
    (folder / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return dict(
        folder=str(folder),
        lines=report["lines"],
        tags=len(report["tags"]),
        unknown=report["unknown"],
        pending=report["pending_calls"],
        unmatched=report["unmatched_outputs"],
        last=last,
    )
