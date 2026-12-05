from dataclasses import replace
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

from devpilot.durable_test_approval import DurableTestApproval
from devpilot.execution_authorization import AuthorizationDenied, ExecutionAuthorization, GrantState
from devpilot.github_read import PILOT_REPOSITORY
from devpilot.orchestrator import create_task
from devpilot.owner_auth import OwnerAuth
from devpilot.planning import RepositorySnapshot, prepare_plan
from devpilot.sandbox import SandboxDenied, SandboxOperation, SandboxRequest
from devpilot.test_sandbox import CareerJourneyTestSandbox, SandboxTestResult, _run


HOST = {
    "OSType": "linux", "CgroupVersion": "2", "CgroupDriver": "systemd",
    "MemoryLimit": True, "SwapLimit": True, "CpuCfsQuota": True, "PidsLimit": True,
    "SecurityOptions": ["name=rootless", "name=seccomp,profile=builtin"],
}


class CareerJourneySandboxTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        connection = socket.socket(socket.AF_UNIX)
        self.addCleanup(connection.close)
        connection.bind(str(root / "docker.sock"))
        key = secrets.token_bytes(32)
        auth = OwnerAuth("owner", key)
        self.token = auth.login(key)
        approvals = DurableTestApproval(root / "approvals.sqlite", auth, "owner")
        self.ledger = ExecutionAuthorization(auth, test_approvals=approvals)
        task, plan = prepare_plan(create_task(PILOT_REPOSITORY, "Run Career Journey tests"),
                                  RepositorySnapshot(PILOT_REPOSITORY, (), ()))
        self.request = SandboxRequest(task.id, task.repository, "a" * 40, SandboxOperation.RUN_TESTS)
        approval = approvals.approve(self.request, self.token)
        self.grant = self.ledger.issue(self.request, self.token, task=task, plan=plan, approval_id=approval)
        self.sandbox = CareerJourneyTestSandbox(root, root / "docker.sock", self.ledger)

    def test_unavailable_limits_leave_grant_unspent(self):
        host = dict(HOST, PidsLimit=False)
        with patch("devpilot.test_sandbox._run", return_value=(0, json.dumps(host).encode(), False)) as run:
            with self.assertRaisesRegex(SandboxDenied, "enforced CPU, memory and process limits"):
                self.sandbox.execute(self.request, self.grant.id, self.token)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self.ledger.history(self.token)[-1].state, GrantState.ISSUED)

    def test_changed_commit_cannot_stage_source_or_create_container(self):
        with patch("devpilot.test_sandbox._run", return_value=(0, json.dumps(HOST).encode(), False)) as run:
            with self.assertRaises(AuthorizationDenied):
                self.sandbox.execute(replace(self.request, commit_sha="b" * 40), self.grant.id, self.token)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self.ledger.history(self.token)[-1].state, GrantState.ISSUED)

    def test_runs_the_approved_commit_with_isolation_and_removes_container(self):
        args_seen = []

        def command(args, *, deadline, limit, stdin=None):
            args_seen.append(args)
            if args[0] == "git":
                self.assertEqual(args[-1], self.request.commit_sha)
                return 0, b"source archive", False
            operation = args[5]
            if operation == "info":
                return 0, json.dumps(HOST).encode(), False
            if operation == "start":
                self.assertEqual(stdin.read(), b"source archive")
                self.assertEqual(limit, self.request.output_bytes)
                return 0, b"passed", True
            return 0, b"", False

        with patch("devpilot.test_sandbox._run", side_effect=command):
            result = self.sandbox.execute(self.request, self.grant.id, self.token)
        self.assertEqual(result, SandboxTestResult(0, "passed", True))
        self.assertEqual([args[5] for args in args_seen if args[0] == "docker"],
                         ["info", "create", "start", "rm"])
        create = args_seen[2]
        self.assertTrue({"--pull=never", "--network=none", "--read-only", "--user=1000:1000",
                         "--cap-drop=ALL", "--security-opt=no-new-privileges", "--memory=256m",
                         "--pids-limit=64", "--cpus=1", "--entrypoint=/usr/bin/timeout",
                         "--signal=KILL", "60s"}.issubset(create))
        self.assertNotIn("--mount", create)
        self.assertEqual(args_seen[-1][-1], create[create.index("--name") + 1])
        self.assertEqual(self.ledger.history(self.token)[-1].state, GrantState.CONSUMED)

    def test_stops_and_removes_container_on_timeout(self):
        outputs = [(0, json.dumps(HOST).encode(), False), (0, b"source archive", False),
                   (0, b"", False), subprocess.TimeoutExpired("docker start", 0), (0, b"", False)]
        with patch("devpilot.test_sandbox._run", side_effect=outputs) as run:
            with self.assertRaisesRegex(SandboxDenied, "time limit"):
                self.sandbox.execute(self.request, self.grant.id, self.token)
        self.assertEqual(run.call_args.args[0][5:7], ["rm", "--force"])

    def test_child_output_is_bounded(self):
        args = [sys.executable, "-c", "print('x' * 100000)"]
        self.assertEqual(_run(args, deadline=monotonic() + 5, limit=5), (0, b"xxxxx", True))
