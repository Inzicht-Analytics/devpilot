"""Credential-free integration fixture; never executes or writes a proposal."""
import unittest
from dataclasses import replace
from devpilot.code_generation import (
    CodeChange, GenerationRequest, SourceFile, ProposalDenied, generate,
)
from devpilot.runtime import MockAdapter
from devpilot.planning import gather_snapshot
from devpilot.trusted_registry import TrustedPlanRegistry, RegistryDenied
from devpilot.github_read import PILOT_REPOSITORY


class DeterministicFixtureModel:
    """Fixed synthetic response, not a live reasoning provider."""
    def propose(self, request):
        return (CodeChange("src/components/Card.tsx",
                           "export const Card = () => null;"),)


class MockProposalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.registry = TrustedPlanRegistry(capacity=1)
        self.task_id = self.registry.enqueue("Review synthetic card")
        self.snapshot = gather_snapshot(MockAdapter())
        self.registry.plan(self.task_id, self.snapshot)

    def request(self, task_id):
        task, plan = self.registry.resolve(task_id)
        return GenerationRequest(task.id, PILOT_REPOSITORY, "a" * 40,
                                 "Review synthetic card",
                                 (SourceFile("src/components/Card.tsx",
                                             "export const Card = () => 1;"),))

    def test_repeatable_proposal_preserves_pending_plan(self):
        request = self.request(self.task_id)
        first = generate(request, DeterministicFixtureModel())
        second = generate(request, DeterministicFixtureModel())
        self.assertEqual(first, second)
        self.assertEqual(first.request.task_id, self.task_id)
        self.assertEqual(self.registry.resolve(self.task_id)[0].id, self.task_id)
        self.assertEqual(request.sources[0].content, "export const Card = () => 1;")

    def test_unknown_task_rejected_before_generation(self):
        from uuid import uuid4
        with self.assertRaises(RegistryDenied):
            self.request(uuid4())

    def test_fixture_output_outside_supplied_source_rejected(self):
        request = replace(self.request(self.task_id),
                          sources=(SourceFile("src/pages/Home.tsx", "old"),))
        with self.assertRaises(ProposalDenied):
            generate(request, DeterministicFixtureModel())

    def test_non_pilot_repository_rejected(self):
        request = replace(self.request(self.task_id), repository="other/repo")
        with self.assertRaises(ProposalDenied):
            generate(request, DeterministicFixtureModel())
