"""Offline comparison of host-supplied GitHub CI diagnostic excerpts.

No GitHub credentials, network access, repository writes or trust elevation.
This is a historical replay, not fresh execution or authenticated evidence.
"""
import argparse
from hashlib import sha256
import json
import re
import sys

MAX_INPUT = 2_000_000
_SHA = re.compile(r"[0-9a-f]{40}")
_SUITE = re.compile(r"[A-Za-z0-9_.-]{1,120}")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z ")
_TOTAL = re.compile(r"##\[notice\](\d+) passed, (\d+) failed")
_FAILURE = re.compile(r"##\[error\]FAIL (\d+) (.{1,2000})")


class ReplayError(ValueError):
    """Evidence is malformed, incomplete or incomparable."""


def _parse(record, suite):
    if type(record) is not dict or set(record) != {
        "run_id", "head_sha", "job_id", "conclusion", "log"
    }:
        raise ReplayError("invalid run evidence fields")
    for key in ("run_id", "job_id"):
        if type(record[key]) is not int or record[key] <= 0:
            raise ReplayError("invalid run or job identifier")
    if type(record["head_sha"]) is not str or not _SHA.fullmatch(record["head_sha"]):
        raise ReplayError("invalid immutable head")
    if record["conclusion"] not in ("success", "failure"):
        raise ReplayError("inconclusive job")
    log = record["log"]
    if type(log) is not str or len(log.encode("utf-8")) > MAX_INPUT:
        raise ReplayError("invalid log")
    summaries, totals, failures = [], [], {}
    for raw in log.splitlines():
        line = _TIMESTAMP.sub("", raw, count=1)
        if (match := re.fullmatch(re.escape(suite) + r": (\d+) ok", line)):
            summaries.append(int(match[1]))
        elif (match := _TOTAL.fullmatch(line)):
            totals.append((int(match[1]), int(match[2])))
        elif (match := _FAILURE.fullmatch(line)):
            number = int(match[1])
            if number <= 0 or number in failures:
                raise ReplayError("ambiguous failure identifier")
            failures[number] = match[2]
        else:
            raise ReplayError("unexpected excerpt line")
    if len(summaries) != 1 or len(totals) != 1:
        raise ReplayError("missing or ambiguous suite/total summary")
    passed, failed = totals[0]
    # The host must supply every failing assertion from this one suite.
    # Do not infer a green outcome from missing diagnostics.
    if (failed != len(failures) or summaries[0] > passed
            or (record["conclusion"] == "success") != (failed == 0)):
        raise ReplayError("inconsistent test totals or conclusion")
    return {
        "run_id": record["run_id"], "job_id": record["job_id"],
        "head_sha": record["head_sha"], "conclusion": record["conclusion"],
        "excerpt_sha256": sha256(log.encode("utf-8")).hexdigest(),
        "suite_passed": summaries[0], "job_passed": passed, "job_failed": failed,
        "failures": [{"assertion": n, "diagnostic": failures[n]} for n in sorted(failures)],
    }


def compare(suite, red, green):
    """Validate one red/green excerpt pair; never claim a causal code diagnosis."""
    if type(suite) is not str or not _SUITE.fullmatch(suite):
        raise ReplayError("invalid suite identifier")
    before, after = _parse(red, suite), _parse(green, suite)
    for key in ("run_id", "job_id", "head_sha"):
        if before[key] == after[key]:
            raise ReplayError("red and green must identify distinct evidence")
    if before["conclusion"] != "failure" or after["conclusion"] != "success":
        raise ReplayError("expected failed and successful jobs")
    if after["suite_passed"] != before["suite_passed"] + before["job_failed"]:
        raise ReplayError("suite cardinality changed")
    return {
        "mode": "host_excerpt_replay", "suite": suite,
        "red": before, "green": after,
        "suite_outcome": "consistent_with_resolution",
        "limitations": [
            "Host-supplied excerpts are not independently authenticated by this tool.",
            "Aggregate green suite counts do not prove individual assertion identity.",
            "No fresh execution, causal code diagnosis or live repository access.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", required=True)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ReplayError("input exceeds budget")
        evidence = json.loads(raw)
        if type(evidence) is not dict or set(evidence) != {"red", "green"}:
            raise ReplayError("expected red and green evidence")
        result = compare(args.suite, evidence["red"], evidence["green"])
    except (ReplayError, ValueError, UnicodeError, RecursionError, TypeError):
        parser.exit(1, "Replay rejected: invalid or incomparable evidence.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
