# Milestone 3.1 — Sandbox foundation

The sandbox request contract validates pilot repository, task UUID, full commit
SHA, enumerated operation and bounded resource limits. No arbitrary command
strings are accepted. The default backend always denies execution.

IsolationRequirements describes mandatory future backend controls, not an
implemented security boundary: no network, no host mounts or secrets, non-root,
read-only root, disposable workspace, process and workspace quotas. A real
backend must enforce these controls independently of request data, restrict
syscalls and privileges, pin trusted runtime images, safely stage immutable
source, terminate the entire workload on timeout, and bound captured output.
Do not run untrusted code directly on the agent host.

Before activation: integrate real owner authentication, authoritative task and
approval storage, commit- and operation-bound single-use authorization, and
independently test actual isolation and resource enforcement. Treat repository
content and test output as untrusted. No fallback to host execution.

Existing policy remains READ/PLAN only. No GitHub writes, live execution,
deployment, database migration or runtime provisioning is introduced.

## Opt-in Career Journey test backend

`CareerJourneyTestSandbox` is a host-side backend for a single committed Career
Journey revision. It consumes a matching, single-use test grant before staging
the approved Git commit. It runs the three dependency-free test files from the
pilot repository in a digest-pinned Node container and returns the exit code
and bounded output. Output is untrusted and should be treated as test data.

Provision a trusted Career Journey Git mirror and a dedicated rootless Linux
Docker daemon on a local Unix socket. The host must enforce seccomp and cgroup
v2 CPU, memory, swap and process limits. The backend rejects unsupported hosts.
Preload the pinned image on that daemon. Each run uses a fresh container with no
network, no host mounts, a read-only root and a bounded temporary workspace.
The Docker client ignores the runner's proxy config. Timeouts trigger container
removal. Keep the socket, mirror and authorization ledger outside agent control.

The default sandbox and hosted worker activation remain separate. This backend
handles committed source tests. Testing proposed changes requires a grant bound
to the proposed content and integration with the publishing workflow.

Tests: cd services/agent && python -m unittest discover -s tests -v
