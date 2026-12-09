# Runtime MVP: supervised workflow handoff

The existing Career Journey pilot receives an exported patch on its manual
`devpilot-pilot.yml` workflow. The agent now has an explicit, review-only
adapter for that interface, without adding a GitHub write credential,
dispatch operation, or a new sandbox.

## Trusted-host integration

Obtain a pending task and plan from the authoritative planning registry or
durable planning queue. Supply the current independently resolved Career
Journey main commit and a proposal generated from source at that commit.
Use the existing read-only GitHub adapter and source verifier:

```python
from devpilot.pilot_handoff import prepare_pilot_handoff

handoff = prepare_pilot_handoff(task, plan, proposal, current_main_sha, verifier)
# Review task, proposal digest, pinned commit and exact patch digest.
# Keep the payload restricted to the authorized reviewer.
inputs = handoff.workflow_inputs()
```

The returned object identifies the fixed workflow and ref, and contains
`proposal_base`, `proposal_sha256` and single-line base64 `proposal_patch`.
The base is the proposal's exact independently verified commit. The adapter
requires an internally consistent pending task/plan, one change to
`src/components/DiscoveryDashboard.tsx`, and a patch no larger than 32 KiB
(43,692 encoded characters). It does not authorize dispatch; review the exact
payload and obtain separate owner approval before using it. Never log the
encoded patch indiscriminately (base64 is not redaction).

The existing receiver rechecks the base against its checkout, the digest, path,
stage and file mode. Its separate verification job runs the tests, and only its
existing gated publish job can create a draft PR. A successful local handoff is
not evidence that the receiver has run or tests passed.

## Verification

From `services/agent`:

```sh
python -m unittest discover -s tests -p test_pilot_handoff.py -v
python -m unittest discover -s tests
```

Unit tests cover deterministic payload encoding, staged Git patch round-trip,
scope, task linkage, stale commits, mismatched source, and patch size.

Remaining work: a trusted dispatch/receipt adapter tied to exact owner
authorization and durable task identity, with bounded retries and verified
workflow/job/tree evidence. Do not interpret this review-only adapter as a
completed autonomous task or broaden the existing pilot repository allowlist.
