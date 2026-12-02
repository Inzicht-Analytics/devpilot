# Runtime MVP evidence gates

Sprint 2 ended 2026-11-30 16:30 SAST without full acceptance. This document is a recovery checklist, not proof of runtime execution.

Baseline: `2c7d8f883ccaede5da1291992a21fe57eb119ae2`; [CI run 51](https://github.com/Inzicht-Analytics/devpilot/actions/runs/46730865850) was previously reported green. Revalidate on each candidate head.

## Acceptance protocol

- DP-01: record pinned environment, exact commit, commands and successful CI job URLs.
- DP-02: execute three independent fixture tasks through the actual runtime; capture task ID, input, output, exit status and commit. Planning alone does not qualify.
- DP-03: run deterministic mock-provider success and rejection cases through the integrated runtime; no live credentials.
- DP-04: exercise transient failure with bounded retry, permanent failure with an alternative, and blocked dependency with independent task progression. Assert terminal states and attempt counts.
- DP-05: consume the separate Career Journey audit evidence; do not duplicate remediation or publish personal data.
- DP-06–10: record trusted tool provenance, durable knowledge round-trip, repeated-task comparison, measured elapsed time and resource/tool counts, and negative security tests.
- DP-11–12: verify dependency-aware prioritisation and report evidence links with explicit unverified fields.

## Recovery route

Direct Git clone previously failed with DNS resolution error. Use connector-backed reads and isolated branch commits, then draft PR CI as the execution route. Do not count connector discovery or a green unrelated commit as a runtime demonstration. If CI cannot run, record the exact error and attempt an independent fixture or static review. Preserve approval boundaries; no production changes or live secrets.

## Evidence record

For each task record: candidate SHA, fixture identifier, command, exit code, expected/observed outcome, attempts, elapsed time (measured only), tool calls (counted only), CI URL, and remaining limitations. Missing fields remain unknown. Documentation changes alone do not advance runtime acceptance.
