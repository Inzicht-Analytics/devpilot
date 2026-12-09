"""Correlate the existing pilot's trusted GitHub evidence with a reviewed handoff.

No dispatch, approval consumption, token, or task transition. The trusted host
must collect evidence directly from GitHub for the specified run and publish
job, and have reviewed the workflow at the pinned base. Model output, PR body
text and test stdout are not receipt evidence.
"""
import base64
from dataclasses import dataclass
from hashlib import sha256
import re

from .github_read import PILOT_REPOSITORY
from .pilot_handoff import PilotHandoff
from .sandbox import SandboxOperation, validate_request


class ReceiptDenied(ValueError):
    """Execution evidence is unavailable or does not match the handoff."""


@dataclass(frozen=True)
class PilotReceipt:
    run_id: int
    publish_job_id: int
    pull_request: int
    base_sha: str
    patch_sha256: str
    tested_tree: str
    published_commit: str
    draft: bool


def _require(condition, reason):
    if not condition:
        raise ReceiptDenied(reason)


def _positive(value):
    return type(value) is int and value > 0


def _oid(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def _matching_step(job, name):
    matches = [s for s in job["steps"] if s["name"] == name]
    return len(matches) == 1 and matches[0].get("conclusion") == "success"


def _publish_values(log):
    # GitHub's timestamped publish-step environment lines, not test output.
    _require(type(log) is str and len(log) <= 1_000_000, "invalid publish log")
    fields = {}
    for key, value in re.findall(
        r"(?m)^\S+Z   ((?:TESTED|STAGED)_(?:BASE|TREE|PATCH|KIND)): ([a-z0-9]+)\r?$",
        log,
    ):
        _require(key not in fields, "ambiguous publish evidence")
        fields[key] = value
    return fields


def verify_pilot_receipt(handoff: PilotHandoff, *, run_id: int, run: dict,
                         jobs: list, publish_job_id: int, publish_log: str,
                         pull_request: dict, commit: dict) -> PilotReceipt:
    """Verify a successful first-attempt exported-patch run and matching PR tree.

    GitHub evidence must come from the trusted host, not a caller's arbitrary
    JSON. Reject reruns until their attempt-scoped logs can be correlated.
    The PR's present draft flag is descriptive, not an approval to merge.
    """
    try:
        _require(type(handoff) is PilotHandoff, "trusted handoff required")
        validate_request(handoff.request)
        _require(handoff.request.operation is SandboxOperation.VALIDATE_PATCH
                 and handoff.request.proposal_digest is not None, "invalid proposal request")
        _require(type(handoff.patch_base64) is str and len(handoff.patch_base64) <= 43692,
                 "invalid patch encoding")
        payload = base64.b64decode(handoff.patch_base64, validate=True)
        digest = handoff.patch_sha256
        _require(0 < len(payload) <= 32768 and sha256(payload).hexdigest() == digest,
                 "handoff patch digest mismatch")
        base = handoff.request.commit_sha
        _require(_positive(run_id) and _positive(publish_job_id), "invalid evidence identity")
        _require(run["id"] == run_id and run["run_attempt"] == 1
                 and run["repository"]["full_name"] == PILOT_REPOSITORY
                 and run["head_repository"]["full_name"] == PILOT_REPOSITORY
                 and run["path"] == ".github/workflows/devpilot-pilot.yml"
                 and run["head_branch"] == "main" and run["head_sha"] == base
                 and run["event"] == "workflow_dispatch"
                 and run["status"] == "completed" and run["conclusion"] == "success",
                 "run is not a successful exact-base pilot dispatch")
        _require(type(jobs) is list and len(jobs) == 2, "unexpected pilot job set")
        by_name = {job["name"]: job for job in jobs}
        _require(set(by_name) == {"verify", "publish"}, "unexpected pilot jobs")
        for job in jobs:
            _require(job["run_id"] == run_id and job["head_sha"] == base
                     and job["run_attempt"] == 1 and _positive(job["id"])
                     and job["status"] == "completed" and job["conclusion"] == "success",
                     "job identity or result mismatch")
        _require(by_name["verify"]["id"] != publish_job_id
                 and by_name["publish"]["id"] == publish_job_id,
                 "publish job identity mismatch")
        _require(_matching_step(by_name["verify"], "Stage the patch for verification")
                 and _matching_step(by_name["verify"], "Verify sandbox controls and test the staged tree offline")
                 and _matching_step(by_name["publish"], "Reconstruct the tested patch")
                 and _matching_step(by_name["publish"], "Publish the matching tree as a draft PR"),
                 "required pilot step did not pass")
        values = _publish_values(publish_log)
        tree = values.get("TESTED_TREE")
        _require(_oid(tree), "missing tested tree")
        for prefix in ("TESTED", "STAGED"):
            for suffix, expected in (("BASE", base), ("TREE", tree),
                                     ("PATCH", digest), ("KIND", "exported")):
                _require(values.get(f"{prefix}_{suffix}") == expected,
                         "tested and reconstructed patch evidence mismatch")
        number = pull_request["number"]
        _require(_positive(number), "invalid PR number")
        url = f"https://github.com/{PILOT_REPOSITORY}/pull/{number}"
        _require(re.search(r"(?m)^\S+Z (?:Pilot pull request already exists: )?"
                           + re.escape(url) + r"\r?$", publish_log) is not None,
                 "publish job did not identify the PR")
        head = pull_request["head"]
        _require(pull_request["base"]["repo"]["full_name"] == PILOT_REPOSITORY
                 and pull_request["base"]["ref"] == "main"
                 and head["repo"]["full_name"] == PILOT_REPOSITORY
                 and head["ref"] == f"devpilot/patch-{base[:12]}-{digest[:16]}"
                 and _oid(head["sha"]) and type(pull_request["draft"]) is bool,
                 "PR identity mismatch")
        _require(commit["sha"] == head["sha"] and commit["tree"]["sha"] == tree
                 and [parent["sha"] for parent in commit["parents"]] == [base],
                 "published commit does not match tested tree and base")
        return PilotReceipt(run_id, publish_job_id, number, base, digest, tree,
                            head["sha"], pull_request["draft"])
    except ReceiptDenied:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise ReceiptDenied("malformed pilot evidence") from None
