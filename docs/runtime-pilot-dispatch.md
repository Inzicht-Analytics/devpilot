# Runtime MVP: authorized dispatch simulation

The fixed Career Journey workflow dispatch contract now has a separately scoped,
expiring, single-use owner approval and an integrated mock transport. This is
a simulation-only milestone: the general action policy still denies writes,
there is no HTTP POST implementation, and no live credential or permission
has been requested or installed.

## Trust and state

Use an isolated, disposable SQLite file, opened explicitly with
`ExecutionLedger(path, owner_auth, owner_subject, simulation=True)`.
The ledger records its mode persistently and refuses to reopen in the other
mode. Normal ledgers cannot issue or consume simulation approvals.

1. Register the independently verified handoff for a pending trusted task.
2. Owner explicitly approves that exact handoff with
   `ledger.approve_simulation(handoff, owner_session_token)`.
   The approval expires (default five minutes), can be revoked, and
   binds the owner, task, base, proposal and patch digests.
3. Trusted host supplies the independently reviewed current main SHA,
   then calls `simulate_dispatch` using the fixed mock transport.
   Approval consumption and reservation commit atomically before sending.
4. The mock sends the fixed repository/workflow/ref and exact three inputs.
   A mock run ID can be bound and reconciled through the existing receipt
   collector with deterministic fixture evidence. No run ID or timeout
   retains the reserved state; the host must not retry a potentially
   successful write.

```python
from devpilot.pilot_dispatch import MockDispatchTransport, simulate_dispatch

approval_id = ledger.approve_simulation(handoff, owner_session_token)
result = simulate_dispatch(ledger, handoff, approval_id, reviewed_main_sha,
                           MockDispatchTransport(run_id=100))
# Synthetic result only. No live execution, deployment, or task completion.
```

The only approved action is a simulation in this dedicated database. A
future live adapter must separately authorize exact dispatch, securely
provision the narrow workflow credential, obtain the current main SHA,
and reconcile responses without guessing an ambiguous run ID. Do not
reuse simulation approvals or evidence for live operation.

## Tests

```sh
cd services/agent
python -m unittest discover -s tests -p test_pilot_dispatch.py -v
python -m unittest discover -s tests -v
```

Tests cover exact mock payload, integrated fixture receipt reconciliation,
stale/mismatched inputs, revoked/expired authorization, one winner out of
eight concurrent attempts, uncertain or absent run identity, transport
timeout and restart persistence. No live model, network POST, or target
workflow dispatch is executed.

## Integration reconciliation

PR #50 was merged into the already-merged #49 branch, not into main.
This branch includes its exact four collector files from
`3d735f790b4a2ca3d7b1d781f162587efde78be0`, without reimplementing them,
alongside the new simulation changes. The direct public log endpoint
previously returned 403; the authenticated connector replay succeeded,
but direct authenticated log retrieval remains unverified.
