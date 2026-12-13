"""Opt-in GitHub delivery. A release manifest authorizes one exact branch tip."""

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .core import digest, home, load, lock, require, save
from .gitops import git, scan


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def credential():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    result = subprocess.run(
        ["git", "-c", "credential.interactive=false", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    for line in result.stdout.splitlines():
        if line.startswith("password="):
            return line[9:]
    raise ValueError("Provide GH_TOKEN or sign in with Git Credential Manager")


def client(repo):
    token = credential()
    opener = urllib.request.build_opener(NoRedirect())

    def api(route, method="GET", **body):
        req = urllib.request.Request(
            "https://api.github.com/repos/" + repo + route,
            data=json.dumps(body).encode() if body else None,
            method=method,
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "agentstudio",
            },
        )
        try:
            with opener.open(req, timeout=30) as f:
                return json.load(f)
        except urllib.error.HTTPError as e:
            raise ValueError(
                f"GitHub {method} {route} returned {e.code}. Check permissions and branch rules."
            ) from e

    return api


def preflight(spec):
    repo, branch, base, sha = (spec[x] for x in ("repo", "branch", "base", "sha"))
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII), "Invalid repository")
    require(re.fullmatch(r"studio/[a-zA-Z0-9/-]+", branch) and branch != base, "Use a studio/ branch")
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_/-]*", base), "Invalid base branch")
    require(re.fullmatch("[0-9a-f]{40}", sha), "Pin the full commit SHA")
    require(
        isinstance(spec["checks"], list)
        and spec["checks"]
        and all(isinstance(n, str) and n.strip() for n in spec["checks"]),
        "Name required GitHub Actions checks",
    )
    root = Path(spec["root"]).resolve()
    remote = git(root, "remote", "get-url", "--push", "origin")
    require(remote.removesuffix(".git") == "https://github.com/" + repo, "Origin must match the release")
    require(
        git(root, "rev-parse", "refs/heads/" + branch) == sha, "Branch advanced. Reauthorize this SHA."
    )
    git(root, "fetch", "origin", base)
    start = git(root, "rev-parse", "FETCH_HEAD")
    git(root, "merge-base", "--is-ancestor", start, sha)
    require(start != sha, "No commits to publish")
    touched = set(git(root, "log", "--format=", "--name-only", start + ".." + sha).splitlines()) - {""}
    require(touched == set(spec["files"]), "Manifest must match every changed path across history")
    scan(spec["title"] + "\n" + spec["body"])
    scan(git(root, "log", "--format=%B", start + ".." + sha))
    for name in touched:
        require(
            re.fullmatch(r"[\w./-]+", name)
            and not re.search(
                r"(?i)(^|/)(\.studio|\.env[^/]*|\.codex|credentials[^/]*|sessions)(/|$)|\.(key|pem|p12|pfx|jsonl)$",
                name,
            ),
            "Private or unsupported path in release",
        )
    commits = git(root, "rev-list", start + ".." + sha).splitlines()
    for commit in commits:
        for name in git(
            root, "diff-tree", "-m", "--no-commit-id", "--name-only", "-r", commit
        ).splitlines():
            if git(root, "ls-tree", commit, "--", name):
                require(name in touched, "Unexpected path in history")
                scan(git(root, "show", commit + ":" + name))
    return root


def gate(api, spec, pr):
    sha = spec["sha"]
    require(
        pr["head"]["sha"] == sha
        and pr["head"]["repo"]["full_name"] == spec["repo"]
        and pr["head"]["ref"] == spec["branch"]
        and pr["base"]["ref"] == spec["base"],
        "PR identity changed",
    )
    if pr["merged"]:
        return "merged"
    if pr["state"] != "open" or pr["draft"]:
        return "held"
    if pr.get("mergeable") is False:
        return "conflict"
    runs = api(f"/commits/{sha}/check-runs?per_page=100")
    if runs["total_count"] > 100:
        return "too many checks for automatic review"
    checks = runs["check_runs"]
    names = {r["name"] for r in checks if r["app"]["slug"] == "github-actions"}
    if not set(spec["checks"]) <= names:
        return "waiting on required checks"
    failed = [r["name"] for r in checks if r["conclusion"] not in (None, "success")]
    if failed:
        return "failed: " + ", ".join(sorted(set(failed)))
    if any(r["conclusion"] is None for r in checks):
        return "checks running"
    status = api(f"/commits/{sha}/status")
    if status["total_count"] and status["state"] != "success":
        return "status pending or failed"
    reviews = api(f"/pulls/{pr['number']}/reviews?per_page=100")
    if len(reviews) >= 100:
        return "review overflow"
    votes = {}
    for review in reviews:
        if review["state"] in ("CHANGES_REQUESTED", "APPROVED", "DISMISSED"):
            votes[review["user"]["login"]] = (review["state"], review["commit_id"])
    if any(state == "CHANGES_REQUESTED" for state, _ in votes.values()):
        return "changes requested"
    if spec.get("review", True) and ("APPROVED", sha) not in votes.values():
        return "waiting on human review"
    if pr.get("mergeable_state") != "clean":
        return "waiting on GitHub rules"
    return "eligible"


def release(spec, watch=0):
    repo, branch, base, sha = (spec[k] for k in ("repo", "branch", "base", "sha"))
    ident = digest(repo + ":" + branch)[:20]
    path = home() / "github" / (ident + ".json")
    with lock(path.with_suffix(".lock")):
        record = load(path) if path.exists() else {}
        if record.get("state") == "merged" and record.get("sha") == sha:
            return record
        root = preflight(spec)
        api = client(repo)
        marker = f"<!-- agentstudio-{ident} -->"
        if not record.get("issue"):
            # Recover after a crash between POST and checkpoint.
            existing = api("/issues?state=all&per_page=100")
            issue = next(
                (i for i in existing if "pull_request" not in i and marker in (i["body"] or "")), None
            )
            if not issue:
                issue = api("/issues", "POST", title=spec["title"], body=spec["body"] + "\n\n" + marker)
            record.update(issue=issue["number"], issue_url=issue["html_url"])
            save(path, record)
        git(root, "push", "origin", sha + ":refs/heads/" + branch)
        query = urllib.parse.urlencode(
            dict(head=repo.split("/")[0] + ":" + branch, base=base, state="open")
        )
        matches = api("/pulls?" + query)
        pr = (
            matches[0]
            if matches
            else api(
                "/pulls",
                "POST",
                head=branch,
                base=base,
                title=spec["title"],
                body=spec["body"] + f"\n\nCloses #{record['issue']}",
            )
        )
        record.update(pr=pr["number"], url=pr["html_url"], sha=sha, state="tracking")
        save(path, record)
        deadline = time.monotonic() + watch
        while True:
            pr = api("/pulls/" + str(record["pr"]))
            state = gate(api, spec, pr)
            if state == "eligible" and spec.get("auto_merge") is True:
                # The PR may have gone stale while CI was running.
                current_base = api("/branches/" + urllib.parse.quote(base, safe=""))["commit"]["sha"]
                require(current_base == pr["base"]["sha"], "Base moved while checking PR")
                comparison = api("/compare/" + current_base + "..." + sha)
                require(comparison["behind_by"] == 0, "Candidate no longer contains current base")
                result = api(f"/pulls/{pr['number']}/merge", "PUT", sha=sha, merge_method="merge")
                require(result["merged"], "Merge declined")
                state = "merged"
            record.update(state=state, checked=int(time.time()))
            save(path, record)
            if state == "merged":
                issue_path = "/issues/" + str(record["issue"])
                if api(issue_path)["state"] == "open":
                    api(issue_path, "PATCH", state="closed", state_reason="completed")
                break
            if (
                state.startswith("failed:")
                or time.monotonic() >= deadline
                or state in ("held", "conflict", "changes requested", "eligible")
            ):
                break
            time.sleep(min(10, max(0, deadline - time.monotonic())))
        return record
