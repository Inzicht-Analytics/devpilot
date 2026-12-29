# DevPilot

A supervised development agent: it reads a repository, prepares a plan, and stops until the owner approves. Its pilot repository is [Career Journey](https://github.com/Inzicht-Analytics/career-journey).

**Status: runtime MVP, in progress.** DevPilot can only read and plan. No live AI model is connected, and it has no credential that can write to a repository, merge or deploy.

| Part | What works today |
| --- | --- |
| Planning queue | Saves tasks in a local SQLite file, reads Career Journey's open issues and pull requests, and saves one plan per task for review |
| Action policy | Allows `read` and `plan`. Blocks writing code, opening pull requests, merging, deploying and changing secrets |
| Approvals | Single-use owner approvals for one exact proposal or test run. They expire and can be revoked |
| Patch export and handoff | Checks a proposal against its source commit, then prepares a patch and the inputs for Career Journey's manual pilot workflow. Limited to one file. The owner approves and runs that workflow, which tests the patch and opens a draft pull request |
| Receipt and execution ledger | Checks the workflow's evidence and records each handoff once, to prevent duplicates |
| Test sandbox | Opt-in. Runs a fixed set of Career Journey tests in an isolated container. Off by default |
| Dashboard | Neon sign-in, a Postgres connection check and a read-only list of your latest 100 tasks |

The planning queue and the dashboard are not connected: tasks in the local file do not appear in the dashboard.

## Quick start: the agent

You need Python 3.11 or later. There is nothing to install.

```sh
cd services/agent
python -m devpilot.cli       # print what the policy allows and blocks
python -m devpilot.runtime   # plan one made-up task, with no network access
```

The second command prints a plan with the status `awaiting_approval`.

### Plan a real task

Keep the SQLite file in a private folder that is not deleted between runs.

```sh
python -m devpilot.planning_queue --db /path/to/private/devpilot.sqlite3 enqueue "Review the dashboard copy"
python -m devpilot.planning_queue --db /path/to/private/devpilot.sqlite3 plan-next --public-read
python -m devpilot.planning_queue --db /path/to/private/devpilot.sqlite3 show TASK_ID
```

`--public-read` reads public data without a token. To use a token, set `DEVPILOT_READ_TOKEN` and leave the flag out. An empty queue returns `{"result": null}`. If the read fails, the task stays queued.

## Quick start: the dashboard

You need Node.js 22 or later and a [Neon](https://neon.com) project.

1. Install the packages:

   ```sh
   npm ci
   npm ci --prefix apps/dashboard
   ```

2. Run `neon deploy` from the repository root. It sets up the services and writes `DATABASE_URL` and `NEON_AUTH_BASE_URL` to `.env.local`, or to `.env` if you already have one.
3. Add `NEON_AUTH_COOKIE_SECRET` to the same file: a random value of at least 32 characters that stays the same between runs. `openssl rand -base64 32` makes one.
4. On a Neon preview branch, apply `neon/migrations/001_dashboard_tasks.sql`.
5. Run `npm run dev` and open http://localhost:3000.

Sign in with an existing Neon Auth email and password account; the dashboard has no sign-up. If you use an address other than localhost, add it to the trusted domains in the branch's Neon Auth settings.

A new database shows an empty list. To show a task, add it to `devpilot_private.tasks` with `owner_id` set to your Neon Auth user ID, and keep `updated_at` current.

To serve the production build, run `npm run build` and then `npm start`.

## Settings

| Variable | Used by | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | Dashboard server | Postgres connection |
| `NEON_AUTH_BASE_URL` | Dashboard server | Neon Auth address |
| `NEON_AUTH_COOKIE_SECRET` | Dashboard server | Signs session cookies; at least 32 characters |
| `PORT` | Dashboard server | Optional; 3000 if not set |
| `DEVPILOT_READ_TOKEN` | Agent | Optional read-only GitHub token for Career Journey |
| `DEVPILOT_N8N_WEBHOOK_URL`, `DEVPILOT_N8N_WEBHOOK_TOKEN` | n8n check | HTTPS webhook address and its token |

Never commit these values. `.env` files are in `.gitignore`.

### n8n connection check

`integrations/n8n/connection-check.json` is a small n8n workflow that sends back the request ID it receives. Import it, set its header credential (`X-DevPilot-Token`), publish it, set the two variables above, then run:

```sh
node integrations/n8n/check.mjs
```

## Tests

```sh
(cd services/agent && python -m unittest discover -s tests -v)
npm run build
```

[Foundation CI](.github/workflows/ci.yml) runs both on every pull request and on `main`, with Python 3.11.18 and Node.js 22.23.5. [Read-only runtime smoke](.github/workflows/runtime.yml) runs the made-up task when started by hand.

## Repository layout

| Path | What it holds |
| --- | --- |
| `apps/dashboard` | React dashboard and its Express server |
| `services/agent/devpilot` | The Python agent. Uses only the standard library |
| `services/agent/tests` | Agent tests |
| `services/agent/migrations` | Reference schema for local approval storage |
| `neon.ts`, `neon/migrations` | Neon settings and the dashboard's task table |
| `integrations/n8n` | The n8n connection check |
| `supabase/migrations` | An early database proposal, **not applied**. The dashboard uses Neon |
| `.agents/skills` | n8n workflow guidance for coding agents (see [AGENTS.md](AGENTS.md)) |
| `docs` | Architecture, security and design notes |

## Approval rules

Do not merge until CI passes and the owner explicitly approves. CodeRabbit review is paused (since December 2026) and is not required. Do not deploy to production without the owner's explicit approval.

## Documentation

Start with the [architecture](docs/architecture.md) and the [security policy](docs/security.md). The [documentation index](docs/README.md) lists every design note.
