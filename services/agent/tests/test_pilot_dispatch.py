from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from devpilot.execution_ledger import ExecutionDenied, ExecutionLedger, ExecutionState
from devpilot.github_read import GitHubReadAdapter, PILOT_REPOSITORY
from devpilot.pilot_collector import CollectionStatus, reconcile_execution
from devpilot.owner_auth import OwnerAuth
from devpilot.pilot_dispatch import DispatchStatus, MockDispatchTransport, simulate_dispatch
import test_pilot_receipt


class PilotDispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/"simulation.sqlite"
        self.key = b"x"*32
        self.auth = OwnerAuth("owner",self.key)
        self.token = self.auth.login(self.key)
        self.ledger = ExecutionLedger(self.path,self.auth,"owner",simulation=True)
        fixture = test_pilot_receipt.PilotReceiptTests()
        fixture.setUp()
        self.handoff = fixture.handoff
        self.base = self.handoff.request.commit_sha
        self.evidence = dict(run_id=100,run=fixture.run,jobs=fixture.jobs,
                             publish_job_id=102,publish_log=fixture.log,
                             pull_request=fixture.pr,commit=fixture.commit)
        self.ledger.register(self.handoff)

    def approve(self):
        return self.ledger.approve_simulation(self.handoff,self.token)

    def test_exact_dispatch_and_verified_receipt(self):
        approval = self.approve()
        transport = MockDispatchTransport(run_id=100)
        with patch.object(transport,"_send",wraps=transport._send) as send:
            result = simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(result.status,DispatchStatus.SIMULATED_ACCEPTED)
        self.assertEqual(result.run_id,100)
        request = send.call_args.args[0]
        self.assertEqual((request.repository,request.workflow,request.ref),
                         (PILOT_REPOSITORY,"devpilot-pilot.yml","main"))
        self.assertEqual(request.body(),{"ref":"main","inputs":self.handoff.workflow_inputs()})
        self.assertNotIn(self.handoff.patch_base64,repr(request))
        self.assertEqual(transport.calls,1)
        reader = GitHubReadAdapter("fixture")
        with (patch.object(reader, "read_pilot_run", return_value=self.evidence["run"]),
              patch.object(reader, "read_pilot_jobs",
                           return_value={"total_count":2,"jobs":self.evidence["jobs"]}),
              patch.object(reader, "read_pilot_job_log", return_value=self.evidence["publish_log"]),
              patch.object(reader, "read_pilot_pr", return_value=self.evidence["pull_request"]),
              patch.object(reader, "read_pilot_commit", return_value=self.evidence["commit"])):
            receipt = reconcile_execution(self.ledger,self.handoff,reader)
        self.assertEqual(receipt.status,CollectionStatus.VERIFIED)
        self.assertEqual(receipt.receipt.run_id,100)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state,ExecutionState.VERIFIED)
        with self.assertRaises(ExecutionDenied):
            simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(transport.calls,1)

    def test_owner_auth_and_scope(self):
        with self.assertRaises(ExecutionDenied):
            self.ledger.approve_simulation(self.handoff,"invalid")
        approval = self.approve()
        transport=MockDispatchTransport(run_id=100)
        for handoff,base in ((self.handoff,"f"*40),
                            (replace(self.handoff,request=replace(self.handoff.request,
                                                                 proposal_digest="f"*64)),self.base)):
            with self.assertRaises(ExecutionDenied):
                simulate_dispatch(self.ledger,handoff,approval,base,transport)
        with self.assertRaises(ExecutionDenied):
            simulate_dispatch(self.ledger,self.handoff,approval,self.base,object())
        self.assertEqual(transport.calls,0)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state,ExecutionState.PREPARED)

    def test_revoked_approval_never_sends(self):
        approval=self.approve()
        self.ledger.revoke_simulation(approval,self.token)
        transport=MockDispatchTransport()
        with self.assertRaises(ExecutionDenied):
            simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(transport.calls,0)

    def test_expiry(self):
        approval=self.ledger.approve_simulation(self.handoff,self.token,ttl_seconds=1)
        later=(datetime.now(timezone.utc)+timedelta(seconds=2)).isoformat()
        transport=MockDispatchTransport()
        with patch.object(ExecutionLedger,"_now",return_value=later), self.assertRaises(ExecutionDenied):
            simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(transport.calls,0)

    def test_unknown_outcome_persists_after_restart_and_never_retries(self):
        approval=self.approve()
        transport=MockDispatchTransport(unknown=True)
        result=simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(result.status,DispatchStatus.SIMULATED_UNKNOWN)
        auth=OwnerAuth("owner",self.key)
        ledger=ExecutionLedger(self.path,auth,"owner",simulation=True)
        self.assertEqual(ledger.get(self.handoff.request.task_id).state,ExecutionState.RESERVED)
        with self.assertRaises(ExecutionDenied):
            simulate_dispatch(ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(transport.calls,1)

    def test_concurrent_claim_sends_once(self):
        approval=self.approve()
        transport=MockDispatchTransport(run_id=100)
        def attempt(_):
            try:
                simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
                return True
            except ExecutionDenied:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes=list(pool.map(attempt,range(8)))
        self.assertEqual(outcomes.count(True),1)
        self.assertEqual(transport.calls,1)

    def test_normal_and_simulated_ledgers_cannot_mix(self):
        with self.assertRaises(ExecutionDenied):
            ExecutionLedger(self.path,self.auth,"owner")
        normal=ExecutionLedger(Path(self.temp.name)/"normal.sqlite",self.auth,"owner")
        normal.register(self.handoff)
        with self.assertRaises(ExecutionDenied):
            normal.approve_simulation(self.handoff,self.token)
        with self.assertRaises(ExecutionDenied):
            ExecutionLedger(normal.path,self.auth,"owner",simulation=True)
        self.assertEqual(normal.get(self.handoff.request.task_id).state,ExecutionState.PREPARED)

    def test_accepted_without_run_id_stays_reserved(self):
        approval=self.approve()
        transport=MockDispatchTransport()
        result=simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
        self.assertEqual(result.status,DispatchStatus.SIMULATED_ACCEPTED)
        self.assertIsNone(result.run_id)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state,ExecutionState.RESERVED)

    def test_transport_exception_does_not_reopen_claim(self):
        approval=self.approve()
        transport=MockDispatchTransport()
        with patch.object(transport,"_send",side_effect=TimeoutError) as send:
            result=simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
            self.assertEqual(result.status,DispatchStatus.SIMULATED_UNKNOWN)
            with self.assertRaises(ExecutionDenied):
                simulate_dispatch(self.ledger,self.handoff,approval,self.base,transport)
            self.assertEqual(send.call_count,1)
        self.assertEqual(self.ledger.get(self.handoff.request.task_id).state,ExecutionState.RESERVED)
