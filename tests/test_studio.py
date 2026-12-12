import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import (
    agents,
    context,
    engine,
    github,
    gitops,
    intake,
    kickback,
    observer,
    quality,
    report,
)
from studio.core import (
    create,
    encode,
    event,
    home,
    load,
    location,
    lock,
    read,
    safe_path,
    save,
    validate,
)


def plan():
    return dict(
        outcome="Provide the price",
        instructions="Use cents",
        thoughts="Maybe add tax",
        issues=[
            dict(
                id="price",
                title="Price",
                lane="finance",
                needs=[],
                files=["price.json"],
                criteria=["Exactly 250 cents"],
            )
        ],
    )


class Desk(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for key, value in {
            "STUDIO_HOME": temp.name,
            "STUDIO_TREES": str(Path(temp.name) / "trees"),
        }.items():
            if key in os.environ:
                self.addCleanup(os.environ.__setitem__, key, os.environ[key])
            else:
                self.addCleanup(os.environ.pop, key)
            os.environ[key] = value

    def test_graph(self):
        for deps in (["price"], ["unknown"]):
            spec = plan()
            spec["issues"][0]["needs"] = deps
            with self.assertRaises(ValueError):
                validate(spec)

    def test_collision(self):
        spec = plan()
        spec["issues"].append(dict(spec["issues"][0], id="other", files=["PRICE.JSON"]))
        with self.assertRaises(ValueError):
            validate(spec)

    def test_scope_and_secrets(self):
        for path in [
            "../secret",
            "a/.git/x",
            ".env",
            "C:/root",
            "dir\\x",
            "NUL.txt",
            "/tmp/file",
            "file.pem",
            "a//b",
            "secrets.txt",
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_path(path)
        with self.assertRaises(ValueError):
            gitops.scan("ghp_" + "Z" * 36)
        with self.assertRaises(ValueError):
            gitops.inspect_files(plan()["issues"][0], {"wrong": "42"})

    def test_lease(self):
        with lock(home() / "lease"):
            with self.assertRaises(ValueError), lock(home() / "lease"):
                pass

    def test_abandoned_and_quiet_are_distinct(self):
        p = create(plan())
        p["issues"]["price"].update(state="running", started=5)
        event(p, "leased", "price")

        def diagnosis():
            return observer.diagnose(p["id"], now=500)[0]["code"]

        self.assertEqual(diagnosis(), "interrupted")
        with lock(location(p["id"]) / "lease"):
            self.assertEqual(diagnosis(), "quiet")
        self.assertEqual(engine.run(p["id"])["issues"]["price"]["state"], "blocked")

    def test_dependent_diagnosis(self):
        p = intake.demo()
        engine.decide(p["id"], "invite", "park", note="Need location. Retest directions.")
        status = {x["issue"]: x for x in observer.diagnose(p["id"])}
        self.assertEqual(status["pack"]["code"], "runnable")
        self.assertIn("invite", status["guide"]["roots"])

    def test_hook_privacy(self):
        payload = dict(
            hook_event_name="PreToolUse",
            tool_use_id="123",
            session_id="unpublished",
            tool_input="private text",
        )
        observer.record_hook(payload)
        files = list(home().rglob("*.json"))
        self.assertNotIn("private", files[0].read_text())
        self.assertEqual(len(observer.hooks(10**10, 0)), 1)
        observer.record_hook(dict(payload, hook_event_name="PostToolUse"))
        self.assertFalse(observer.hooks(10**10, 0))

    def test_no_double_count(self):
        file = home() / "usage"
        usage = dict(input_tokens=4000, cached_input_tokens=3000, output_tokens=23)
        items = [
            dict(type="token_usage_record", payload=dict(usage=usage)),
            dict(
                type="event_msg",
                payload=dict(
                    type="token_count", info=dict(last_token_usage=usage, model_context_window=5000)
                ),
            ),
            dict(type="response_item", payload=dict(type="function_call_output", output="not public")),
        ]
        file.write_text("\n".join(map(encode, items)) + "\n{")
        result = context.audit(file)
        self.assertEqual(result["uncached_input"], 1000)
        self.assertEqual(result["requests"], 1)
        self.assertEqual(result["incomplete_lines"], 1)
        self.assertNotIn("not public", encode(result))

    def test_learning_is_reversible_and_scoped(self):
        p = create(plan())
        r = p["issues"]["price"]
        for i in range(3):
            r.update(attempts=1, candidate=str(i))
            context.learn(p, r, "accept")
        self.assertFalse(context.policy(p, r)["critic"])
        self.assertTrue(context.policy(create(plan()), r)["critic"])
        r.update(candidate="rejected")
        context.learn(p, r, "reject")
        self.assertTrue(context.policy(p, r)["critic"])
        self.assertNotIn("price", (home() / "learning.json").read_text())

    def test_intake_cache(self):
        result = {
            "plan": plan(),
            "bindings": [dict(line=1, kind="requirement", issue="price", criterion="Exactly 250 cents")],
            "draft": [dict(path="price.json", content="250")],
        }
        with patch.object(agents, "invoke", return_value=(result, {"role": "intake"})) as call:
            p = intake.capture("a price")
            self.assertEqual(intake.capture("a price")["id"], p["id"])
            self.assertEqual(call.call_count, 1)

    def test_net_requires_ledger(self):
        p = create(plan())
        self.assertIsNone(report.brief(p)["net"])
        ledger = dict(project=p["id"], period="Q1", currency="EUR", costs="1.11", revenue="0.10")
        self.assertEqual(report.brief(p, ledger)["net"]["amount"], "-1.01")

    def test_mirror(self):
        root = home() / "repo"
        (root / "Assets/scenes").mkdir(parents=True)
        (root / "sbox-game.sbproj").touch()
        (root / "Assets/scenes/amsterdam.scene").touch()
        save(
            root / "Studio/Tickets.json",
            [
                dict(
                    id="KB-1",
                    title="Test",
                    criteria=["a"],
                    owner="art",
                    requires=[],
                    state="Active",
                    next="Review",
                )
            ],
        )
        save(root / "Studio/Dispatch.json", [dict(ticket="KB-1", id="a", human=True, task="Look")])
        p = kickback.sync(root)
        self.assertEqual(p["id"], kickback.sync(root)["id"])
        self.assertEqual(engine.run(p["id"])["admission"]["calls"], 0)
        with self.assertRaises(ValueError):
            engine.decide(p["id"], "kb-1", "accept", evidence=["ok"])

    def test_critic_loop_stops(self):
        p = create(plan(), settings={"attempts": 5})
        row = p["issues"]["price"]
        engine.failed(p, row, ValueError("Critique failed. Wrong price"))
        self.assertEqual(row["state"], "ready")
        engine.failed(p, row, ValueError("Critique failed. Wrong price"))
        self.assertEqual(row["state"], "blocked")
        self.assertEqual(observer.diagnose(p["id"])[0]["code"], "no-progress")

    def test_gh(self):
        spec = dict(repo="org/app", branch="studio/price", sha="a" * 40, base="main", checks=["verify"])
        pr = dict(
            head=dict(sha=spec["sha"], ref=spec["branch"], repo=dict(full_name=spec["repo"])),
            base=dict(ref="main"),
            merged=False,
            state="open",
            draft=False,
            mergeable_state="clean",
            number=4,
        )
        checks = [dict(name="verify", app=dict(slug="github-actions"), conclusion="success")]
        reviews = []

        def api(path):
            if "check-runs" in path:
                return dict(check_runs=checks, total_count=len(checks))
            if "reviews" in path:
                return reviews
            return dict(total_count=0)

        self.assertEqual(github.gate(api, spec, pr), "waiting on human review")
        spec["review"] = False
        self.assertEqual(github.gate(api, spec, pr), "eligible")
        reviews.append(
            dict(user=dict(login="reviewer"), state="CHANGES_REQUESTED", commit_id=spec["sha"])
        )
        self.assertEqual(github.gate(api, spec, pr), "changes requested")
        checks[0]["conclusion"] = "failure"
        self.assertNotEqual(github.gate(api, spec, pr), "eligible")
        checks.clear()
        self.assertNotEqual(github.gate(api, spec, pr), "eligible")
        pr["head"]["sha"] = "b" * 40
        with self.assertRaises(ValueError):
            github.gate(api, spec, pr)


class GitDelivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for key, value in {
            "STUDIO_HOME": temp.name,
            "STUDIO_TREES": str(Path(temp.name) / "trees"),
        }.items():
            if key in os.environ:
                self.addCleanup(os.environ.__setitem__, key, os.environ[key])
            else:
                self.addCleanup(os.environ.pop, key)
            os.environ[key] = value

    def manual(self, rules=None, command=None):
        p = create(
            plan(), mode="manual", settings=dict(contracts={"price": rules}, checks={"price": command})
        )
        save(location(p["id"]) / "inbox/price.json", {"price.json": "250"})
        return engine.run(p["id"])

    def test_auto(self):
        p = self.manual([dict(criterion="Exactly 250 cents", kind="json", file="price.json", value=250)])
        self.assertEqual(p["issues"]["price"]["state"], "done")
        self.assertEqual(load(Path(p["target"]) / "price.json"), 250)
        engine.decide(p["id"], "price", "retire")
        self.assertEqual(len(gitops.inventory(p)), 1)

    def test_false_check(self):
        p = self.manual(
            [dict(criterion="Exactly 250 cents", kind="command")],
            [sys.executable, "-c", "raise SystemExit(4)"],
        )
        self.assertEqual(observer.diagnose(p["id"])[0]["code"], "check-failed")
        self.assertFalse((Path(p["target"]) / "price.json").exists())

    def test_exact_approval_and_dirty_worktree(self):
        p = self.manual()
        r = p["issues"]["price"]
        for sha, observations in (("bad", ["a"]), (r["candidate"], [])):
            with self.assertRaises(ValueError):
                engine.decide(p["id"], "price", "accept", sha, evidence=observations)
        (Path(r["tree"]) / "local.txt").write_text("preserve")
        with self.assertRaises(ValueError):
            engine.decide(p["id"], "price", "accept", r["candidate"], evidence=["250"])
        self.assertEqual(observer.diagnose(p["id"])[0]["code"], "checkout")

    def test_independent_lanes_refresh_and_continue(self):
        p = intake.demo()
        p["settings"].clear()
        event(p, "review requested")
        uid = p["id"]
        p = engine.run(uid)
        self.assertEqual([r["state"] for r in p["issues"].values()], ["review", "review", "ready"])

        def decide(k, action):
            return engine.decide(
                uid, k, action, read(uid)["issues"][k]["candidate"], evidence=["observed"]
            )

        decide("pack", "accept")
        with self.assertRaises(ValueError):
            decide("invite", "accept")
        decide("invite", "refresh")
        decide("invite", "accept")
        self.assertEqual(engine.run(uid)["issues"]["guide"]["state"], "review")
        self.assertEqual(len(gitops.inventory(p)), 4)

    def test_deterministic_pipeline(self):
        p = intake.demo()
        p["settings"]["contracts"] = {
            k: [
                dict(
                    criterion=r["criteria"][0],
                    kind="contains",
                    file=r["files"][0],
                    value=p["instructions"],
                )
            ]
            for k, r in p["issues"].items()
        }
        event(p, "contracts")
        p = engine.run(p["id"])
        self.assertEqual(quality.retrospective(p)["integrated"], 3)
        self.assertEqual(quality.retrospective(engine.run(p["id"]))["attempts"], 3)


if __name__ == "__main__":
    unittest.main()
