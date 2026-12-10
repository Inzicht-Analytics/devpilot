# Read-only Career Journey CI triage

Given a specific run ID, immutable head SHA and attempt, the runtime classifies
GitHub Actions metadata and recommends a diagnostic step, not a code patch.
It uses the existing pilot repository allowlist, bounded GET transport and no
credentials. It does not dispatch workflows, fetch raw logs, alter repositories,
or elevate permissions. It deliberately omits arbitrary job/step names.

From `services/agent`:

```sh
python -m devpilot.ci_triage --run-id 48487031288 \
  --head 0c34579f364309fc56d2fbf4d91d9baca3828881 --attempt 1
python -m unittest discover -s tests -p test_ci_triage.py -v
```

If public API access is unavailable, an approved host can supply a JSON
object containing `run` (GET run response) and `jobs` (GET attempt jobs
response) on stdin using `--host-evidence`. The result is labelled
`host_supplied_metadata`, not independently authenticated. The tool rejects
mismatched run, head, attempt, repository or incomplete job lists. A failure
without a reported job or failed step is not evidence of a failing test.

## Observed pilot evidence (2026-12-10)

Read via the existing GitHub connector, then classified by the local runtime
using host-supplied metadata. These are historical runs, not newly dispatched.

| Run / attempt | Exact head | Jobs | Classification |
| --- | --- | ---: | --- |
| 47548650042 / 1 | 14e1545982240c79ff5bb35d7a6072bc4a542957 | 0 | failure_no_jobs |
| 44668958525 / 1 | 3310a2ff16d6fb2a534c04bdb60cd70fa671eb9d | 1 | failure_unlocalized |
| 48487031288 / 1 | 0c34579f364309fc56d2fbf4d91d9baca3828881 | 1 | success |

All three classifications agreed with the observed run/job metadata. This
demonstrates evidence-driven routing, not causal diagnosis, time savings, or
autonomous network execution. Direct public API CLI invocation returned exit 1
in the restricted local environment. No workflow dispatch or write occurred
on Career Journey.
