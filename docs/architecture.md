# Architecture

DevPilot has two separate parts: a Python agent that runs on a computer the owner trusts, and a web dashboard. They do not share data yet.

```mermaid
flowchart LR
  subgraph Host["Owner's trusted computer"]
    Queue["Planning queue"] --> Plan["Plan for review"]
    Plan --> Proposal["Code proposal<br/>mock model only"]
    Proposal --> Export["Source check and patch export"]
    Export --> Handoff["Pilot handoff"]
    Handoff --> Approve{"Owner approves<br/>this exact patch?"}
    Approve -- "yes, reserved once" --> Ledger["Execution ledger<br/>and receipt check"]
  end
  GitHub["Career Journey on GitHub"] -- "read only" --> Queue
  Approve -. "owner runs the workflow by hand" .-> Workflow["Career Journey pilot workflow"]
  Workflow --> PR["Draft pull request"]
  Workflow -. "evidence" .-> Ledger

  subgraph Web["Dashboard"]
    UI["React app"] --> Server["Express server"]
    Server --> Auth["Neon Auth"]
    Server --> DB[("Neon Postgres")]
  end
```

## Agent

The agent lives in `services/agent/devpilot` and uses only Python's standard library.

| Stage | Modules | What happens |
| --- | --- | --- |
| Policy | `policy.py` | Allows `read` and `plan`; every other action is denied |
| Read | `github_read.py` | Sends GET requests to GitHub for one allowed repository, with time and size limits |
| Plan | `planning.py`, `planning_queue.py`, `trusted_registry.py` | Turns a task into a plan and stops at `awaiting_approval`. The queue is a SQLite file; the registry is in memory |
| Propose | `code_generation.py`, `proposal_validation.py` | Accepts a bounded set of file changes from a model interface. Only a mock model exists |
| Verify and export | `source_verification.py`, `patch_export.py` | Compares the proposal's source with the exact GitHub commit, then writes a patch |
| Hand off | `pilot_handoff.py`, `execution_ledger.py`, `pilot_receipt.py` | Prepares the workflow's inputs for one allowed file, lets the owner reserve that exact patch once, and checks the evidence the workflow returns |
| Authorize | `owner_auth.py`, `durable_code_approval.py`, `durable_test_approval.py`, `execution_authorization.py` | Turns a single-use owner approval into a short-lived grant for one exact sandbox request |
| Test | `sandbox.py`, `test_sandbox.py` | The default sandbox refuses to run anything. `CareerJourneyTestSandbox` is opt-in and runs fixed tests in a rootless Docker container with no network |

The command line covers the policy, the mock runtime and the planning queue. The later stages are library code that a trusted host program must call.

## Dashboard

`apps/dashboard/server.mjs` serves the React app and a small API. Every API answer is marked `no-store`.

| Route | Sign-in needed | Purpose |
| --- | --- | --- |
| `GET /api/auth/get-session`, `POST /api/auth/sign-in/email`, `POST /api/auth/sign-out` | No | Passed on to Neon Auth |
| `GET /api/database/status` | Yes | Checks that Postgres answers |
| `GET /api/tasks` | Yes | Lists the signed-in person's latest 100 tasks |

The browser never receives the database address. The server filters tasks by the user ID in the verified session.

## Not built yet

- A live AI model
- A link between the planning queue and the dashboard
- Automatic workflow dispatch, webhooks and scheduled runs
- A GitHub App with write access

Keep Career Journey's code, data and credentials separate from DevPilot's.
