"""Per-call capabilities and explicit, hash-pinned context."""

import json
import os
import urllib.request
from pathlib import Path

from .core import digest, encode, require
from .gitops import scan


def resolve(role, settings, packet):
    roles = settings.get("roles", {})
    lane = settings.get("_lane")
    profile = {**roles.get(role, {}), **roles.get(f"{role}:{lane}", {})}
    model = profile.get("model", settings.get("model"))
    effort = profile.get("effort", settings.get("effort"))
    backend = profile.get("backend", "codex")
    tools = profile.get("tools", "none" if backend == "responses" else "lean")
    memory = profile.get("memory", "none")
    require(
        set(profile)
        <= {"model", "effort", "backend", "tools", "memory", "developer", "rules", "notes", "chars"},
        "Unknown role setting. Refusing silent fallback.",
    )
    require(backend in ("codex", "responses"), "Unknown role backend")
    require(memory in ("none", "project", "codex"), "Unknown memory policy")
    require(
        (backend == "responses" and tools == "none" and memory != "codex" and model)
        or (backend == "codex" and tools in ("lean", "shell-read")),
        "Use Responses with a model for no tools. CLI supports lean or shell-read.",
    )
    rules = profile.get("developer", "")
    require(isinstance(rules, str) and len(rules) <= 3000, "Developer supplement too long")
    data = dict(packet)
    pins = {}
    for name in ("rules", "notes"):
        if name not in profile:
            continue
        require(name != "notes" or memory == "project", "Notes require project memory")
        ref = profile[name]
        path = Path(ref["file"]).resolve()
        require(
            path.suffix.lower() in (".md", ".txt") and path.stat().st_size <= 24000,
            "Use a bounded, reviewed text file",
        )
        content = path.read_text(encoding="utf-8-sig")
        scan(content)
        pins[name] = digest(content)
        require(pins[name] == ref["sha256"], "Role file changed. Review and re-pin before sending.")
        if name == "rules":
            rules += "\n" + content
        else:
            data["project_notes"] = content
    require(memory != "project" or "notes" in pins, "Specify a pinned project notes file")
    require(
        len(encode(data)) + len(rules) <= profile.get("chars", settings.get("chars", 48000)),
        "Packet over budget. Select relevant excerpts or split the deliverable.",
    )
    scan(rules)
    meta = dict(
        role=role,
        lane=lane,
        backend=backend,
        tools=tools,
        memory=memory,
        pins=pins,
        model=model,
        effort=effort,
        chars=len(encode(data)),
    )
    return data, rules, meta


def flags(meta):
    args = ["--disable", "apps", "--disable", "plugins", "-c", 'web_search="disabled"']
    if meta["tools"] == "lean":
        args += ["--disable", "shell_tool"]
    if meta["memory"] != "codex":
        args += ["--disable", "memories", "-c", "memories.use_memories=false"]
    else:
        args += ["--enable", "memories", "-c", "memories.use_memories=true"]
    if meta["model"]:
        args += ["--model", meta["model"]]
    if meta["effort"]:
        args += ["-c", "model_reasoning_effort=" + json.dumps(meta["effort"])]
    return args


def request_body(meta, developer, packet, schema):
    require(meta["tools"] == "none" and meta["backend"] == "responses", "Expected toolless profile")
    body = dict(
        model=meta["model"],
        instructions=developer,
        input=encode(packet),
        tools=[],
        tool_choice="none",
        store=False,
        text={"format": dict(type="json_schema", name=meta["role"], strict=True, schema=schema)},
    )
    if meta["effort"]:
        body["reasoning"] = {"effort": meta["effort"]}
    return body


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def responses(meta, developer, packet, schema, timeout):
    token = os.environ.get("OPENAI_API_KEY")
    require(token, "Responses role requires OPENAI_API_KEY. No automatic provider fallback.")
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=encode(request_body(meta, developer, packet, schema)).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        obj = json.load(response)
    require(obj.get("status") == "completed", "Incomplete model response")
    texts = [
        part["text"]
        for item in obj["output"]
        if item.get("type") == "message"
        for part in item["content"]
        if part["type"] == "output_text"
    ]
    require(len(texts) == 1, "No unique structured result")
    u = obj["usage"]
    meta["usage"] = dict(
        input_tokens=u["input_tokens"],
        output_tokens=u["output_tokens"],
        cached_input_tokens=u.get("input_tokens_details", {}).get("cached_tokens", 0),
    )
    return json.loads(texts[0]), meta
