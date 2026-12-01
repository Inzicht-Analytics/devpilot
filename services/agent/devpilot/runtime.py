"""Bounded, read-only runtime; no model credentials or mutation capability."""
import argparse
import json
import os
from .github_read import GitHubReadAdapter, GitHubItem, PILOT_REPOSITORY, GitHubReadError
from .trusted_registry import TrustedPlanRegistry, RegistryDenied
from .planning import gather_snapshot, PlanningDenied

from .code_generation import CodeChange, GenerationRequest, SourceFile, ProposalDenied, generate

MAX_TASKS = 5

class DeterministicMockModel:
    """Synthetic proposal only; never reads or writes repository files."""
    def propose(self, request):
        return (CodeChange("src/components/Card.tsx",
                           "export const Card = () => null;"),)

def mock_proposal(registry, task_id, model):
    task, plan = registry.resolve(task_id)
    if (plan.task_id != str(task.id) or plan.repository != task.repository
            or plan.title != task.title or not plan.requires_approval):
        raise ProposalDenied("trusted plan mismatch")
    # This revision is a fixture identifier, not a real repository commit.
    request = GenerationRequest(task.id, task.repository, "a" * 40,
                                plan.title,
                                (SourceFile("src/components/Card.tsx",
                                            "export const Card = () => 1;"),))
    return generate(request, model)


class MockAdapter:
    repository = PILOT_REPOSITORY
    def list_issues(self):
        return (GitHubItem(1, "Example issue", "open", ""),)
    def list_pull_requests(self):
        return ()

def run(adapter, count=1, *, propose_mock=False, alternative=None):
    # Alternatives are supplied by the trusted host, never by model output.
    if propose_mock and alternative is not None:
        raise ValueError("synthetic proposals cannot use alternative adapters")
    if propose_mock and type(adapter) is not MockAdapter:
        raise ValueError("synthetic proposals require mock adapter")
    if type(count) is not int or not 1 <= count <= MAX_TASKS:
        raise ValueError("task count outside runtime budget")
    snapshot = gather_snapshot(adapter, alternative=alternative)
    registry = TrustedPlanRegistry(capacity=count)
    results = []
    for _ in range(count):
        task_id = registry.enqueue("Review repository metadata")
        registry.plan(task_id, snapshot)
        task, plan = registry.resolve(task_id)
        results.append({"task_id": str(task.id), "status": task.status.value,
                        "observations": plan.observations,
                        "proposed_steps": plan.proposed_steps,
                        "requires_approval": plan.requires_approval})
        if propose_mock:
            proposal = mock_proposal(registry, task_id, DeterministicMockModel())
            results[-1]["proposal"] = {"synthetic": True, "paths": [c.path for c in proposal.changes],
                                       "requires_approval": True}
    return results

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-read", action="store_true")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--mock-proposal", action="store_true")
    args = parser.parse_args()
    try:
        adapter = GitHubReadAdapter(os.environ.get("DEVPILOT_READ_TOKEN", "")) if args.live_read else MockAdapter()
        results = run(adapter, args.count, propose_mock=args.mock_proposal)
    except (ValueError, GitHubReadError, PlanningDenied, RegistryDenied, ProposalDenied):
        parser.exit(1, "Runtime rejected input or repository read failed.\n")
    print(json.dumps({"mode": "live-read" if args.live_read else "mock",
                      "results": results}))

if __name__ == "__main__":
    main()
