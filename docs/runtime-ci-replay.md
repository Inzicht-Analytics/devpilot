# Read-only CI regression replay

This is an offline diagnostic entry point for a trusted host to supply selected
GitHub Actions evidence. It does not access a new repository, dispatch workflows,
authenticate a log, run target tests, or grant execution permission.

Run from `services/agent`:

```sh
python -m devpilot.ci_replay --suite sample_test < evidence.json
python -m unittest discover -s tests -p test_ci_replay.py -v
```

The host supplies JSON with exactly `red` and `green` objects containing
`run_id`, `job_id`, immutable 40-character `head_sha`, job `conclusion`
and `log`. Each log excerpt must contain one suite summary (e.g.
`sample_test: 2 ok`), the numbered failed assertion diagnostics
(`##[error]FAIL 3 expected isolation`), and one job summary
(`##[notice]12 passed, 1 failed`). Optional GitHub UTC timestamps are accepted.
The host must independently confirm the run/job/head identities, the scope of
each excerpt and that failures belong to the selected suite. Do not commit
private repository logs, secrets, diagnostic results or personal data.

The comparison fails closed on inconsistent totals, changed suite cardinality,
duplicate or missing summaries, duplicate assertion numbers, reused run/job/head
identifiers and unsupported evidence. Excerpt digests bind the analysis to
the supplied text, not to an authenticated source. A green aggregate is only
consistent with resolution; independently verify test-file identity and the
corrective code before asserting a specific cause was remedied.

Record host acquisition time and call counts separately from local replay
process time and peak memory. Repeat on identical inputs to check deterministic
output; do not infer a learning improvement from timer noise. The next live
milestone requires explicit authorization for any additional repository access,
credential scope and dispatch. No production changes.
