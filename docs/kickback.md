# KICKBACK adapter

The adapter reads the actual director's board. It never schedules a second owner,
launches the editor, modifies the game or certifies a visual result.

```sh
python -m studio kickback PATH_TO_DIRECTOR_REPO
python -m studio kickback PATH_TO_DIRECTOR_REPO --test --thread THREAD_ID
```

Use the root containing sbox-game.sbproj, Assets/scenes/amsterdam.scene,
Studio/Tickets.json and Studio/Dispatch.json. The nested template is invalid.
Only use --test with a trusted checkout. It runs the producer in brief mode
and the existing producer tests, checks for a concurrent board change and applies
the resulting snapshot to the local desk. The adapter preserves upstream states,
separates evidence links from approval and groups shared worktree references.
A linked local thread supplies recent request-level cost facts. Subsequent
imports reuse the link. A producer hold costs no model calls.

A producer test proves board behavior. A recorded delivery is a claim. Use the
latest director evidence, actual artifacts and independent judgments to establish
which acceptance conditions are satisfied. If an owner's note predates a passing
retest, reconcile the note with the later evidence before requesting another run.
Changes to the game still belong to its own director and worktree policy.

To adapt this pattern elsewhere, implement a reader that validates project identity,
translates upstream records, groups shared causes, verifies an unchanged snapshot and
leaves the source of authority intact. Keep live identifiers and evidence private.
