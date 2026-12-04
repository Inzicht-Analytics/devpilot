# DevPilot

Supervised autonomous development agent — Milestone 1 foundation.

**Current functionality:** React dashboard with Neon sign-in, a Postgres connection check, and a read-only task list, plus the Python planning-only action policy and CI validation. No live agent execution or repository-writing capability is enabled.

## Repository layout
- `apps/dashboard` — React/Vite dashboard and Node server
- `services/agent` — deny-by-default Python policy
- `supabase/migrations` — proposed private database schema, **not applied**
- `docs` — architecture and security requirements
- `.github/workflows/ci.yml` — test/build checks with a committed dependency lockfile

## Local development
Node 22+ and Python 3.11+ are recommended.

```sh
npm ci
npm ci --prefix apps/dashboard
npm run dev
```

Run `neon deploy` from the repository root to provision the services and pull `DATABASE_URL` and `NEON_AUTH_BASE_URL` into `.env.local` or the existing `.env`. Set `NEON_AUTH_COOKIE_SECRET` in that file or in the server environment using a persistent random secret of at least 32 characters. `openssl rand -base64 32` generates a suitable value. The dashboard uses an existing Neon Auth email/password account. Register the dashboard origin in the branch's Neon Auth trusted domains when using a non-localhost URL.

Run `npm run build` and `npm start` from the repository root to serve the production build on port 3000. Set `PORT` to use another port. After sign-in, the dashboard checks Postgres with a read-only query through the Node server.

### Dashboard tasks

Apply `neon/migrations/001_dashboard_tasks.sql` on a Neon preview branch before testing the dashboard. The API lists the latest 100 records in `devpilot_private.tasks` owned by the signed-in account. Set each task's `owner_id` to its owner's Neon Auth user ID and keep `updated_at` current when importing a task. Existing agent tasks are local, so a fresh database shows an empty list until records are loaded.

```sh
cd services/agent
python -m unittest discover -s tests -v
```

### Career Journey planning queue

Run these commands from `services/agent`. Use a SQLite file in a private, persistent directory on the runner. `plan-next` reads Career Journey and saves one plan for owner review. Use `--public-read` for public metadata or set `DEVPILOT_READ_TOKEN` and omit the flag. An empty queue returns `{"result": null}`. A failed read leaves the task queued.

```sh
python -m devpilot.planning_queue --db /path/to/private/devpilot.sqlite3 enqueue "Review the dashboard copy"
python -m devpilot.planning_queue --db /path/to/private/devpilot.sqlite3 plan-next --public-read
python -m devpilot.planning_queue --db /path/to/private/devpilot.sqlite3 show TASK_ID
```

The same file preserves tasks and plans across invocations. This local queue is separate from the hosted task list and only prepares plans for review.

## Milestone 1 exit criteria
- [x] Private repository and feature branch
- [x] Dashboard, policy and database schema scaffold
- [x] GitHub Actions CI configured
- [x] Commit `apps/dashboard/package-lock.json` and use `npm ci` in CI
- [ ] CodeRabbit review completed and findings addressed
- [ ] New CI checks pass on final commit

## Approval rules
Do not merge before CI passes, CodeRabbit review is complete, and the owner explicitly approves. Do not deploy to production without explicit approval. The database migration is a proposal only.

See [architecture](docs/architecture.md) and [security policy](docs/security.md).
