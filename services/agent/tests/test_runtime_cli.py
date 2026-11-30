"""Exercise the real CLI in an isolated subprocess without credentials or network."""
import json
import os
import subprocess
import sys
import unittest


class RuntimeCliTests(unittest.TestCase):
    def invoke(self, *args):
        env = dict(os.environ)
        env.pop("DEVPILOT_READ_TOKEN", None)
        return subprocess.run(
            [sys.executable, "-m", "devpilot.runtime", *args],
            capture_output=True, text=True, timeout=10, env=env,
        )

    def test_three_read_only_plans(self):
        completed = self.invoke("--count", "3")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["mode"], "mock")
        results = payload["results"]
        self.assertEqual(len(results), 3)
        self.assertEqual(len({r["task_id"] for r in results}), 3)
        for result in results:
            self.assertEqual(result["status"], "awaiting_approval")
            self.assertIs(result["requires_approval"], True)

    def test_invalid_budget_fails_closed(self):
        for count in ("0", "6", "-1", "not-an-integer"):
            with self.subTest(count=count):
                completed = self.invoke("--count", count)
                self.assertNotEqual(completed.returncode, 0)
                self.assertEqual(completed.stdout, "")


if __name__ == "__main__":
    unittest.main()
