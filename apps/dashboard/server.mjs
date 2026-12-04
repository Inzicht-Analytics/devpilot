import { existsSync } from 'node:fs';
import { loadEnvFile } from 'node:process';
import { fileURLToPath } from 'node:url';
import { handleAuthProxyRequest, validateCookieConfig } from '@neon/auth/server';
import { neon } from '@neondatabase/serverless';
import express from 'express';

// Neon deploy writes these files next to neon.ts. Explicit process env takes precedence.
for (const name of ['.env.local', '.env']) {
  const path = new URL(`../../${name}`, import.meta.url);
  if (existsSync(path)) loadEnvFile(path);
}

const { DATABASE_URL, NEON_AUTH_BASE_URL, NEON_AUTH_COOKIE_SECRET, PORT } = process.env;
const port = Number(PORT ?? 3000);
const app = express();
app.disable('x-powered-by');

const auth = NEON_AUTH_BASE_URL && NEON_AUTH_COOKIE_SECRET
  ? { baseUrl: NEON_AUTH_BASE_URL, cookieSecret: NEON_AUTH_COOKIE_SECRET }
  : null;
if (auth) validateCookieConfig({ secret: auth.cookieSecret });
const sql = DATABASE_URL ? neon(DATABASE_URL) : null;

app.use('/api', (_req, res, next) => {
  res.set('Cache-Control', 'no-store');
  next();
});

function authRequest(req, pathname, query = '') {
  const url = new URL(`${pathname}${query}`, `http://localhost:${port}`);
  return new Request(url, {
    method: req.method,
    headers: req.headers,
    body: req.body,
  });
}

function authHandler(path) {
  return async (req, res) => {
    if (!auth) return res.status(503).json({ message: 'Neon Auth is unavailable.' });
    const upstream = await handleAuthProxyRequest({
      ...auth,
      path,
      request: authRequest(req, `/api/auth/${path}`),
    });
    for (const cookie of upstream.headers.getSetCookie()) res.append('Set-Cookie', cookie);
    const contentType = upstream.headers.get('content-type');
    if (contentType) res.type(contentType);
    res.status(upstream.status).send(Buffer.from(await upstream.arrayBuffer()));
  };
}

const authBody = express.text({ type: 'application/json', limit: '8kb' });
app.get('/api/auth/get-session', authHandler('get-session'));
app.post('/api/auth/sign-in/email', authBody, authHandler('sign-in/email'));
app.post('/api/auth/sign-out', authBody, authHandler('sign-out'));

async function requireSession(req, res, next) {
  if (!auth) return res.status(503).json({ message: 'Neon Auth is unavailable.' });
  const upstream = await handleAuthProxyRequest({
    ...auth,
    path: 'get-session',
    request: authRequest(req, '/api/auth/get-session', '?disableCookieCache=true'),
  });
  if (upstream.status === 401) return res.sendStatus(401);
  if (!upstream.ok) return res.status(502).json({ message: 'Could not verify your session.' });
  const session = await upstream.json();
  const userId = session?.user?.id;
  if (typeof userId !== 'string' || !userId || !session.session) return res.sendStatus(401);
  for (const cookie of upstream.headers.getSetCookie()) res.append('Set-Cookie', cookie);
  res.locals.userId = userId;
  next();
}

app.get('/api/database/status', requireSession, async (_req, res) => {
  if (!sql) return res.status(503).json({ message: 'Postgres is unavailable.' });

  const [{ connected }] = await sql`SELECT true AS connected`;
  res.json({ connected });
});

app.get('/api/tasks', requireSession, async (_req, res) => {
  if (!sql) return res.status(503).json({ message: 'Postgres is unavailable.' });

  const limit = 100;
  const tasks = await sql`
    SELECT id, title, status, updated_at AS "updatedAt"
    FROM devpilot_private.tasks
    WHERE owner_id = ${res.locals.userId}
    ORDER BY updated_at DESC, id DESC
    LIMIT ${limit + 1}
  `;
  res.json({ tasks: tasks.slice(0, limit), hasMore: tasks.length > limit });
});

app.use('/api', (_req, res) => res.sendStatus(404));
app.use('/api', (error, _req, res, _next) => {
  const status = error.status === 413 ? 413 : 502;
  res.status(status).json({ message: 'The service request failed.' });
});

if (process.argv.includes('--dev')) {
  const { createServer } = await import('vite');
  const vite = await createServer({ server: { middlewareMode: true } });
  app.use(vite.middlewares);
} else {
  app.use(express.static(fileURLToPath(new URL('./dist', import.meta.url))));
}

app.listen(port, '0.0.0.0', (error) => {
  if (error) throw error;
  console.log(`DevPilot listening on port ${port}`);
});
