"""Build a reviewable Git patch from a proposal verified at a pinned commit."""

from dataclasses import dataclass
from difflib import unified_diff
from hashlib import sha1, sha256
from io import StringIO

from .code_generation import CodeProposal
from .sandbox import SandboxRequest
from .source_verification import SourceVerificationDenied, SourceVerifier


@dataclass(frozen=True)
class ProposalPatch:
    request: SandboxRequest
    content: bytes
    sha256: str


def _blob_oid(content: str) -> str:
    raw = content.encode("utf-8")
    header = f"blob {len(raw)}\0".encode("ascii")
    return sha1(header + raw, usedforsecurity=False).hexdigest()


def export_patch(proposal: CodeProposal, trusted_commit: str, verifier: SourceVerifier) -> ProposalPatch:
    """Return patch bytes for review without applying, executing, or publishing them."""
    if type(verifier) is not SourceVerifier:
        raise SourceVerificationDenied("independent source verification is required for patch export")
    request = verifier.verify(proposal, trusted_commit)
    original = {source.path: source.content for source in proposal.request.sources}
    patch = []
    for change in sorted(proposal.changes, key=lambda change: change.path):
        path = change.path
        before, after = original[path], change.replacement
        patch.extend((
            f"diff --git a/{path} b/{path}\n",
            f"index {_blob_oid(before)}..{_blob_oid(after)} 100644\n",
        ))
        lines = unified_diff(StringIO(before).readlines(), StringIO(after).readlines(),
                             fromfile=f"a/{path}", tofile=f"b/{path}")
        for line in lines:
            patch.append(line)
            if not line.endswith("\n"):
                patch.append("\n\\ No newline at end of file\n")

    content = "".join(patch).encode("utf-8")
    return ProposalPatch(request, content, sha256(content).hexdigest())
