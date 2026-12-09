"""Owner-approved simulation of the fixed Career Journey dispatch contract.

No HTTP write transport exists here. Use a disposable simulation ledger.
The general action policy remains read/plan only.
"""
from dataclasses import dataclass, field
from enum import Enum

from .execution_ledger import ExecutionDenied, ExecutionLedger
from .github_read import PILOT_REPOSITORY
from .pilot_handoff import PilotHandoff, validate_handoff


class DispatchStatus(str, Enum):
    SIMULATED_ACCEPTED = "simulated_accepted"
    SIMULATED_UNKNOWN = "simulated_unknown"


@dataclass(frozen=True)
class DispatchRequest:
    repository: str
    workflow: str
    ref: str
    base_sha: str
    patch_sha256: str
    patch_base64: str = field(repr=False)

    def body(self):
        return {"ref": self.ref, "inputs": {
            "proposal_base": self.base_sha,
            "proposal_sha256": self.patch_sha256,
            "proposal_patch": self.patch_base64,
        }}


@dataclass(frozen=True)
class DispatchResult:
    status: DispatchStatus
    run_id: int | None = None


class MockDispatchTransport:
    """Deterministic no-network transport; no live transport can be injected."""

    def __init__(self, *, run_id: int | None = None, unknown: bool = False):
        if run_id is not None and (type(run_id) is not int or not 1 <= run_id <= 2**63 - 1):
            raise ValueError("invalid simulated run identity")
        if type(unknown) is not bool or (unknown and run_id is not None):
            raise ValueError("invalid simulated outcome")
        self.run_id = run_id
        self.unknown = unknown
        self.calls = 0

    def _send(self, request: DispatchRequest) -> DispatchResult:
        self.calls += 1
        if self.unknown:
            return DispatchResult(DispatchStatus.SIMULATED_UNKNOWN)
        return DispatchResult(DispatchStatus.SIMULATED_ACCEPTED, self.run_id)


def simulate_dispatch(ledger: ExecutionLedger, handoff: PilotHandoff,
                      approval_id: str, trusted_main_sha: str,
                      transport: MockDispatchTransport) -> DispatchResult:
    """Validate scope, claim once, invoke a mock once, and persist the run ID.

    The trusted host must supply a separately reviewed current main SHA and
    an independently verified handoff. The real workflow also checks its base.
    A missing response or run ID leaves the reservation held, including after
    restart. No automatic retry, live credential, or task completion.
    """
    if type(ledger) is not ExecutionLedger or type(transport) is not MockDispatchTransport:
        raise ExecutionDenied("only the trusted simulation transport is supported")
    validate_handoff(handoff)
    if type(trusted_main_sha) is not str or handoff.request.commit_sha != trusted_main_sha:
        raise ExecutionDenied("stale reviewed base")
    request = DispatchRequest(PILOT_REPOSITORY, "devpilot-pilot.yml", "main",
                              handoff.request.commit_sha, handoff.patch_sha256,
                              handoff.patch_base64)
    ledger.claim_simulation(handoff, approval_id)
    # Reserve is committed before the transport is called. A crash or thrown
    # exception cannot reopen the approval or allow a second send.
    try:
        result = transport._send(request)
        if result.run_id is not None:
            ledger.observe_run(handoff, result.run_id)
        return result
    except (ExecutionDenied, OSError, TimeoutError):
        return DispatchResult(DispatchStatus.SIMULATED_UNKNOWN)
