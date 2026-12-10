import io
import json
import unittest

from devpilot.ci_triage import PublicCIReader, TriageError, triage
from devpilot.github_read import PILOT_REPOSITORY

HEAD = "a" * 40


def run(conclusion="failure"):
    return {"repository": {"full_name": PILOT_REPOSITORY}, "id": 1,
            "head_sha": HEAD, "run_attempt": 1, "status": "completed",
            "conclusion": conclusion}


def job(conclusion="failure", steps=None):
    return {"id": 2, "run_id": 1, "head_sha": HEAD, "run_attempt": 1,
            "status": "completed", "conclusion": conclusion, "steps": steps or []}


def classify(r, *jobs):
    return triage(1, HEAD, 1, r, {"total_count": len(jobs), "jobs": list(jobs)})


class CITriageTests(unittest.TestCase):
    def test_zero_jobs_is_not_a_code_failure(self):
        self.assertEqual(classify(run())["category"], "failure_no_jobs")

    def test_failure_without_failed_step_is_unlocalized(self):
        self.assertEqual(classify(run(), job())["category"], "failure_unlocalized")

    def test_failed_step_is_localized_without_emitting_untrusted_name(self):
        result = classify(run(), job(steps=[{"number": 4, "status": "completed",
                                           "conclusion": "failure", "name": "untrusted"}]))
        self.assertEqual(result["category"], "failure_step_observed")
        self.assertEqual(result["failed_jobs"], [{"job_id": 2, "failed_step_numbers": [4]}])
        self.assertNotIn("untrusted", json.dumps(result))

    def test_success_requires_observed_job(self):
        self.assertEqual(classify(run("success"))["category"], "inconclusive")
        self.assertEqual(classify(run("success"), job("success"))["category"], "success")
        self.assertEqual(classify(run("success"), job())["category"], "inconclusive")

    def test_pending_does_not_recommend_fix(self):
        self.assertEqual(classify(dict(run(), status="in_progress"))["category"],
                         "pending_or_unknown")

    def test_mismatch_rejected(self):
        for bad in (dict(run(), head_sha="b"*40), dict(run(), run_attempt=2),
                    dict(run(), repository={"full_name": "other/repo"})):
            with self.subTest(bad=bad), self.assertRaises(TriageError):
                classify(bad)
        with self.assertRaises(TriageError):
            classify(run(), dict(job(), head_sha="b"*40))
        with self.assertRaises(TriageError):
            classify(run(), job(), job())
        with self.assertRaises(TriageError):
            triage(1, HEAD, 1, run(), {"total_count": 2, "jobs": [job()]})

    def test_read_transport_is_bounded_exact_and_credential_free(self):
        calls = []
        payloads = [run(), {"total_count": 0, "jobs": []}]
        def transport(request, timeout):
            calls.append(request)
            return io.BytesIO(json.dumps(payloads.pop(0)).encode())
        self.assertEqual(PublicCIReader(transport=transport).inspect(1, HEAD, 1)["category"],
                         "failure_no_jobs")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1].full_url,
                         f"https://api.github.com/repos/{PILOT_REPOSITORY}/actions/runs/1/attempts/1/jobs?per_page=100")
        self.assertTrue(all(r.get_method() == "GET" and not r.has_header("Authorization")
                            for r in calls))

    def test_rerun_stops_before_jobs(self):
        calls = []
        def transport(request, timeout):
            calls.append(request)
            return io.BytesIO(json.dumps(dict(run(), run_attempt=2)).encode())
        with self.assertRaises(TriageError):
            PublicCIReader(transport=transport).inspect(1, HEAD, 1)
        self.assertEqual(len(calls), 1)
