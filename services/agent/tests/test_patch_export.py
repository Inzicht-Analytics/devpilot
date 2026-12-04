from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from devpilot.code_generation import CodeChange, CodeProposal, GenerationRequest, ProposalDenied, SourceFile
from devpilot.github_read import GitHubReadAdapter, PILOT_REPOSITORY
from devpilot.patch_export import export_patch
from devpilot.proposal_validation import dry_run_request
from devpilot.source_verification import SourceVerificationDenied, SourceVerifier


class PatchExportTests(unittest.TestCase):
    def setUp(self):
        self.sha = "a" * 40
        self.path = "src/components/Status.tsx"
        self.reader = GitHubReadAdapter("test-token")
        self.verifier = SourceVerifier(self.reader)

    def proposal(self, source, replacement):
        request = GenerationRequest(uuid4(), PILOT_REPOSITORY, self.sha,
                                    "Update the status label", (SourceFile(self.path, source),))
        return CodeProposal(request, (CodeChange(self.path, replacement),))

    def test_patch_round_trips_through_git_with_original_line_endings(self):
        examples = (
            ("", "export const label = 'Ready';\n"),
            ("export const label = 'Waiting';", "export const label = 'Ready';"),
            ("first\r\nsecond\r\n", "first\r\nready\r\n"),
        )
        for original, updated in examples:
            with self.subTest(original=original, updated=updated), TemporaryDirectory() as directory:
                repo = Path(directory)
                target = repo / self.path
                target.parent.mkdir(parents=True)
                target.write_bytes(original.encode())
                proposal = self.proposal(original, updated)

                with patch.object(self.reader, "read_source", return_value=original) as read:
                    artifact = export_patch(proposal, self.sha, self.verifier)
                read.assert_called_once_with(self.sha, self.path)
                self.assertEqual(artifact.request, dry_run_request(proposal, self.sha))
                self.assertEqual(artifact.sha256, sha256(artifact.content).hexdigest())
                self.assertEqual(target.read_bytes(), original.encode())

                def git(*args, input=None):
                    return subprocess.run(["git", "-c", "core.autocrlf=false", *args],
                                          cwd=repo, input=input, check=True, capture_output=True,
                                          timeout=5).stdout

                git("init", "--object-format=sha1", "--quiet")
                git("add", self.path)
                git("apply", "--index", "--whitespace=nowarn", "-", input=artifact.content)
                self.assertEqual(git("show", f":{self.path}"), updated.encode())
                self.assertEqual(target.read_bytes(), updated.encode())

    def test_stale_or_different_original_source_cannot_be_exported(self):
        proposal = self.proposal("waiting\n", "ready\n")
        with patch.object(self.reader, "read_source", return_value="different\n") as read:
            with self.assertRaises(ProposalDenied):
                export_patch(proposal, "b" * 40, self.verifier)
            read.assert_not_called()
            with self.assertRaises(SourceVerificationDenied):
                export_patch(proposal, self.sha, self.verifier)

    def test_invalid_paths_and_missing_verifier_are_rejected(self):
        proposal = self.proposal("waiting\n", "ready\n")
        forged = replace(proposal, changes=(CodeChange(".github/workflows/test.yml", "bad\n"),))
        with patch.object(self.reader, "read_source") as read:
            with self.assertRaises(ProposalDenied):
                export_patch(forged, self.sha, self.verifier)
            with self.assertRaises(SourceVerificationDenied):
                export_patch(proposal, self.sha, None)
            read.assert_not_called()
