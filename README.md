# Agent Studio

Turn a rough brief into a local project, carry corrections forward and verify what changed.
Python owns the work queue. Codex is called for a specific job. Work survives the end
of a chat because the source brief, revisions, issue graph, decisions and Git references live on disk.

## Start

Use Python 3.11+ and Git. The coordinator uses the standard library. Run from the repository root.

```sh
python -m studio doctor
python -m studio serve
```

Open [the local desk](http://127.0.0.1:7331). **New brief** sends text to your signed-in
Codex CLI. **Structure only** lets you inspect interpretation before spending on makers.
**Plan & build** also runs the ready lanes. Use **Follow-up** on that same project
to revise it. **Coverage** links original lines to criteria and candidate commits.
**Observer** explains why work stopped. **Delivery** points to the local repository.

For an offline demonstration, run `python -m studio replay`. It creates an isolated Git
repository, delivers an independent issue during a hold, reopens one requirement,
replaces stale evidence and checks that a repeated run makes no new commit.
The inputs and expected files are fixed. Model output is probabilistic.

## Everyday CLI

```sh
python -m studio capture examples/brief.txt
python -m studio status
python -m studio run PROJECT
python -m studio brief PROJECT
python -m studio steer PROJECT follow-up.txt
python -m studio coverage PROJECT
python -m studio run PROJECT
```

Replace PROJECT with the printed ID. The default destination is a private local repository
under `.studio/projects/PROJECT/output`. Use `--target PATH` on capture or init for an existing,
trusted, clean Git repository. The active branch receives eligible local integrations.
Provide its relevant inputs explicitly. The planner does not crawl that repository.
Use a dedicated branch for development. An automatic local commit does not publish anything.

## What decides the next move

1. **Check ownership and change.** A hold, unchanged completed project or missing dependency
   costs zero model calls. The upstream producer retains control of a mirrored project.
2. **Choose the cheapest sufficient action.** Use a supplied artifact, existing check or
   direct draft where possible. Different ready lanes can run concurrently. An issue
   with a missing dependency stays queued.
3. **Constrain the role.** Supply the exact task, selected files and feedback. Calls are
   fresh by default. Keep the decision to transfer work separate from context pressure.
4. **Prove the result.** Validate file ownership, syntax where supported, Git scope and
   the exact candidate. Trusted contracts can integrate automatically. A fresh reader
   can accept plain local text only under the documented policy. An uncovered behavior
   remains open. Record a specific failure or observation.
5. **Stop.** A bounded retry must have a reason. Repeated failure is a blocker.
   Follow-ups invalidate changed work and downstream issues. Optional ideas are recorded separately.

## Observe an existing Codex thread

```sh
python -m studio resolve THREAD_ID
python -m studio audit PATH_TO_SESSION_JSONL
python -m studio diagnose PROJECT
python -m studio watch PROJECT --seconds 600
```

The resolver accepts a local JSONL path, a thread ID or a Codex thread link. It writes
a local tag dictionary, turn accounting and a line index with byte offsets. It recognizes
cross-thread delegation envelopes and retains unknown tags. `--follow 600 --after N`
waits up to 600 seconds for a turn starting after line N to complete or abort.
Reading a session never resumes it. A completed turn and a completed project are different
facts. Check the producer, output and evidence.

## Operating guide

- [Roles, routing, evidence, recovery and context costs](docs/operation.md)
- [GitHub, Codex Cloud, Docker and optional integrations](docs/environments.md)
- [KICKBACK read-only adapter](docs/kickback.md)

## Boundaries

The built-in writer handles bounded UTF-8 files. It does not run arbitrary model-supplied
commands, modify game scenes, guarantee visual quality, or produce every media format.
Use specialist tools or manual issue inputs for those. Coverage validates references and
line accounting. A model can still misinterpret intent or miss a clause within one line.

The desk is a local single-user service. Keep it on loopback. Treat repositories, hooks,
profiles and verification commands as trusted code. Use an isolated environment for
untrusted work. Local state includes private input, files and logs. Keep it outside public
history. Secret pattern checks are a backstop and cannot certify a repository safe to publish.
