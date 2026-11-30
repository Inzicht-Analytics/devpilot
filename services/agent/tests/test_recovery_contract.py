"""Recovery acceptance contract for the read-only GitHub adapter."""
import io
import unittest
from urllib.error import HTTPError
from devpilot.github_read import GitHubReadAdapter, GitHubReadError, TransientReadExhausted


class RecoveryContract(unittest.TestCase):
    def test_transient_http_failure_recovers(self):
        calls = []
        delays = []
        def transport(request, timeout):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise HTTPError(request.full_url, 503, "unavailable", {}, None)
            return io.BytesIO(b"[]")
        adapter = GitHubReadAdapter("fixture-token", transport=transport, sleep=delays.append)
        self.assertEqual(adapter.list_issues(), ())
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(delays, [0.25])

    def test_permanent_http_failure_is_not_retried(self):
        calls = []
        delays = []
        def transport(request, timeout):
            calls.append(request.full_url)
            raise HTTPError(request.full_url, 403, "forbidden", {}, None)
        adapter = GitHubReadAdapter("fixture-token", transport=transport, sleep=delays.append)
        with self.assertRaises(GitHubReadError) as caught:
            adapter.list_issues()
        self.assertNotIsInstance(caught.exception, TransientReadExhausted)
        self.assertEqual(len(calls), 1)
        self.assertEqual(delays, [])

    def test_persistent_transient_failure_is_bounded(self):
        calls = []
        delays = []
        def transport(request, timeout):
            calls.append(request.full_url)
            raise HTTPError(request.full_url, 503, "unavailable", {}, None)
        adapter = GitHubReadAdapter("fixture-token", transport=transport, sleep=delays.append)
        with self.assertRaises(TransientReadExhausted):
            adapter.list_issues()
        self.assertEqual(len(calls), 3)
        self.assertEqual(delays, [0.25, 0.5])
