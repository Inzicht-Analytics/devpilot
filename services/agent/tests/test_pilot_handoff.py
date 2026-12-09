import base64
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from devpilot.code_generation import CodeChange, CodeProposal, GenerationRequest, SourceFile, ProposalDenied
from devpilot.github_read import GitHubReadAdapter, PILOT_REPOSITORY
from devpilot.orchestrator import create_task
from devpilot.planning import RepositorySnapshot, prepare_plan
from devpilot.plan_linkage import PlanLinkageDenied
from devpilot.pilot_handoff import prepare_pilot_handoff, PilotHandoffDenied
from devpilot.source_verification import SourceVerifier, SourceVerificationDenied
from devpilot.proposal_validation import dry_run_request


class PilotHandoffTests(unittest.TestCase):
    path = "src/components/DiscoveryDashboard.tsx"
    original = "export const label = 'Waiting';\n"
    updated = "export const label = 'Ready';\n"

    def setUp(self):
        self.sha = "a" * 40
        self.task, self.plan = prepare_plan(
            create_task(PILOT_REPOSITORY, "Improve discovery notice"),
            RepositorySnapshot(PILOT_REPOSITORY, (), ()),
        )
        self.reader = GitHubReadAdapter("test-only")
        self.verifier = SourceVerifier(self.reader)

    def proposal(self, path=None, original=None, updated=None):
        path = path or self.path
        return CodeProposal(
            GenerationRequest(self.task.id, PILOT_REPOSITORY, self.sha,
                              self.plan.title,
                              (SourceFile(path, original if original is not None else self.original),)),
            (CodeChange(path, updated if updated is not None else self.updated),),
        )

    def prepare(self, proposal, trusted_commit=None):
        return prepare_pilot_handoff(self.task, self.plan, proposal,
                                     trusted_commit or self.sha, self.verifier)

    def test_exact_workflow_inputs_and_patch_round_trip(self):
        proposal = self.proposal()
        with patch.object(self.reader, "read_source", return_value=self.original) as read:
            handoff = self.prepare(proposal)
            self.assertEqual(handoff, self.prepare(proposal))
        self.assertEqual(read.call_count, 2)
        self.assertEqual(handoff.request, dry_run_request(proposal, self.sha))
        self.assertEqual(handoff.workflow, "devpilot-pilot.yml")
        self.assertEqual(handoff.ref, "main")
        self.assertTrue(handoff.requires_owner_approval)
        inputs = handoff.workflow_inputs()
        self.assertEqual(set(inputs), {"proposal_base", "proposal_sha256", "proposal_patch"})
        self.assertEqual(inputs["proposal_base"], self.sha)
        raw = base64.b64decode(inputs["proposal_patch"], validate=True)
        self.assertEqual(sha256(raw).hexdigest(), inputs["proposal_sha256"])
        self.assertNotIn(inputs["proposal_patch"], repr(handoff))
        with TemporaryDirectory() as directory:
            repo = Path(directory)
            target = repo / self.path
            target.parent.mkdir(parents=True)
            target.write_text(self.original)
            def git(*args, input=None):
                return subprocess.run(["git", "-c", "core.autocrlf=false", *args],
                                      cwd=repo, input=input, check=True,
                                      capture_output=True, timeout=5).stdout
            git("init", "--object-format=sha1", "--quiet")
            git("add", self.path)
            git("apply", "--index", "--whitespace=error", "-", input=raw)
            self.assertEqual(git("show", f":{self.path}"), self.updated.encode())
        inputs["proposal_patch"] = "changed"
        self.assertNotEqual(handoff.workflow_inputs()["proposal_patch"], "changed")

    def test_rejects_other_path_before_source_read(self):
        with patch.object(self.reader, "read_source") as read:
            with self.assertRaises(PilotHandoffDenied):
                self.prepare(self.proposal(path="src/components/Card.tsx"))
            read.assert_not_called()

    def test_rejects_wrong_task_and_stale_base_before_source_read(self):
        proposal = self.proposal()
        unrelated = replace(proposal, request=replace(proposal.request, task_id=uuid4()))
        with patch.object(self.reader, "read_source") as read:
            with self.assertRaises(PlanLinkageDenied):
                self.prepare(unrelated)
            with self.assertRaises(ProposalDenied):
                self.prepare(proposal, "b" * 40)
            read.assert_not_called()

    def test_rejects_source_mismatch(self):
        with patch.object(self.reader, "read_source", return_value="unexpected"):
            with self.assertRaises(SourceVerificationDenied):
                self.prepare(self.proposal())

    def test_rejects_patch_over_workflow_byte_limit(self):
        old, new = "old" * 7000 + "\n", "new" * 7000 + "\n"
        with patch.object(self.reader, "read_source", return_value=old):
            with self.assertRaises(PilotHandoffDenied):
                self.prepare(self.proposal(original=old, updated=new))

    def test_rejects_multiple_changes(self):
        proposal = self.proposal()
        proposal = replace(proposal, changes=proposal.changes + proposal.changes)
        with patch.object(self.reader, "read_source") as read:
            with self.assertRaises(PilotHandoffDenied):
                self.prepare(proposal)
            read.assert_not_called()
