import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from devpilot.execution_ledger import ExecutionDenied, ExecutionLedger, ExecutionState
from devpilot.owner_auth import OwnerAuth
from devpilot.pilot_receipt import ReceiptDenied
import test_pilot_receipt


class ExecutionLedgerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "runtime.sqlite"
        self.key = b"x"*32
        self.auth = OwnerAuth("owner", self.key)
        self.token = self.auth.login(self.key)
        self.ledger = ExecutionLedger(self.path, self.auth, "owner")
        # Reuse the exact receiver evidence fixture, not a stubbed verifier.
        fixture = test_pilot_receipt.PilotReceiptTests()
        fixture.setUp()
        self.handoff = fixture.handoff
        self.evidence = dict(run_id=100, run=fixture.run, jobs=fixture.jobs,
                             publish_job_id=102, publish_log=fixture.log,
                             pull_request=fixture.pr, commit=fixture.commit)

    def test_restart_keeps_reservation_and_verified_receipt(self):
        h = self.handoff
        self.assertEqual(self.ledger.register(h).state, ExecutionState.PREPARED)
        self.assertEqual(self.ledger.reserve(h, self.token).state, ExecutionState.RESERVED)
        # A new process has no old owner session but sees the reserved intent.
        auth = OwnerAuth("owner", self.key)
        reopened = ExecutionLedger(self.path, auth, "owner")
        self.assertEqual(reopened.get(h.request.task_id).state, ExecutionState.RESERVED)
        with self.assertRaises(ExecutionDenied):
            reopened.reserve(h, auth.login(self.key))
        record = reopened.observe_run(h, 100)
        self.assertEqual(record.state, ExecutionState.RUN_OBSERVED)
        self.assertEqual(reopened.observe_run(h, 100), record)
        verified = reopened.verify_and_record(h, **self.evidence)
        self.assertEqual(verified.state, ExecutionState.VERIFIED)
        self.assertEqual(verified.receipt.run_id, 100)
        self.assertEqual(verified.receipt.patch_sha256, h.patch_sha256)
        self.assertEqual(ExecutionLedger(self.path, auth, "owner").get(h.request.task_id), verified)
        self.evidence["pull_request"]["draft"] = False
        self.assertEqual(reopened.verify_and_record(h, **self.evidence), verified)
        self.assertTrue(verified.receipt.draft)

    def test_owner_authentication_and_exact_binding(self):
        h = self.handoff
        self.ledger.register(h)
        with self.assertRaises(ExecutionDenied):
            self.ledger.reserve(h, "invalid")
        self.auth.revoke(self.token)
        with self.assertRaises(ExecutionDenied):
            self.ledger.reserve(h, self.token)
        wrong = replace(h, request=replace(h.request, proposal_digest="e"*64))
        with self.assertRaises(ExecutionDenied):
            self.ledger.reserve(wrong, self.auth.login(self.key))
        self.assertEqual(self.ledger.get(h.request.task_id).state, ExecutionState.PREPARED)

    def test_concurrent_reservations_only_one_wins(self):
        h = self.handoff
        self.ledger.register(h)
        def claim(_):
            try:
                ExecutionLedger(self.path, self.auth, "owner").reserve(h, self.token)
                return True
            except ExecutionDenied:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(claim, range(8)))
        self.assertEqual(outcomes.count(True), 1)
        self.assertEqual(self.ledger.get(h.request.task_id).state, ExecutionState.RESERVED)

    def test_duplicate_patch_and_run_across_tasks_denied(self):
        h = self.handoff
        self.ledger.register(h)
        duplicate = replace(h, request=replace(h.request, task_id=uuid4()))
        with self.assertRaises(ExecutionDenied):
            self.ledger.register(duplicate)
        raw = b"different patch"
        other = replace(duplicate, patch_sha256=sha256(raw).hexdigest(),
                        patch_base64=base64.b64encode(raw).decode("ascii"))
        self.ledger.register(other)
        for item in (h, other):
            self.ledger.reserve(item, self.token)
        self.ledger.observe_run(h, 100)
        with self.assertRaises(ExecutionDenied):
            self.ledger.observe_run(other, 100)
        self.assertEqual(self.ledger.get(other.request.task_id).state, ExecutionState.RESERVED)

    def test_invalid_receipt_or_unbound_run_cannot_verify(self):
        h = self.handoff
        self.ledger.register(h)
        with self.assertRaises(ExecutionDenied):
            self.ledger.observe_run(h, 100)
        self.ledger.reserve(h, self.token)
        with self.assertRaises(ExecutionDenied):
            self.ledger.verify_and_record(h, **self.evidence)
        for invalid in (True, 0, -1, 2**63):
            with self.assertRaises(ExecutionDenied):
                self.ledger.observe_run(h, invalid)
        self.ledger.observe_run(h, 999)
        with self.assertRaises(ExecutionDenied):
            self.ledger.observe_run(h, 100)
        with self.assertRaises(ExecutionDenied):
            self.ledger.verify_and_record(h, **self.evidence)
        with self.assertRaises(ReceiptDenied):
            self.ledger.verify_and_record(h, **dict(self.evidence, publish_log=""))
        self.assertEqual(self.ledger.get(h.request.task_id).state, ExecutionState.RUN_OBSERVED)

    def test_idempotent_registration_no_patch_or_token_stored(self):
        h = self.handoff
        first = self.ledger.register(h)
        self.assertEqual(self.ledger.register(h), first)
        self.ledger.reserve(h, self.token)
        self.assertEqual(self.ledger.register(h).state, ExecutionState.RESERVED)
        self.assertNotIn(h.patch_base64.encode(), self.path.read_bytes())
        self.assertNotIn(self.token.encode(), self.path.read_bytes())
        with self.assertRaises(ExecutionDenied):
            self.ledger.register(replace(h, patch_base64="YQ=="))
        self.assertIsNone(ExecutionLedger(self.path, OwnerAuth("other", self.key), "other").get(h.request.task_id))
