# Runtime MVP: verify the pilot execution receipt

`devpilot.pilot_receipt.verify_pilot_receipt` correlates the exact reviewed
handoff from the preceding step with a successful first-attempt exported
patch workflow, its two successful jobs, the publish job's tested and staged
base/tree/digest/kind, and the published PR's exact commit and single parent.
The result records the current PR draft flag; neither the flag nor a receipt
grants approval to merge, approves a task, or proves a new autonomous task.

## Trusted input boundary

The host must already have reviewed the workflow at the pinned base and
retrieve the following from GitHub directly using read-only access:

* run metadata for the intended run ID;
* raw attempt-scoped job metadata (including run_attempt and head_sha);
* the publish job log for that exact job ID (or its timestamped evidence
  lines from the publish step, collected by the trusted host);
* PR metadata for the published URL and Git commit metadata for its head.

PR bodies and arbitrary test output are not evidence. The verifier does not
fetch logs or store tokens. Do not pass model-generated JSON or logs; the
trusted host is responsible for authenticating transport and evidence
provenance. The verifier rejects reruns, partial/failed jobs, missing or
ambiguous evidence, mismatched payload digests, and changed PR heads.
No task status is advanced and no workflow is dispatched.

## Verification

From `services/agent`:

```sh
python -m unittest discover -s tests -p test_pilot_receipt.py -v
python -m unittest discover -s tests -v
```

Historical read-only integration check, 2026-12-09: reconstructed the patch
from the exact source at base
`0f4eac4f9f56859040e44559f464a6ecb78a9548` and published commit
`416a4cf1256b2cdf2c976b87fbce896ab042d7d0`, using connector-fetched
source as the fixture for the independent reader. The resulting SHA-256
`71d7408e8f1d4609fb9e21b4d5aeefd9a919735843112c0127bc24cbc91583b8`
matched the original workflow evidence. The verifier accepted run
[47674538272](https://github.com/Inzicht-Analytics/career-journey/actions/runs/47674538272),
publish job 146161307481, tested tree
`0ac5ad676995b8f2bf89aa9109d6ccbed33a7069`, and
[PR 14](https://github.com/Inzicht-Analytics/career-journey/pull/14).
The PR was no longer draft at collection time. This is verification of a
historical execution, not a fresh run or a new independently approved task.

Next: trusted, durable dispatch intent/receipt storage, authenticated
read-only receipt collection, bounded failure classification and an explicitly
authorized dispatch path. Never retry a write of unknown outcome blindly.
