from copy import deepcopy
from io import BytesIO
import json
from urllib.error import HTTPError
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from devpilot.execution_ledger import ExecutionLedger, ExecutionState
from devpilot.github_read import GitHubReadAdapter, GitHubReadError, PILOT_REPOSITORY
from devpilot.owner_auth import OwnerAuth
from devpilot.pilot_collector import CollectionStatus, reconcile_execution
import test_pilot_receipt


class PilotCollectorTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        auth = OwnerAuth("owner", b"x"*32)
        self.ledger = ExecutionLedger(Path(self.directory.name)/"runtime.sqlite", auth, "owner")
        fixture = test_pilot_receipt.PilotReceiptTests()
        fixture.setUp()
        self.handoff = fixture.handoff
        self.run, self.jobs, self.pr, self.commit, self.log = (
            fixture.run, fixture.jobs, fixture.pr, fixture.commit, fixture.log)
        self.ledger.register(self.handoff)
        self.ledger.reserve(self.handoff, auth.login(b"x"*32))
        self.calls = []
        self.location = "https://productionresultssa12.blob.core.windows.net/log?sig=fixture"
        self.reader = GitHubReadAdapter("fixture-token", transport=self.transport, sleep=lambda _: None)

    def transport(self, request, timeout):
        self.calls.append(request)
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(timeout, 10)
        url = request.full_url
        if url == self.location:
            self.assertIsNone(request.get_header("Authorization"))
            return BytesIO(self.log.encode())
        self.assertEqual(request.get_header("Authorization"), "Bearer fixture-token")
        base = "https://api.github.com/repos/" + PILOT_REPOSITORY
        self.assertTrue(url.startswith(base+"/"))
        path = url[len(base):]
        if path == "/actions/jobs/102/logs":
            raise HTTPError(url, 302, "Found", {"Location":self.location}, BytesIO())
        data = {"/actions/runs/100":self.run,
                "/actions/runs/100/attempts/1/jobs?per_page=30":{"total_count":2,"jobs":self.jobs},
                "/pulls/14":self.pr,
                "/git/commits/" + self.commit["sha"]:self.commit}[path]
        return BytesIO(json.dumps(data).encode())

    def observe(self):
        self.ledger.observe_run(self.handoff, 100)

    def reconcile(self):
        return reconcile_execution(self.ledger,self.handoff,self.reader)

    def test_success_collects_six_gets_and_persists_receipt(self):
        self.observe()
        result = self.reconcile()
        self.assertEqual(result.status, CollectionStatus.VERIFIED)
        self.assertEqual(result.receipt.run_id, 100)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state, ExecutionState.VERIFIED)
        self.assertEqual(len(self.calls),6)
        self.assertEqual(self.reconcile(),result)
        self.assertEqual(len(self.calls),6)

    def test_reserved_without_run_never_guesses_or_reads(self):
        self.assertEqual(self.reconcile().status, CollectionStatus.RECONCILIATION_REQUIRED)
        self.assertEqual(self.calls, [])

    def test_pending_failure_and_wrong_run_only_read_metadata(self):
        self.observe()
        self.run["status"] = "in_progress"
        self.assertEqual(self.reconcile().status, CollectionStatus.PENDING)
        self.run.update(status="completed", conclusion="cancelled")
        result = self.reconcile()
        self.assertEqual((result.status,result.conclusion),(CollectionStatus.FAILED,"cancelled"))
        self.run.update(head_sha="f"*40)
        self.assertEqual(self.reconcile().status, CollectionStatus.UNVERIFIED)
        self.assertEqual(len(self.calls),3)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state, ExecutionState.RUN_OBSERVED)

    def test_wrong_job_never_downloads_log(self):
        self.observe()
        self.jobs[1]["run_id"] = 999
        self.assertEqual(self.reconcile().status,CollectionStatus.UNVERIFIED)
        self.assertEqual(len(self.calls),2)

    def test_tampered_tree_or_ambiguous_pr_never_verifies(self):
        self.observe()
        original = self.log
        self.log += f"\n2026-12-06T16:41:49.0Z https://github.com/{PILOT_REPOSITORY}/pull/15\n"
        self.assertEqual(self.reconcile().status, CollectionStatus.UNVERIFIED)
        self.assertEqual(len(self.calls),4)
        self.log = original
        self.commit["tree"]["sha"]="f"*40
        self.assertEqual(self.reconcile().status, CollectionStatus.UNVERIFIED)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state, ExecutionState.RUN_OBSERVED)

    def test_signed_download_no_credentials_and_rejects_other_hosts(self):
        for bad in ("http://productionresultssa12.blob.core.windows.net/log?sig=fixture",
                    "https://evil.example/log?sig=fixture",
                    "https://productionresultssa12.blob.core.windows.net.evil.example/log?sig=fixture",
                    "https://user@productionresultssa12.blob.core.windows.net/log?sig=fixture",
                    "https://productionresultssa12.blob.core.windows.net:444/log?sig=fixture",
                    "https://productionresultssa12.blob.core.windows.net/log"):
            self.location = bad
            self.calls.clear()
            with self.subTest(location=bad), self.assertRaises(GitHubReadError):
                self.reader.read_pilot_job_log(102)
            self.assertEqual(len(self.calls),1)

    def test_log_failure_returns_safe_status_no_write_retry(self):
        self.observe()
        self.location = "https://evil.example/log?sig=fixture"
        result = self.reconcile()
        self.assertEqual(result.status,CollectionStatus.READ_UNAVAILABLE)
        self.assertEqual(len(self.calls),3)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state,ExecutionState.RUN_OBSERVED)

    def test_metadata_transient_read_retry_is_bounded(self):
        self.observe()
        calls=[]
        def transient(request,timeout):
            calls.append(request)
            raise HTTPError(request.full_url,503,"unavailable",{},BytesIO())
        reader=GitHubReadAdapter("fixture",transport=transient,sleep=lambda _:None)
        result=reconcile_execution(self.ledger,self.handoff,reader)
        self.assertEqual(result.status,CollectionStatus.READ_UNAVAILABLE)
        self.assertEqual(len(calls),3)
        self.assertTrue(all(r.get_method()=="GET" for r in calls))
