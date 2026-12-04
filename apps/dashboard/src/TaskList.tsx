import { useEffect, useState } from 'react';

type Task = {
  id: string;
  title: string;
  status: string;
  updatedAt: string;
};

type TaskListResult = { tasks: Task[]; hasMore: boolean };

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

export function TaskList() {
  const [result, setResult] = useState<TaskListResult | 'error' | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    async function loadTasks() {
      try {
        const response = await fetch('/api/tasks', { signal: controller.signal });
        if (!response.ok) throw new Error('Task request failed');
        setResult(await response.json());
      } catch {
        if (!controller.signal.aborted) setResult('error');
      }
    }
    void loadTasks();
    return () => controller.abort();
  }, []);

  return (
    <section aria-labelledby="tasks-title">
      <h2 id="tasks-title">Tasks</h2>
      {result === null ? <p role="status">Loading tasks…</p> : result === 'error' ? (
        <p role="alert">Could not load tasks. Reload the page to try again.</p>
      ) : result.tasks.length === 0 ? (
        <p>No tasks have been assigned to you yet.</p>
      ) : (
        <>
          {result.hasMore && <p>Showing your 100 most recently updated tasks.</p>}
          <ul className="task-list">
            {result.tasks.map(task => (
              <li key={task.id}>
                <article>
                  <div>
                    <h3>{task.title}</h3>
                    <small>Updated <time dateTime={task.updatedAt}>{dateTime.format(new Date(task.updatedAt))}</time></small>
                  </div>
                  <span className="task-status">{task.status.replaceAll('_', ' ')}</span>
                </article>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
