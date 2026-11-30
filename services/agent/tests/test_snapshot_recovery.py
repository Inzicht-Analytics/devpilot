"""Task-level fallback must preserve read policy and repository scope."""
import unittest
from unittest.mock import Mock

from devpilot.github_read import PILOT_REPOSITORY, GitHubReadError, TransientReadExhausted
from devpilot.planning import gather_snapshot, PlanningDenied


def adapter(repository=PILOT_REPOSITORY):
    result = Mock()
    result.repository = repository
    result.list_issues.return_value = ()
    result.list_pull_requests.return_value = ()
    return result


class SnapshotRecoveryTests(unittest.TestCase):
    def test_transient_exhaustion_restarts_snapshot_on_alternative(self):
        primary, alternative = adapter(), adapter()
        primary.list_pull_requests.side_effect = TransientReadExhausted("exhausted")
        snapshot = gather_snapshot(primary, alternative=alternative)
        self.assertEqual(snapshot.repository, PILOT_REPOSITORY)
        alternative.list_issues.assert_called_once_with()
        alternative.list_pull_requests.assert_called_once_with()

    def test_permanent_failure_never_uses_alternative(self):
        primary, alternative = adapter(), adapter()
        primary.list_issues.side_effect = GitHubReadError("denied")
        with self.assertRaises(GitHubReadError):
            gather_snapshot(primary, alternative=alternative)
        alternative.list_issues.assert_not_called()

    def test_wrong_repository_alternative_is_rejected(self):
        primary, alternative = adapter(), adapter("other/repository")
        primary.list_issues.side_effect = TransientReadExhausted("exhausted")
        with self.assertRaises(PlanningDenied):
            gather_snapshot(primary, alternative=alternative)
        alternative.list_issues.assert_not_called()

    def test_alternative_exhaustion_is_terminal(self):
        primary, alternative = adapter(), adapter()
        primary.list_issues.side_effect = TransientReadExhausted("primary")
        alternative.list_issues.side_effect = TransientReadExhausted("alternative")
        with self.assertRaises(TransientReadExhausted):
            gather_snapshot(primary, alternative=alternative)
        primary.list_issues.assert_called_once_with()
        alternative.list_issues.assert_called_once_with()
