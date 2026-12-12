# Operating the studio

## Decision boundaries

| Question | Authority | Result |
| --- | --- | --- |
| What did the user ask for? | Raw brief, line bindings and revisions | Criterion, operating instruction or optional thought |
| Is action available? | Producer, issue graph and ownership | Skip, wait for an input, offer a transfer, or run |
| Which context is relevant? | Configured role and named inputs | A bounded packet |
| Can the work be integrated? | Git checks and criterion-specific evidence | Integrate, retry or hold |
| Is release authorized? | Separate exact GitHub manifest | Issue, PR, status and conditional merge |

No interval, token threshold or idle worker creates an assignment. The normal coordinator
is a Python process with a per-project OS lease. It can exit between commands. Different
lanes can overlap. It serializes local integration. A killed process leaves an interrupted
record. The next run parks it for inspection. Check Git before retrying.

## Existing work and headless workers

Use `python -m studio init plan.json --settings settings.json --manual` for a prepared
plan and externally supplied artifacts. Omit `--manual` to use Codex. Project-specific
requirements belong in the plan, role files or an adapter.

```json
{
  "outcome": "Make the current release status machine readable",
  "instructions": "Preserve the established status vocabulary.",
  "thoughts": "A dashboard could follow later.",
  "issues": [{
    "id": "status", "lane": "operations", "title": "Write the status record",
    "files": ["status.json"], "needs": [], "criteria": ["The status is hold"]
  }]
}
```

Settings for a deterministic check and a named manual owner follow.

```json
{
  "owners": {"operations": "release-operator"},
  "contracts": {
    "status": [{"criterion": "The status is hold", "kind": "json",
                "file": "status.json", "value": {"status": "hold"}}]
  }
}
```

Run `python -m studio run PROJECT`. A named manual owner gets a **local offer** under
`handoffs/` only for an eligible, unsupplied, changed request. The signature includes
the recipient, dependencies, revision, feedback and scope. No message is sent. Preview
a new offer with `python -m studio handoff PROJECT status` before dispatch.
Submit a JSON path-to-content map such as `{"status.json":"{\"status\":\"hold\"}"}`
using `python -m studio submit PROJECT status files.json`, then run again.

For a new instruction use `steer PROJECT follow-up.txt`. A model interprets the change
unless `--patch patch.json` supplies the exact change. A patch has arrays `additions`
(new issue objects) and `changes`. Each change supplies a one-based nonblank line number
in `line`, a `kind` of requirement, instruction or thought, an `issue`, a `criterion` and
the exact obsolete criterion in `replaces` or an empty string. Thoughts use empty
issue and criterion. New criteria invalidate old contracts. Use `--settings` to supply
replacement contracts. Earlier versions remain in history and on their branches.
The coordinator serializes steering with execution. Wait for the active batch to exit before steering.

## Evidence

Rules follow criteria in exact order. Supported kinds are `equal`, `contains`, `json`,
`command` and `human`. Presence checks only prove presence. A command uses a trusted
argument array under `checks.ISSUE`. It runs in the checkout with host permissions.
Only assign the criteria the command actually measures. Do not execute untrusted
generated code on the host. A failing command writes a private log in `checks/`.
Use `certify PROJECT ISSUE SHA settings.json` to add verification to a candidate.
A human rule keeps the integration gate open.

For isolated .md and .txt deliveries, independent model reading with a pass and finding
for every criterion can integrate locally. Set `text_review` to false to remove this
authority. This reading is fallible and is separate from runtime tests. Other unproven
outputs remain candidates. To inspect and decide, use the desk or these commands.

```sh
python -m studio diff PROJECT ISSUE
python -m studio decide PROJECT ISSUE accept --sha SHA --evidence "Observed result per criterion"
python -m studio decide PROJECT ISSUE reject --sha SHA --note "Failed condition and retest"
python -m studio decide PROJECT ISSUE retry --note "What changed"
python -m studio decide PROJECT ISSUE refresh --sha SHA
python -m studio trees PROJECT
python -m studio decide PROJECT ISSUE retire
```

Repeat the evidence option per criterion. Refresh merges a newer disjoint base and
rechecks the candidate. Overlapping changes, dirty trees and moved tips require
reconciliation. Retire only removes a clean integrated checkout and its merged branch.
Never reset another owner's checkout to clear a warning.

## Role profiles

Settings can include a roles object. Lane-specific settings overlay the base role.

```json
{
  "chars": 48000, "attempts": 2, "timeout": 300,
  "roles": {
    "intake": {"memory": "none", "tools": "lean"},
    "maker:operations": {"developer": "Use the supplied release vocabulary.", "effort": "medium"},
    "critic": {"memory": "none", "tools": "lean"}
  },
  "inputs": {"status": ["docs/status.md"]},
  "excerpts": {"status": [{"file":"docs/history.md","start":1,"end":12}]}
}
```

- Default CLI roles use an ephemeral session, temporary folder, read-only sandbox,
  ignored user config and disabled apps, plugins, shell, web search and memories.
  A reduced CLI tool set cannot guarantee that no host capability exists.
- `tools: shell-read` permits the sandboxed CLI shell. The temporary folder includes
  packet.json. Read-only shell access may expose host files. Use a container for isolation.
- `memory: project` requires a pinned `notes` object. `memory: codex` opts into available
  host memories. `memory: none` still receives explicit project inputs and the task.
- `python -m studio pin FILE.md` prints a file and SHA-256 pair. Put this object
  under a role's `rules` to supply reviewed developer instructions, or `notes`
  for project facts. Hashes use decoded UTF-8 with normalized line endings.
- A role with `backend: responses`, `tools: none`, `memory: none` and an explicit
  API model uses a separate OpenAI API request with no tools or previous conversation,
  store disabled, and structured output. It requires OPENAI_API_KEY and can incur
  API charges. There is no automatic switch from a ChatGPT account.
- CLI model and effort are optional. A rejected selection is an error. Verify actual
  account access. The desktop model picker and CLI availability can differ.

## Feedback and cost

`brief PROJECT` reports integrated work, the next action and recorded token usage.
A local `--ledger file.json` accepts project, period, currency, revenue and costs.
Only supplied numbers produce a net figure. No dates or prices are inferred.
`retro PROJECT` shows wait time and asks which repeated observations merit a check.
Explicit accept/reject decisions influence recent history by project or configured
scope, lane and extension. Three clean first passes can remove an optional critic.
Recent rejection restores review. The last five accepted or rejected candidates
inform this policy. Local text acceptance and explicit checks remain separate.
Automatic checks, deadlines and permissions are never rewritten by the model.

The 32,000-token historical pressure threshold and 24,000-token optional review
warning are implementation heuristics, not provider limits. A large input can
be worthwhile for a difficult problem. Compare uncached inputs, total inputs,
outputs, recovery cost and quality separately. Logged record sizes are not wire
token counts. Failed calls without telemetry can make totals incomplete.

`trace NAME FILE.jsonl` creates a **private** source-line ledger. It extracts user
messages and recognized delegation inputs. Add `--mapping mapping.json` to reconcile
claims. Map message.line keys to lists of objects with requirement, state, evidence
and next. State is verified, partial, open or bounded. Verification requires evidence.
This ledger records an operator's assessment. It does not independently prove a claim.
