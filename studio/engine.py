"""A conductor owns transitions. Workers only return proposals."""

import concurrent.futures as futures
import subprocess
import time
from pathlib import Path

from . import agents, context, policy, quality
from . import gitops as git
from .core import (
    digest,
    encode,
    event,
    inbox,
    load,
    location,
    lock,
    read,
    require,
    save,
    waiting,
)


def packet(p, row, tree):
    deps = [path for k in row["needs"] for path in p["issues"][k]["files"]]
    inputs = p["settings"].get("inputs", {}).get(row["id"], [])
    data = dict(
        outcome=p["outcome"],
        instructions=p["instructions"],
        title=row["title"],
        criteria=row["criteria"],
        owned=row["files"],
        feedback=row["reason"][:1800],
        source=git.sources(tree, row["files"] + deps + inputs),
    )
    data["requirements"] = [
        dict(kind=x["kind"], criterion=x["criterion"], revision=x["revision"])
        for x in p.get("trace", [])
        if x["issue"] == row["id"] and not x.get("superseded")
    ]
    excerpts = p["settings"].get("excerpts", {}).get(row["id"], [])
    for ref in excerpts:
        name, start, end = ref["file"], ref["start"], ref["end"]
        require(1 <= start <= end and name not in row["files"], "Invalid read-only excerpt")
        text = git.sources(tree, [name])[name].splitlines()
        require(end <= len(text), "Excerpt outside source file")
        data["source"][f"{name} lines {start}-{end}"] = "\n".join(text[start - 1 : end])
    require(all(x in data["source"] for x in deps + inputs), "Missing dependency or input")
    return data


def worker(p, row, data):
    settings = dict(
        p["settings"], _lane=row["lane"], _pulse=location(p["id"]) / "pulse" / (row["id"] + ".json")
    )
    records = []
    if row.get("draft") and row["attempts"] == 1:
        files = load(location(p["id"]) / "draft.json")
        records.append(p["intake"])
    elif p["mode"] == "manual":
        name = inbox(p, row)
        require(name.exists(), f"Supply a JSON path-to-text map at {name}")
        files = load(name)
    elif p["mode"] == "demo":
        files = {path: "# " + row["title"] + "\n\n" + p["instructions"] + "\n" for path in row["files"]}
    else:
        response, meta = agents.invoke("maker", data, settings)
        records.append(meta)
        require(not response["blocker"], response["blocker"][:800])
        files = {f["path"]: f["content"] for f in response["files"]}
        require(len(files) == len(response["files"]), "Duplicate paths")
    git.inspect_files(row, files)
    findings = []
    if p["mode"] == "codex" and row["policy"]["critic"]:
        critique, meta = agents.invoke(
            "critic", dict(outcome=p["outcome"], criteria=row["criteria"], files=files), settings
        )
        records.append(meta)
        findings = critique["findings"]
        require(
            [f["criterion"] for f in findings] == row["criteria"]
            and all(
                f["verdict"] in ("pass", "fail", "human") and f["evidence"].strip() for f in findings
            ),
            "Incomplete critique",
        )
    return files, findings, records


def verify(p, row):
    command = p["settings"].get("checks", {}).get(row["id"])
    if command:
        require(isinstance(command, list) and all(isinstance(s, str) for s in command), "Expected argv")
        save(
            location(p["id"]) / "pulse" / (row["id"] + ".json"),
            dict(at=int(time.time()), role="test", event="running"),
        )
        run = subprocess.run(
            command, cwd=row["tree"], capture_output=True, timeout=p["settings"].get("timeout", 300)
        )
        log = run.stdout + run.stderr
        path = location(p["id"]) / "checks" / (row["candidate"] + ".log")
        path.write_bytes(log)
        row["test"] = dict(sha=row["candidate"], exit=run.returncode, bytes=len(log))
        require(run.returncode == 0, "Trusted check failed. Inspect " + str(path))
    git.verify_candidate(p, row)


def failed(p, row, error):
    reason = str(error)[:1000] or type(error).__name__
    repeated = row.get("last_failure") == digest(reason)
    row["last_failure"] = digest(reason)
    retry = (
        not repeated
        and row["attempts"] < p["settings"].get("attempts", 2)
        and p["mode"] == "codex"
        and reason.startswith(("Critique", "Contract failed"))
    )
    row.update(state="ready" if retry else "blocked", reason=reason)
    row["thread"].append(dict(role="check", reason=reason, repeated=repeated))
    event(p, "retry" if retry else "blocked", row["id"], reason=reason)


def finish(p, row, result):
    files, findings, records = result
    row["thread"].extend(records)
    row["findings"] = findings
    bad = [f["evidence"] for f in findings if f["verdict"] == "fail"]
    if bad:
        save(location(p["id"]) / "attempts" / f"{row['id']}-{row['attempts']}.json", files)
        raise ValueError("Critique failed. " + " / ".join(bad))
    git.commit(p, row, files)
    event(p, "committed", row["id"], sha=row["candidate"])
    verify(p, row)
    if auto(p, row):
        return
    needs = [f["criterion"] for f in findings if f["verdict"] == "human"]
    row.update(
        state="review",
        reason=("Missing evidence for " + " / ".join(needs))
        if needs
        else "No full check contract. Supply a trusted test or record observations.",
    )
    event(p, "review", row["id"], sha=row["candidate"])


def auto(p, row):
    rules = p["settings"].get("contracts", {}).get(row["id"])
    local_text = (
        p["mode"] == "codex"
        and not rules
        and p["settings"].get("text_review", True)
        and Path(p["target"]) == location(p["id"]) / "output"
        and all(name.endswith((".md", ".txt")) for name in row["files"])
        and row.get("findings")
        and all(f["verdict"] == "pass" for f in row["findings"])
    )
    if not local_text and (not rules or any(r["kind"] == "human" for r in rules)):
        return False
    if git.head(p["target"]) != row["base"]:
        git.refresh(p, row)
        verify(p, row)
    evidence = (
        [dict(f, check="independent model reading", sha=row["candidate"]) for f in row["findings"]]
        if local_text
        else quality.proofs(row, rules)
    )
    require(evidence, "No evidence")
    git.integrate(p, row)
    row.update(state="done", evidence=evidence, reason="")
    event(p, "auto-integrated", row["id"], sha=row["candidate"])
    return True


def certify(project, issue, sha, settings):
    with lock(location(project) / "lease"):
        p = read(project)
        row = p["issues"][issue]
        require(
            p["mode"] != "mirror" and row["state"] == "review" and row["candidate"] == sha,
            "Stale or external candidate",
        )
        git.verify_candidate(p, row)
        for key in ("contracts", "checks"):
            if issue in settings.get(key, {}):
                p["settings"].setdefault(key, {})[issue] = settings[key][issue]
        verify(p, row)
        if not auto(p, row):
            event(p, "checks-recorded", issue, sha=sha)
        return p


def run(project, limit=8, jobs=3):
    require(1 <= jobs <= 8 and 1 <= limit <= 100, "Use 1–8 jobs and 1–100 attempts")
    with lock(location(project) / "lease"), futures.ThreadPoolExecutor(jobs) as pool:
        p = read(project)
        p["admission"] = policy.admit(p)
        if p["admission"]["action"] == "skip" and not any(
            r["state"] == "running" for r in p["issues"].values()
        ):
            return p
        active = {}
        initial_events = len(p["events"])
        for row in p["issues"].values():
            if row["state"] == "running":
                failed(p, row, "Interrupted. Inspect the worktree and retry explicitly.")
        while True:
            busy = {r["lane"] for r in active.values()}
            for row in sorted(p["issues"].values(), key=lambda r: r["attempts"]):
                if not limit or len(active) >= jobs:
                    break
                if not policy.eligible(p, row) or row["lane"] in busy:
                    continue
                if p["mode"] == "manual" and not inbox(p, row).exists():
                    offer = policy.transfer(p, row)
                    if offer:
                        save(location(project) / "handoffs" / (offer["signature"] + ".json"), offer)
                        row["transferred"] = offer["signature"]
                        event(
                            p, "handoff", row["id"], recipient=offer["to"], signature=offer["signature"]
                        )
                    continue
                row.update(state="running", attempts=row["attempts"] + 1, started=int(time.time()))
                limit -= 1
                event(p, "leased", row["id"], lane=row["lane"])
                try:
                    tree = git.prepare(p, row)
                    data = packet(p, row, tree)
                    row["packet_chars"] = len(encode(data))
                    row["policy"] = policy.route(p, row, data)
                    require(
                        row["packet_chars"] <= p["settings"].get("chars", 48000)
                        or p["mode"] != "codex"
                        or not row["policy"]["maker"],
                        "Context budget exceeded. Select excerpts before sending a model request.",
                    )
                    event(p, "prepared", row["id"], base=row["base"])
                    active[pool.submit(worker, p, row, data)] = row
                    busy.add(row["lane"])
                except Exception as e:
                    failed(p, row, e)
            if not active:
                break
            for job in futures.wait(active, return_when=futures.FIRST_COMPLETED).done:
                row = active.pop(job)
                try:
                    finish(p, row, job.result())
                except Exception as e:
                    failed(p, row, e)
        p["admission"] = policy.admit(p)
        if len(p["events"]) > initial_events:
            event(p, "idle")
        return p


def decide(project, issue, action, sha="", note="", evidence=None):
    with lock(location(project) / "lease"):
        p = read(project)
        require(p["mode"] != "mirror", "Use upstream QA")
        row = p["issues"][issue]
        if action in ("accept", "refresh", "reject"):
            require(row["state"] == "review" and row["candidate"] == sha, "Stale review")
        if action == "accept":
            require(
                isinstance(evidence, list)
                and len(evidence) == len(row["criteria"])
                and all(isinstance(s, str) and s.strip() for s in evidence),
                "Evidence per criterion required",
            )
            require(not waiting(p, row), "Dependency outstanding")
            git.integrate(p, row)
            row.update(state="done", evidence=evidence, reason="")
        elif action == "refresh":
            git.refresh(p, row)
            try:
                verify(p, row)
            except Exception as e:
                failed(p, row, e)
                return p
            row["reason"] = "Base changed. Recheck all criteria against the new commit."
        elif action in ("park", "reject"):
            require(
                row["state"] in ("ready", "review", "blocked") and note.strip(),
                "Specify cause and retest",
            )
            row.update(state="blocked", reason=note)
        elif action == "retry":
            require(row["state"] == "blocked" and note.strip(), "Explain what changed")
            row.update(state="ready", reason=row["reason"] + "\nRetest: " + note)
        elif action == "retire":
            git.retire(p, row)
        else:
            raise ValueError("Unknown decision")
        row["thread"].append(dict(role="operator", action=action, note=note, sha=sha))
        event(p, action, issue, sha=row.get("candidate"), note=note)
        if action in ("accept", "reject") and p["mode"] == "codex":
            context.learn(p, row, action)
        return p
