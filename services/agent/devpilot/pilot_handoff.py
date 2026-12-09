"""Prepare a review-only handoff to the existing Career Journey GitHub workflow.

This is not dispatch authorization: the owner must separately approve the
exact reviewed payload before triggering the workflow. No write token,
workflow API call, sandbox activation or task completion is performed here.
"""
import base64
from dataclasses import dataclass, field
from hashlib import sha256

from .code_generation import CodeChange, CodeProposal, GenerationRequest
from .patch_export import export_patch
from .plan_linkage import validate_plan_linkage
from .sandbox import SandboxRequest, SandboxOperation, validate_request
from .source_verification import SourceVerifier

# Mirror the narrower receiver contract in Career Journey's
# .github/devpilot/prepare.sh, not the broader proposal-generation allowlist.
_PILOT_PATH = "src/components/DiscoveryDashboard.tsx"
_MAX_PATCH_BYTES = 32768
_MAX_ENCODED_CHARS = 43692


class PilotHandoffDenied(ValueError):
    """The proposal cannot be handed to the current pilot workflow."""


@dataclass(frozen=True)
class PilotHandoff:
    request: SandboxRequest
    patch_sha256: str
    patch_base64: str = field(repr=False)
    workflow: str = field(default="devpilot-pilot.yml", init=False)
    ref: str = field(default="main", init=False)
    requires_owner_approval: bool = field(default=True, init=False)

    def workflow_inputs(self) -> dict[str, str]:
        """Return fresh workflow_dispatch inputs, not a dispatch command."""
        return {
            "proposal_base": self.request.commit_sha,
            "proposal_sha256": self.patch_sha256,
            "proposal_patch": self.patch_base64,
        }


def prepare_pilot_handoff(task, plan, proposal: CodeProposal,
                          trusted_commit: str, verifier: SourceVerifier) -> PilotHandoff:
    """Link a trusted pending plan, independently verify source and encode a patch.

    The trusted host must supply the current main SHA and authoritative task
    and plan. The receiving workflow rechecks the base, bytes and staged tree.
    Returning this value does not represent owner approval or successful tests.
    """
    if (type(proposal) is not CodeProposal
            or type(proposal.request) is not GenerationRequest
            or type(proposal.changes) is not tuple
            or len(proposal.changes) != 1
            or type(proposal.changes[0]) is not CodeChange
            or proposal.changes[0].path != _PILOT_PATH):
        raise PilotHandoffDenied("pilot requires exactly one change to DiscoveryDashboard.tsx")

    validate_plan_linkage(task, plan, proposal)
    artifact = export_patch(proposal, trusted_commit, verifier)
    if not 1 <= len(artifact.content) <= _MAX_PATCH_BYTES:
        raise PilotHandoffDenied("patch exceeds pilot workflow byte budget")
    encoded = base64.b64encode(artifact.content).decode("ascii")
    if len(encoded) > _MAX_ENCODED_CHARS:
        raise PilotHandoffDenied("patch exceeds pilot workflow input budget")
    return PilotHandoff(artifact.request, artifact.sha256, encoded)


def validate_handoff(handoff: PilotHandoff) -> None:
    """Validate the bounded payload and its identity, not source provenance."""
    if type(handoff) is not PilotHandoff or type(handoff.request) is not SandboxRequest:
        raise PilotHandoffDenied("trusted handoff required")
    validate_request(handoff.request)
    if (handoff.request.operation is not SandboxOperation.VALIDATE_PATCH
            or handoff.request.proposal_digest is None
            or type(handoff.patch_base64) is not str
            or len(handoff.patch_base64) > _MAX_ENCODED_CHARS):
        raise PilotHandoffDenied("invalid handoff request or encoding")
    try:
        raw = base64.b64decode(handoff.patch_base64, validate=True)
    except ValueError:
        raise PilotHandoffDenied("invalid handoff encoding") from None
    if (not 1 <= len(raw) <= _MAX_PATCH_BYTES
            or sha256(raw).hexdigest() != handoff.patch_sha256
            or base64.b64encode(raw).decode("ascii") != handoff.patch_base64):
        raise PilotHandoffDenied("handoff patch digest or encoding mismatch")
