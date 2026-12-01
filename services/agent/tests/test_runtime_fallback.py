"""Integration checks for host-supplied runtime read alternatives."""
import unittest
from unittest.mock import Mock

from devpilot.github_read import PILOT_REPOSITORY, GitHubReadError, TransientReadExhausted
from devpilot.planning import PlanningDenied
from devpilot.runtime import MockAdapter, run


def adapter(repository=PILOT_REPOSITORY):
    result = Mock()
    result.repository = repository
    result.list_issues.return_value = ()
    result.list_pull_requests.return_value = ()
    return result


class RuntimeFallbackTests(unittest.TestCase):
    def test_fallback_preserves_approval(self):
        primary, alternative = adapter(), adapter()
        primary.list_pull_requests.side_effect = TransientReadExhausted("exhausted")
        results = run(primary, 2, alternative=alternative)
        self.assertEqual(len(results), 2)
        for result in results:
            self.assertEqual(result["status"], "awaiting_approval")
            self.assertTrue(result["requires_approval"])
        alternative.list_issues.assert_called_once_with()
        alternative.list_pull_requests.assert_called_once_with()

    def test_permanent_failure_does_not_fallback(self):
        primary, alternative = adapter(), adapter()
        primary.list_issues.side_effect = GitHubReadError("denied")
        with self.assertRaises(GitHubReadError):
            run(primary, alternative=alternative)
        alternative.list_issues.assert_not_called()

    def test_alternative_scope_is_enforced(self):
        primary, alternative = adapter(), adapter("other/repository")
        primary.list_issues.side_effect = TransientReadExhausted("exhausted")
        with self.assertRaises(PlanningDenied):
            run(primary, alternative=alternative)
        alternative.list_issues.assert_not_called()

    def test_synthetic_proposals_cannot_use_alternative(self):
        alternative = adapter()
        with self.assertRaises(ValueError):
            run(MockAdapter(), propose_mock=True, alternative=alternative)
        alternative.list_issues.assert_not_called()

    def test_both_adapters_exhausted_terminates(self):
        primary, alternative = adapter(), adapter()
        primary.list_issues.side_effect = TransientReadExhausted("primary exhausted")
        alternative.list_issues.side_effect = TransientReadExhausted("alternative exhausted")
        with self.assertRaises(TransientReadExhausted):
            run(primary, alternative=alternative)
        primary.list_issues.assert_called_once_with()
        alternative.list_issues.assert_called_once_with()
        primary.list_pull_requests.assert_not_called()
        alternative.list_pull_requests.assert_not_called()

    def test_same_adapter_is_not_retried_as_fallback(self):
        primary = adapter()
        primary.list_issues.side_effect = TransientReadExhausted("exhausted")
        with self.assertRaises(TransientReadExhausted):
            run(primary, alternative=primary)
        primary.list_issues.assert_called_once_with()
        primary.list_pull_requests.assert_not_called()
