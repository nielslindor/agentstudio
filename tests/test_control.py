import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import (
    agents,
    economy,
    engine,
    intent,
    kickback,
    observer,
    policy,
    replay,
    roles,
    session,
    steering,
)
from studio.core import create, digest, event, home, inbox, location, read, save


def project(mode="manual"):
    return create(
        dict(
            outcome="One label",
            instructions="Use plain text",
            thoughts="",
            issues=[
                dict(
                    id="label",
                    lane="writing",
                    title="Label",
                    needs=[],
                    criteria=["Says go"],
                    files=["label.txt"],
                )
            ],
        ),
        mode=mode,
    )


class Control(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for k, v in {"STUDIO_HOME": temp.name, "STUDIO_TREES": str(Path(temp.name) / "trees")}.items():
            if k in os.environ:
                self.addCleanup(os.environ.__setitem__, k, os.environ[k])
            else:
                self.addCleanup(os.environ.pop, k)
            os.environ[k] = v

    def test_replay(self):
        result = replay.replay()
        self.assertEqual(len(result["verified"]), 7)
        self.assertEqual(result["result"]["time.txt"], "09:00\n")

    def test_handoff_requires_work_owner_and_delta(self):
        p = project()
        row = p["issues"]["label"]
        self.assertIsNone(policy.transfer(p, row))
        p["settings"]["owners"] = {"writing": "editor"}
        p["thread_cost"] = {"pressure": "high"}
        row["state"] = "done"
        self.assertIsNone(policy.transfer(p, row))
        row["state"] = "ready"
        event(p, "ready")
        self.assertEqual(policy.transfer(p, row)["to"], "editor")
        p = engine.run(p["id"])
        self.assertFalse("tree" in p["issues"]["label"])
        p = engine.run(p["id"])
        self.assertEqual(len(list((location(p["id"]) / "handoffs").glob("*.json"))), 1)
        self.assertEqual(p["issues"]["label"]["attempts"], 0)
        self.assertEqual(observer.diagnose(p["id"])[0]["code"], "awaiting-input")
        save(inbox(p, row), {"label.txt": "go"})
        self.assertIsNone(policy.transfer(p, row))

    def test_missing_followup_does_not_mutate(self):
        p = project()
        with self.assertRaises(ValueError):
            steering.apply(
                p["id"],
                "first\nsecond",
                dict(
                    changes=[
                        dict(
                            line=1,
                            kind="requirement",
                            criterion="new",
                            issue="label",
                            replaces="Says go",
                        )
                    ],
                    additions=[],
                ),
            )
        self.assertEqual(read(p["id"]), p)

    def test_dependency_invalidation(self):
        p = project()
        p["issues"]["other"] = dict(
            p["issues"]["label"], id="other", needs=["label"], files=["next.txt"]
        )
        for r in p["issues"].values():
            r.update(state="done", candidate="old", evidence=["go"])
        event(p, "example")
        data = dict(
            changes=[
                dict(
                    line=1, kind="instruction", criterion="Says start", issue="label", replaces="Says go"
                )
            ],
            additions=[],
        )
        p = steering.apply(p["id"], "say start instead", data)
        self.assertEqual(p["revisions"][0]["affected"], ["label", "other"])
        self.assertFalse(policy.eligible(p, p["issues"]["other"]))
        self.assertNotIn("candidate", p["issues"]["other"])
        from studio.web import call
        details = call("detail", {"id": p["id"]})
        self.assertEqual(details["coverage"][0]["criterion"], "Says start")
        self.assertEqual(details["coverage"][0]["state"], "open")

    def test_memory_separation_and_pins(self):
        rules = home() / "guide.md"
        rules.write_text("Use local evidence.")
        pin = dict(file=str(rules), sha256=digest("Use local evidence."))
        settings = dict(
            _lane="writing",
            roles={
                "maker:writing": dict(rules=pin, memory="project", notes=pin),
                "critic": dict(backend="responses", model="chosen", tools="none"),
            },
        )
        data, developer, meta = roles.resolve("maker", settings, {})
        self.assertIn("project_notes", data)
        self.assertIn("Use local evidence", developer)
        flags = roles.flags(meta)
        self.assertIn("memories.use_memories=false", flags)
        self.assertIn("shell_tool", flags)
        data, developer, meta = roles.resolve("critic", settings, {})
        body = roles.request_body(meta, developer, data, agents.REVIEW)
        self.assertEqual(body["tools"], [])
        self.assertEqual(body["tool_choice"], "none")
        self.assertFalse(body["store"])
        self.assertNotIn("project_notes", data)
        self.assertFalse(developer)
        rules.write_text("changed")
        with self.assertRaises(ValueError):
            roles.resolve("maker", settings, {})

    def test_context_pressure_does_not_cause_work(self):
        history = economy.assess(
            {
                "turns": [
                    dict(
                        number=1,
                        requests=1,
                        first_input=170000,
                        first_cached=0,
                        last_input=170000,
                        usage={"input_tokens": 170000, "cached_input_tokens": 0},
                        counts={},
                    )
                ]
            }
        )
        self.assertEqual(history["pressure"], "high")
        p = project("mirror")
        p["thread_cost"] = history
        p["verification"] = {"producer": "HOLD"}
        event(p, "mirror")
        with patch.object(agents, "invoke", side_effect=AssertionError("Unnecessary call")):
            self.assertEqual(engine.run(p["id"])["admission"]["calls"], 0)

    def test_session_envelopes(self):
        raw = home() / "rollout.jsonl"
        events = [
            ("event_msg", dict(type="task_started", turn_id="a")),
            (
                "response_item",
                dict(
                    type="function_call_output",
                    name="send_message_to_thread",
                    output="<codex_delegation><input>continue</input></codex_delegation>",
                ),
            ),
            ("response_item", dict(type="custom_tool_call", call_id="c", name="read", input="private")),
            ("response_item", dict(type="custom_tool_call_output", call_id="c", output="private")),
            ("event_msg", dict(type="item_completed", item=dict(type="CommandExecution", exit_code=0))),
            (
                "token_usage_record",
                dict(usage=dict(input_tokens=33, cached_input_tokens=20, output_tokens=4)),
            ),
            ("event_msg", dict(type="task_complete", turn_id="a", last_agent_message="private")),
            ("future", {}),
        ]
        raw.write_text("".join(json.dumps(dict(type=k, payload=v)) + "\n" for k, v in events) + "{")
        result = session.resolve(raw)
        self.assertEqual(result["lines"], 9)
        self.assertEqual(sum(r["count"] for r in result["tags"].values()), 9)
        self.assertEqual(result["turns"][0]["usage"]["uncached_input"], 13)
        self.assertEqual(result["records"][2]["result_line"], 4)
        self.assertEqual(result["unknown"], ["future", "unreadable"])
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(intent.messages(raw), ["continue"])

    def test_synthetic_shared_hold(self):
        root = home() / "repo"
        (root / ".git").mkdir(parents=True)
        tasks = [dict(id=str(n), parked="waiting for worktree abc") for n in range(4)]
        with patch.object(kickback, "git", return_value=""):
            groups = kickback.shared_holds(root, tasks)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["affected"]), 4)
        self.assertFalse(groups[0]["found"])

    def test_repeat_followup_and_prompt_retention(self):
        record = intent.capture("audit", ["a\nb", "c"])
        self.assertEqual(len(intent.view(record)["unmapped"]), 3)
        with self.assertRaises(ValueError):
            intent.capture("audit", ["a\nc"])
        with self.assertRaises(ValueError):
            intent.reconcile("audit", {"1.1": [dict(requirement="x", state="verified", next="done")]})
