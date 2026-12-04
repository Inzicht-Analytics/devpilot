import { createAuthClient } from '@neon/auth';
import { BetterAuthReactAdapter } from '@neon/auth/react/adapters';
import { useEffect, useState, type FormEvent } from 'react';
import { TaskList } from './TaskList';

const auth = createAuthClient(new URL('/api/auth', window.location.origin).href, {
  adapter: BetterAuthReactAdapter(),
});

export function NeonConnection() {
  const session = auth.useSession();
  const user = session.data?.user;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [databaseStatus, setDatabaseStatus] = useState('');

  useEffect(() => {
    if (!user) return;

    const controller = new AbortController();
    setDatabaseStatus('Checking Postgres…');
    async function checkDatabase() {
      try {
        const response = await fetch('/api/database/status', { signal: controller.signal });
        if (!response.ok || (await response.json()).connected !== true) {
          throw new Error('Database check failed');
        }
        setDatabaseStatus('Postgres connected');
      } catch {
        if (!controller.signal.aborted) setDatabaseStatus('Could not confirm the Postgres connection.');
      }
    }
    void checkDatabase();
    return () => controller.abort();
  }, [user]);

  async function changeSession(operation: () => Promise<{ error: unknown }>, message: string) {
    setBusy(true);
    setError('');
    try {
      const result = await operation();
      if (result.error) setError(message);
    } catch {
      setError(message);
    } finally {
      setBusy(false);
    }
  }

  function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void changeSession(() => auth.signIn.email({
      email: String(form.get('email')),
      password: String(form.get('password')),
    }), 'Sign-in failed. Check your email and password and try again.');
  }

  const connection = (
    <section className="notice neon-connection" aria-labelledby="neon-title">
      <h2 id="neon-title">Neon connection</h2>
      {session.isPending ? <p role="status">Checking your session…</p> : user ? (
        <>
          <p>Signed in as {user.email}</p>
          <p role="status">{databaseStatus}</p>
          <button disabled={busy} onClick={() => void changeSession(
            () => auth.signOut(), 'Sign-out failed. Try again.',
          )}>Sign out</button>
        </>
      ) : (
        <form onSubmit={signIn}>
          <label>Email <input name="email" type="email" autoComplete="username" required /></label>
          <label>Password <input name="password" type="password" autoComplete="current-password" required /></label>
          <button disabled={busy} type="submit">{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
      )}
      {(error || (session.error && !user)) && <p role="alert">{error || 'Could not check your session.'}</p>}
    </section>
  );

  return (
    <>
      {connection}
      {user ? <TaskList key={user.id} /> : (
        <section aria-labelledby="tasks-title">
          <h2 id="tasks-title">Tasks</h2>
          {!session.isPending && <p>Sign in to view your tasks.</p>}
        </section>
      )}
    </>
  );
}
