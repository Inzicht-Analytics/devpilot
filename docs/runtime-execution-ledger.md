# Runtime MVP: durable pilot execution tracking

The local SQLite execution ledger complements the planning queue and the
review-only handoff/receipt verifier. It is trusted-host bookkeeping, not
a dispatch grant or a replacement for explicit owner approval.

State transitions:

- **prepared**: trusted host registers the verified-source handoff. The task,
  repository, base, proposal digest and patch digest are bound. Identical
  registration is idempotent; the same exact patch/base under a different task
  is rejected.
- **reserved**: owner explicitly authenticates and reserves that exact handoff
  once. The reservation persists before any later external action. Concurrent
  claims have exactly one winner. The reservation does not authorize or send a
  request. If a process fails after reservation, the outcome is unknown and
  must be reconciled; there is no automatic lease expiry or retry.
- **run_observed**: trusted host associates one observed run ID; this is not
  evidence of success. Run IDs cannot be shared across intents or changed.
- **verified**: call the existing verifier with authenticated GitHub evidence.
  Only a matching receipt for the bound run can advance state. The receipt
  snapshot is durable; replay cannot overwrite it.

Example trusted-host integration (after source verification and plan linkage):

```python
from devpilot.execution_ledger import ExecutionLedger

ledger = ExecutionLedger(local_db_path, owner_auth, owner_subject)
record = ledger.register(handoff)
# Separate explicit owner action:
record = ledger.reserve(handoff, owner_session_token)
# No dispatch occurs in this module. A future authorized dispatch adapter must
# correlate the actual external result, then:
record = ledger.observe_run(handoff, observed_run_id)
record = ledger.verify_and_record(handoff, **trusted_github_evidence)
```

Use a trusted persistent SQLite path outside untrusted workspaces. The file
contains metadata and receipts, not raw patches, credentials or session tokens.
The ledger does not automatically retrieve evidence or modify task lifecycle,
and cannot recover a lost database. Reservation is not execution authorization.
There is deliberately no reset, blind retry or failure-as-success operation.

## Tests

```sh
cd services/agent
python -m unittest discover -s tests -p test_execution_ledger.py -v
python -m unittest discover -s tests -v
```

The tests exercise restart persistence, eight concurrent reservation attempts
(one winner), revoked or invalid owner sessions, duplicate patch/run identity,
invalid evidence, and the real receipt verifier over its deterministic test
fixture. No hosted workflow is dispatched.

Next: read-only collection of authenticated evidence and explicit handling of
unconfirmed, failed and cancelled runs. Design separate dispatch authority
before enabling any write credential or automatic workflow trigger.
