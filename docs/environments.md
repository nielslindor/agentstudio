# Execution environments

## Local and Codex Cloud

Use the repository root as the working directory. Keep STUDIO_HOME and STUDIO_TREES
on durable storage with stable paths when resuming across machines or containers.
The defaults are .studio in the current directory and ~/.codex/worktrees.
Keep all linked Git checkouts together. Inspect `git worktree list --porcelain`
after a move and use Git's worktree repair for relocated references.

In a [Codex Cloud environment](https://developers.openai.com/codex/cloud/environments/)
select this repository. Use `sh setup.sh` as setup and maintenance. Run
`python -m studio replay` from the repository root for offline operation.
For work inside an already-running Codex agent, use a manual plan and submit its
owned files from that host. A nested Codex login, internet access and durable
storage are not implied by Cloud access. Preserve private state only on trusted
storage. Do not upload .studio as a public CI artifact.

## Docker

```sh
docker build -t agentstudio .
docker volume create agentstudio-data
docker run --rm --network none -v agentstudio-data:/data agentstudio replay
docker run --rm --network none -v agentstudio-data:/data agentstudio status
```

The image runs as a non-root user with Git and Python. It supports offline
coordination and manual inputs. It does not contain Codex CLI, credentials or
a game engine. Mount the target at a stable path when using an existing repository.
Use the local desk on a trusted host. The server binds to loopback.

## GitHub

Authorize one release through an explicit local manifest outside version control.
The exact contents enter public history when the destination is public.
The repository must already exist and have an HTTPS Git origin, a base branch
and a working GitHub Actions workflow. Use a unique studio/ branch per release.
The Git process needs push access. The API uses GH_TOKEN, GITHUB_TOKEN or the Git
credential helper. An API environment variable alone does not configure Git push.

```json
{
  "repo": "OWNER/REPOSITORY",
  "root": "/absolute/checkout",
  "base": "main",
  "branch": "studio/first-delivery",
  "sha": "FULL_40_CHARACTER_COMMIT_ID",
  "files": ["src/status.py"],
  "title": "Deliver status reporting",
  "body": "Describe only the public change and its acceptance evidence.",
  "checks": ["verify-ubuntu-latest", "verify-windows-latest", "container"],
  "review": true,
  "auto_merge": true
}
```

Run `python -m studio release .studio/release.json --watch 600`.
The allowlist must include every touched path across the branch history.
The publisher inspects commits, creates or recovers the issue, pushes the pinned branch,
opens or finds the PR, tracks checks and reviews and requests a SHA-bound merge when
eligible. GitHub enforces repository rules. A successful merge closes the linked issue.
A failed check, changed tip, requested changes, missing checks, pending status or
unmet review keeps the gate closed. Inspect .studio/github for the last observed state.
Rerun the same manifest to continue after timeout. A new tip requires a new manifest SHA.
Use review false only when the release policy explicitly allows checks alone.
No background scheduler runs after the command exits. Use repository branch protection
for server-enforced controls. Keep the release process separate from untrusted PR code.

## Codex surfaces and optional extensions

- [Codex CLI](https://developers.openai.com/codex/noninteractive/) supplies structured
  output, session events and model settings. The implementation uses fresh subprocesses.
- [Persistent mode](https://learn.chatgpt.com/docs/long-running-work) can keep a desktop
  turn working. It is not required for project continuity. The studio does not enable
  it or depend on a hidden persistent CLI flag.
- [App Server](https://developers.openai.com/codex/app-server/) is an alternative host
  integration. This project does not impersonate a desktop account or send arbitrary
  messages to existing chats. Use an authorized desktop host for that operation.
- [Hook reference](https://developers.openai.com/codex/hooks/) and
  [configuration](https://developers.openai.com/codex/config-reference/).
  Run `python -m studio hooks` to generate local command definitions. Review the
  generated paths and merge selected events into a trusted host's hooks.json.
  No global hook or trust setting is changed. The handler retains hashed identifiers,
  event names and timestamps. Missing completion may indicate missing telemetry.
  Run `watch PROJECT` separately to observe the coordinator.
- [SuperMatt](https://github.com/svyatov/supermatt) is optional. For an explicit integration,
  review the upstream skill at a chosen revision, then use `python -m studio pin`
  on the local Markdown guidance and pass that object as the selected role's rules.
  Referenced scripts and external tools are not activated by pinning text. This repository
  neither bundles the skill tree nor installs it globally.
