# Read-only runtime candidate

Run from `services/agent`:

```sh
python -m devpilot.runtime
```

Add `--count N` to plan up to five tasks, or `--mock-proposal` to include a made-up code proposal.

The default uses synthetic metadata and the existing deterministic planner (a mock reasoning path, not a live model). It creates an in-memory task and stops at awaiting approval. The manual workflow uses no credentials beyond its read-only checkout token, has no schedule, and cannot execute proposed changes.

Optional local live metadata read: `python -m devpilot.runtime --live-read`. Requires an independently provisioned least-privilege `DEVPILOT_READ_TOKEN` for Career Journey; no credential is provisioned by this change. Only counts are emitted, not issue titles. Snapshot is limited to first-page metadata and reused across at most five synthetic tasks per invocation. This command is not a durable queue; repeated invocations create new task IDs. For tasks that are kept between runs, use the [planning queue](../README.md#plan-a-real-task). No autonomous writes, sandbox execution, persistent memory or live AI integration are enabled.

Built since this note was written: the [task registry](runtime-registry-integration.md), the durable planning queue, a fallback when a repository read fails, and the [execution ledger](runtime-execution-ledger.md). Still to come: a live model provider.

Verify exact-head CI before merge; manual workflow activation requires separate approval.
