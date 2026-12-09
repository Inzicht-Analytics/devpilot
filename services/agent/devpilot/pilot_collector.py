"""Bounded read-only reconciliation of one observed pilot execution."""
from dataclasses import dataclass
from enum import Enum
import re

from .execution_ledger import ExecutionDenied, ExecutionLedger, ExecutionState
from .github_read import GitHubReadAdapter, GitHubReadError, PILOT_REPOSITORY
from .pilot_handoff import PilotHandoff, validate_handoff
from .pilot_receipt import PilotReceipt, ReceiptDenied


class CollectionStatus(str, Enum):
    PENDING = "pending"
    FAILED = "failed"
    READ_UNAVAILABLE = "read_unavailable"
    UNVERIFIED = "unverified"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    VERIFIED = "verified"


@dataclass(frozen=True)
class CollectionResult:
    status: CollectionStatus
    run_id: int | None = None
    conclusion: str | None = None
    receipt: PilotReceipt | None = None


def _matching_run(run, run_id, base):
    return (run["id"] == run_id and run["run_attempt"] == 1
            and run["repository"]["full_name"] == PILOT_REPOSITORY
            and run["head_repository"]["full_name"] == PILOT_REPOSITORY
            and run["path"] == ".github/workflows/devpilot-pilot.yml"
            and run["head_branch"] == "main" and run["head_sha"] == base
            and run["event"] == "workflow_dispatch")


def reconcile_execution(ledger: ExecutionLedger, handoff: PilotHandoff,
                        reader: GitHubReadAdapter) -> CollectionResult:
    """Read at most one run. No polling loop, dispatch, or automatic retry.

    The host supplies the trusted local ledger, reviewed handoff and configured
    read-only adapter; it must have reviewed the workflow at its pinned base.
    """
    if type(ledger) is not ExecutionLedger or type(reader) is not GitHubReadAdapter:
        raise ExecutionDenied("trusted ledger and read-only adapter required")
    validate_handoff(handoff)
    record = ledger.get(handoff.request.task_id)
    if (record is None or record.repository != handoff.request.repository
            or record.base_sha != handoff.request.commit_sha
            or record.proposal_digest != handoff.request.proposal_digest
            or record.patch_sha256 != handoff.patch_sha256):
        raise ExecutionDenied("execution identity mismatch")
    if record.state is ExecutionState.VERIFIED:
        return CollectionResult(CollectionStatus.VERIFIED, record.run_id,
                                "success", record.receipt)
    if record.state is not ExecutionState.RUN_OBSERVED:
        return CollectionResult(CollectionStatus.RECONCILIATION_REQUIRED)
    run_id = record.run_id
    try:
        run = reader.read_pilot_run(run_id)
        if not _matching_run(run, run_id, record.base_sha):
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        if run["status"] in ("queued", "in_progress", "waiting", "requested", "pending"):
            return CollectionResult(CollectionStatus.PENDING, run_id)
        if run["status"] != "completed":
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        conclusion = run["conclusion"]
        if conclusion in ("failure", "cancelled", "timed_out", "action_required",
                          "startup_failure", "stale", "skipped", "neutral"):
            return CollectionResult(CollectionStatus.FAILED, run_id, conclusion)
        if conclusion != "success":
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        response = reader.read_pilot_jobs(run_id)
        jobs = response["jobs"]
        if response["total_count"] != 2 or type(jobs) is not list or len(jobs) != 2:
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        by_name = {job["name"]: job for job in jobs}
        if set(by_name) != {"verify", "publish"}:
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        for job in jobs:
            if (job["run_id"] != run_id or job["head_sha"] != record.base_sha
                    or job["run_attempt"] != 1 or job["status"] != "completed"
                    or job["conclusion"] != "success" or type(job["id"]) is not int
                    or not 1 <= job["id"] <= 2**63 - 1):
                return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        publish_id = by_name["publish"]["id"]
        if publish_id == by_name["verify"]["id"]:
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        log = reader.read_pilot_job_log(publish_id)
        # Never follow a URL in a log. Extract a bounded PR ID for fixed API calls.
        urls = re.findall(r"(?m)^\S+Z (?:Pilot pull request already exists: )?"
                          + re.escape("https://github.com/" + PILOT_REPOSITORY + "/pull/")
                          + r"([1-9][0-9]{0,18})\r?$", log)
        if len(set(urls)) != 1:
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        number = int(urls[0])
        pr = reader.read_pilot_pr(number)
        if pr["number"] != number:
            return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
        commit = reader.read_pilot_commit(pr["head"]["sha"])
        verified = ledger.verify_and_record(
            handoff, run_id=run_id, run=run, jobs=jobs, publish_job_id=publish_id,
            publish_log=log, pull_request=pr, commit=commit,
        )
        return CollectionResult(CollectionStatus.VERIFIED, run_id, "success", verified.receipt)
    except GitHubReadError:
        return CollectionResult(CollectionStatus.READ_UNAVAILABLE, run_id)
    except (ReceiptDenied, ExecutionDenied, KeyError, TypeError, ValueError, AttributeError):
        return CollectionResult(CollectionStatus.UNVERIFIED, run_id)
