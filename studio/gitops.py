"""Git lifecycle. Only explicit owned text files can enter automatic commits."""

import os
import re
import subprocess
from pathlib import Path

from .core import digest, location, require, safe_path, save


def git(root, *args):
    r = subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-C", str(root), *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    require(r.returncode == 0, r.stderr.strip()[:600] or "Git operation failed")
    return r.stdout.rstrip("\n")


def head(root):
    return git(root, "rev-parse", "HEAD")


def clean(root):
    require(
        not git(root, "status", "--porcelain", "--untracked-files=all"),
        "Checkout has edits. Preserve them and reconcile before continuing.",
    )


def target(p):
    require(p["mode"] != "mirror", "Read-only mirror")
    root = Path(p["target"])
    if root == location(p["id"]) / "output" and not root.exists():
        root.mkdir()
        git(root, "init", "-b", "main")
        git(root, "config", "user.name", "Agent Studio")
        git(root, "config", "user.email", "studio@localhost")
        git(root, "commit", "--allow-empty", "-m", "Initialize local delivery")
    require(
        Path(git(root, "rev-parse", "--show-toplevel")).resolve() == root.resolve(),
        "Use the repository root",
    )
    branch = git(root, "symbolic-ref", "--short", "HEAD")
    require(p.setdefault("base_branch", branch) == branch, "Target branch changed")
    return root


def path_for(p, row):
    base = Path(os.environ.get("STUDIO_TREES", Path.home() / ".codex" / "worktrees")).resolve()
    return base / ("studio-" + p["id"] + "-" + row["branch"].split("/")[-1]) / Path(p["target"]).name


def verify_tree(p, row):
    tree = Path(row["tree"])
    require(
        tree.is_dir() and git(tree, "symbolic-ref", "--short", "HEAD") == row["branch"],
        "Expected worktree missing or on a different branch. Inspect worktrees.",
    )
    require(
        git(tree, "rev-parse", "--path-format=absolute", "--git-common-dir")
        == git(p["target"], "rev-parse", "--path-format=absolute", "--git-common-dir"),
        "Worktree is attached to a different repository",
    )
    return tree


def prepare(p, row):
    root = target(p)
    if "tree" not in row:
        clean(root)
        tree = path_for(p, row)
        require(not tree.exists(), "Worktree path already exists")
        base = head(root)
        git(root, "worktree", "add", "-b", row["branch"], str(tree), base)
        row.update(tree=str(tree), base=base)
    tree = verify_tree(p, row)
    clean(tree)
    require(head(tree) == row.get("candidate", row["base"]), "Unexpected commit. Inspect before retry.")
    return tree


def checked_file(tree, name):
    safe_path(name)
    path = tree / name
    require(
        path.resolve() == path.absolute() and tree in path.resolve().parents,
        "Refusing link or escaped path",
    )
    require(not path.exists() or path.is_file(), "Expected an ordinary file")
    return path


def scan(text):
    require("\x00" not in text and len(text.encode()) <= 2_000_000, "Expected bounded UTF-8 text")
    require(
        not re.search(
            r"-----BEGIN [\w ]*PRIVATE KEY|(?:gh[pousr]_|github_pat_|sk-(?:proj-)?)"
            r"[\w-]{18,}|AKIA[A-Z0-9]{16}|(?i:password|api[_-]?key|token)\s*[:=]\s*"
            r"""['"]?[A-Za-z0-9_+/=-]{16,}""",
            text,
        ),
        "Potential secret. Inspect privately and remove it.",
    )


def sources(tree, paths):
    result = {}
    for name in paths:
        path = checked_file(tree, name)
        if path.exists():
            require(path.stat().st_size <= 2_000_000, "Input too large. Split this issue.")
            text = path.read_text(encoding="utf-8")
            scan(text)
            result[name] = text
    return result


def inspect_files(row, files):
    require(set(files) == set(row["files"]), "Return exactly the owned paths")
    for name, body in files.items():
        safe_path(name)
        require(isinstance(body, str) and body.strip(), "Empty deliverable")
        scan(body)
        if name.endswith(".json"):
            import json

            json.loads(body)
        if name.endswith(".py"):
            compile(body, name, "exec")
    return {name: digest(body) for name, body in files.items()}


def commit(p, row, files):
    tree = verify_tree(p, row)
    hashes = inspect_files(row, files)
    clean(tree)
    require(head(tree) == row.get("candidate", row["base"]), "Checkout moved during generation")
    before = sources(tree, row["files"])
    require(before != files or "candidate" in row, "No change from baseline")
    if before != files:
        paths = {name: checked_file(tree, name) for name in files}
        for name, path in paths.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            # Replace instead of following a hard link.
            import tempfile

            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                f.write(files[name].encode())
            if path.exists():
                os.chmod(f.name, path.stat().st_mode)
            os.replace(f.name, path)
        git(tree, "add", "--", *files)
        staged = set(git(tree, "diff", "--cached", "--name-only").splitlines())
        require(staged and staged <= set(files), "Unexpected staged paths")
        git(tree, "commit", "-m", f"studio({p['id']}): deliver {row['id']}", "--", *files)
    clean(tree)
    row.update(candidate=head(tree), hashes=hashes)
    verify_candidate(p, row)
    save(location(p["id"]) / "checks" / (row["candidate"] + ".json"), hashes)


def verify_candidate(p, row):
    tree = verify_tree(p, row)
    clean(tree)
    require(head(tree) == row["candidate"], "Candidate changed")
    changed = set(git(tree, "diff", "--name-only", row["base"], row["candidate"]).splitlines())
    require(changed and changed <= set(row["files"]), "Unexpected commit scope")
    for name, expected in row["hashes"].items():
        blob = subprocess.check_output(["git", "-C", str(tree), "show", row["candidate"] + ":" + name])
        require(digest(blob.decode()) == expected, "Committed bytes differ from checked content")


def integrate(p, row):
    root = target(p)
    verify_candidate(p, row)
    clean(root)
    if head(root) == row["candidate"]:
        return
    require(head(root) == row["base"], "Target advanced. Refresh and review the new candidate.")
    git(root, "merge", "--ff-only", row["candidate"])
    require(head(root) == row["candidate"], "Integration mismatch")


def refresh(p, row):
    root = target(p)
    clean(root)
    verify_candidate(p, row)
    tree = verify_tree(p, row)
    old, new = row["base"], head(root)
    require(new != old, "Already current")
    git(root, "merge-base", "--is-ancestor", old, new)
    require(
        not git(root, "diff", "--name-only", old, new, "--", *row["files"]),
        "Ownership conflict. Reconcile manually in the branch.",
    )
    git(tree, "merge", "--no-edit", new)
    row.update(base=new, candidate=head(tree))
    verify_candidate(p, row)


def inventory(p):
    root = Path(p["target"])
    if not (root / ".git").exists():
        return []
    from .core import load

    history = {
        r["branch"]: r["id"]
        for f in (location(p["id"]) / "history").glob("before-*.json")
        for r in load(f).values()
        if "branch" in r
    }
    entries = []
    for block in git(root, "worktree", "list", "--porcelain").strip().split("\n\n"):
        entry = dict(line.partition(" ")[::2] for line in block.splitlines())
        owner = next(
            (r for r in p["issues"].values() if "refs/heads/" + r["branch"] == entry.get("branch")), None
        )
        branch = entry.get("branch", "").removeprefix("refs/heads/")
        entry["owner"] = (
            owner["id"]
            if owner
            else ("superseded " + history[branch] if branch in history else "external")
        )
        entry["available"] = Path(entry["worktree"]).exists()
        entries.append(entry)
    return entries


def retire(p, row):
    require(row["state"] == "done", "Only integrated work may be retired")
    root = target(p)
    git(root, "merge-base", "--is-ancestor", row["candidate"], "HEAD")
    verify_candidate(p, row)
    git(root, "worktree", "remove", row["tree"])
    git(root, "branch", "-d", row["branch"])
    row["archived"] = row.pop("tree")
