"""Exercise the actual synthetic proposal runtime, without credentials."""
import json
import os
import subprocess
import sys
import unittest

from devpilot.runtime import MockAdapter, run


class RuntimeMockProposalTests(unittest.TestCase):
    def test_three_tasks_via_cli(self):
        env = dict(os.environ)
        env.pop("DEVPILOT_READ_TOKEN", None)
        result = subprocess.run(
            [sys.executable, "-m", "devpilot.runtime", "--mock-proposal", "--count", "3"],
            capture_output=True, text=True, timeout=15, env=env, check=True,
        )
        payload = json.loads(result.stdout)
        self.assertEqual(payload["mode"], "mock")
        tasks = payload["results"]
        self.assertEqual(len(tasks), 3)
        self.assertEqual(len({task["task_id"] for task in tasks}), 3)
        for task in tasks:
            self.assertTrue(task["requires_approval"])
            self.assertEqual(task["proposal"], {
                "synthetic": True, "paths": ["src/components/Card.tsx"],
                "requires_approval": True,
            })

    def test_non_mock_adapter_rejected_before_read(self):
        class ForbiddenAdapter:
            def list_issues(self):
                raise AssertionError("must not read")
        with self.assertRaises(ValueError):
            run(ForbiddenAdapter(), propose_mock=True)

    def test_invalid_budget_rejected(self):
        for count in (0, 6, True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                run(MockAdapter(), count, propose_mock=True)

    def test_proposals_are_repeatable(self):
        first = run(MockAdapter(), propose_mock=True)[0]["proposal"]
        second = run(MockAdapter(), propose_mock=True)[0]["proposal"]
        self.assertEqual(first, second)

    def test_live_and_mock_flags_fail_closed(self):
        env = dict(os.environ)
        env.pop("DEVPILOT_READ_TOKEN", None)
        result = subprocess.run(
            [sys.executable, "-m", "devpilot.runtime", "--live-read", "--mock-proposal"],
            capture_output=True, text=True, timeout=15, env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
