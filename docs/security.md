# Security policy

## Rules

- Deny every agent action that changes something, until it is explicitly implemented with enforcement outside the model.
- Never give a sandbox access to production secrets.
- Treat repository content, issues, logs and pull request comments as untrusted input.
- Require the owner's explicit approval for merges, production deployments, secrets and destructive changes.
- Require passing CI before any merge. CodeRabbit review is paused (since December 2026) and is not required.
- Configure protected branches and deployment approvals separately before enabling execution.

## How the code enforces them today

| Rule | Where |
| --- | --- |
| Only `read` and `plan` are allowed | `services/agent/devpilot/policy.py` |
| GitHub access is read-only and limited to one repository | `services/agent/devpilot/github_read.py` |
| Nothing runs by default; the opt-in test sandbox has no network and needs a single-use grant | `services/agent/devpilot/sandbox.py`, `test_sandbox.py` |
| Approvals are tied to one exact request, expire, and work once | `services/agent/devpilot/durable_code_approval.py`, `durable_test_approval.py` |
| Dashboard data needs a verified session and is filtered by owner | `apps/dashboard/server.mjs` |

Review, branch protection and deployment approval are process rules. The code does not check them.
