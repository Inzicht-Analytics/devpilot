"""Read-only, exact-attempt CI metadata triage for the approved Career Journey pilot."""
import argparse
import json
import re
import sys

from .github_read import GitHubReadAdapter, GitHubReadError, PILOT_REPOSITORY

_MAX_INPUT = 2_000_000
_MAX_ID = 2**63 - 1
_SHA = re.compile(r"[0-9a-f]{40}")


class TriageError(ValueError):
    """The evidence cannot be safely attributed to the requested execution."""


def _id(value):
    return type(value) is int and 1 <= value <= _MAX_ID


def _identity(run_id, head, attempt):
    if not (_id(run_id) and _id(attempt) and isinstance(head, str)
            and _SHA.fullmatch(head)):
        raise TriageError("invalid exact run identity")


def _verify_run(run_id, head, attempt, run):
    try:
        if (run["repository"]["full_name"] != PILOT_REPOSITORY
                or run["head_sha"] != head or not _id(run["id"])
                or run["id"] != run_id or not _id(run["run_attempt"])
                or run["run_attempt"] != attempt):
            raise TriageError("run identity mismatch")
    except (KeyError, TypeError, AttributeError) as exc:
        raise TriageError("malformed run identity") from exc


def triage(run_id, head, attempt, run, response):
    """Classify observed metadata, never infer root cause from missing evidence."""
    _identity(run_id, head, attempt)
    _verify_run(run_id, head, attempt, run)
    try:
        jobs = response["jobs"]
        total = response["total_count"]
        if (type(jobs) is not list or type(total) is not int
                or total != len(jobs) or not 0 <= total <= 100):
            raise TriageError("incomplete job list")
        seen, failures, successes = set(), [], 0
        for job in jobs:
            if (not _id(job["id"]) or job["id"] in seen
                    or not _id(job["run_id"]) or job["run_id"] != run_id
                    or not _id(job["run_attempt"]) or job["run_attempt"] != attempt
                    or job["head_sha"] != head):
                raise TriageError("job identity mismatch")
            seen.add(job["id"])
            steps = job["steps"]
            if type(steps) is not list:
                raise TriageError("invalid steps")
            numbers = [step["number"] for step in steps]
            if any(not _id(n) for n in numbers) or len(set(numbers)) != len(numbers):
                raise TriageError("ambiguous step identity")
            if job["status"] == "completed" and job["conclusion"] == "failure":
                failures.append({"job_id": job["id"], "failed_step_numbers": [
                    step["number"] for step in steps
                    if step["status"] == "completed" and step["conclusion"] == "failure"
                ]})
            if job["status"] == "completed" and job["conclusion"] == "success":
                successes += 1
        status, conclusion = run["status"], run["conclusion"]
        if status != "completed":
            category, action = "pending_or_unknown", "recheck_status_later"
        elif conclusion == "failure" and not jobs:
            category, action = "failure_no_jobs", "inspect_workflow_configuration_or_run_annotations"
        elif conclusion == "failure" and any(f["failed_step_numbers"] for f in failures):
            category, action = "failure_step_observed", "inspect_failed_step_logs_if_authorized"
        elif conclusion == "failure":
            category, action = "failure_unlocalized", "inspect_job_annotations_if_authorized"
        elif (conclusion == "success" and successes and not failures
              and all(j["status"] == "completed" and j["conclusion"] in ("success", "skipped")
                      for j in jobs)):
            category, action = "success", "no_ci_repair_indicated"
        else:
            category, action = "inconclusive", "review_run_metadata"
        return {"repository": PILOT_REPOSITORY, "run_id": run_id, "head_sha": head,
                "attempt": attempt, "job_count": total, "successful_jobs": successes,
                "failed_jobs": failures, "category": category, "next_action": action}
    except (KeyError, TypeError, AttributeError) as exc:
        raise TriageError("malformed metadata") from exc


class PublicCIReader(GitHubReadAdapter):
    """Reuse the pilot adapter's repository allowlist and bounded GET transport."""

    def __init__(self, *, transport=None, sleep=None):
        super().__init__("", public_read=True, transport=transport, sleep=sleep)

    def inspect(self, run_id, head, attempt):
        _identity(run_id, head, attempt)
        root = f"/actions/runs/{run_id}"
        run = self._get(root)
        # Reject a rerun before fetching a potentially unrelated job list.
        _verify_run(run_id, head, attempt, run)
        jobs = self._get(f"{root}/attempts/{attempt}/jobs?per_page=100")
        return triage(run_id, head, attempt, run, jobs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--host-evidence", action="store_true",
                        help="read external metadata from stdin; not independently authenticated")
    args = parser.parse_args()
    try:
        if args.host_evidence:
            raw = sys.stdin.buffer.read(_MAX_INPUT + 1)
            if len(raw) > _MAX_INPUT:
                raise TriageError("input exceeds budget")
            data = json.loads(raw)
            result = triage(args.run_id, args.head, args.attempt, data["run"], data["jobs"])
            result["mode"] = "host_supplied_metadata"
        else:
            result = PublicCIReader().inspect(args.run_id, args.head, args.attempt)
            result["mode"] = "public_api_read"
    except (GitHubReadError, TriageError, ValueError, KeyError, TypeError, RecursionError):
        parser.exit(1, "CI triage unavailable: evidence rejected or read failed.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
