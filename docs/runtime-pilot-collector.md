# Runtime MVP: read-only pilot evidence collection

The trusted host can reconcile one observed run using the existing read-only
GitHub adapter, durable ledger and exact receipt verifier.

```python
from devpilot.pilot_collector import reconcile_execution

result = reconcile_execution(ledger, handoff, read_only_github_adapter)
```

The workflow must have been reviewed at its pinned base. The ledger must
already have a trusted observation of the run ID; the collector deliberately
does not infer a run from timing or retry an uncertain dispatch.

| Result | Interpretation |
| --- | --- |
| reconciliation_required | No bound run; reconcile manually before any write |
| pending | Known run has not finished |
| failed | Known run ended with a non-success conclusion |
| read_unavailable | Read failed; another bounded read may be attempted later |
| unverified | Evidence identity or integrity did not match |
| verified | Exact successful receipt persisted in the ledger |

A successful collection reads run metadata, attempt-scoped jobs, the publish
job log (redirect and download), PR metadata and the head commit: six GETs
without transport retries. Previously verified evidence is returned without
network calls. No status advances to verified without the existing exact
receipt verifier. Failed, unknown and incomplete results remain held; no
write is attempted.

The default transport refuses automatic redirects. GitHub's job log endpoint
returns a short-lived signed download URL (see [REST API job logs](https://docs.github.com/en/rest/actions/workflow-jobs#download-job-logs-for-a-workflow-run)).
The adapter limits the one follow-up to HTTPS GitHub Actions result storage
hosts, disallows userinfo/nonstandard ports, does not forward authorization
or cookies, rejects secondary redirects and bounds log size. See
[GitHub runner network reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).
An unexpected host or unavailable log fails closed. No logs, signed URLs,
patch content or credentials are persisted.

Tests:
```sh
cd services/agent
python -m unittest discover -s tests -p test_pilot_collector.py -v
python -m unittest discover -s tests -v
```

Historical connector evidence replay with Career Journey run 47674538272
reconstructed the original patch and matched its existing PR #14, exact
tested tree and published commit. Six simulated transport GETs collected
real historical evidence (the signed redirect was a fixture); repeat
reconciliation used zero additional GETs. No new workflow was dispatched.

Next: introduce separately scoped, single-use dispatch authorization and
a write transport contract with an explicit unknown-outcome hold. Do not
activate a live dispatch transport, expand permissions or provision credentials
without the required owner approval.
