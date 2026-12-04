from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from devpilot.github_read import PILOT_REPOSITORY
from devpilot.orchestrator import TaskStatus
from devpilot.planning import PlanningDenied, RepositorySnapshot
from devpilot.planning_queue import PlanningQueue


class PlanningQueueTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'queue.sqlite3'
        self.queue = PlanningQueue(self.path)
        self.snapshot = RepositorySnapshot(PILOT_REPOSITORY, (), ())

    def test_tasks_and_plans_survive_reopening(self):
        first = self.queue.enqueue('First change')
        second = self.queue.enqueue('Second change')
        self.assertEqual(PlanningQueue(self.path).get(first.id), (first, None))

        saved = PlanningQueue(self.path).plan_next(self.snapshot)
        task, plan = saved
        self.assertEqual((task.id, task.status), (first.id, TaskStatus.AWAITING_APPROVAL))
        self.assertEqual((plan.task_id, plan.repository, plan.title),
                         (str(first.id), PILOT_REPOSITORY, first.title))
        self.assertTrue(plan.requires_approval)
        self.assertEqual(tuple(event.to_status for event in task.events), (
            TaskStatus.QUEUED, TaskStatus.PLANNING, TaskStatus.AWAITING_APPROVAL,
        ))
        self.assertEqual(PlanningQueue(self.path).get(first.id), saved)
        self.assertEqual(PlanningQueue(self.path).get(second.id), (second, None))
        self.assertEqual(PlanningQueue(self.path).plan_next(self.snapshot)[0].id, second.id)
        self.assertIsNone(PlanningQueue(self.path).plan_next(self.snapshot))

    def test_rejected_snapshot_leaves_task_available_for_retry(self):
        task = self.queue.enqueue('Retry after a rejected snapshot')
        outside_repo = RepositorySnapshot('example/other', (), ())
        with self.assertRaises(PlanningDenied):
            self.queue.plan_next(outside_repo)
        self.assertEqual(PlanningQueue(self.path).get(task.id), (task, None))
        self.assertEqual(self.queue.plan_next(self.snapshot)[0].id, task.id)

    def test_concurrent_workers_cannot_plan_the_same_task_twice(self):
        task = self.queue.enqueue('One task for two workers')
        ready = Barrier(2, timeout=5)

        def run_worker():
            queue = PlanningQueue(self.path)
            ready.wait()
            return queue.plan_next(self.snapshot)

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda _: run_worker(), range(2)))
        planned = [result for result in results if result is not None]
        self.assertEqual(len(planned), 1)
        self.assertEqual(self.queue.get(task.id), planned[0])

    def test_cli_preserves_task_when_github_credentials_are_missing(self):
        env = os.environ.copy()
        env.pop('DEVPILOT_READ_TOKEN', None)

        def run(*args):
            return subprocess.run(
                [sys.executable, '-m', 'devpilot.planning_queue', '--db', str(self.path), *args],
                env=env, capture_output=True, text=True, timeout=10,
            )

        idle = run('plan-next')
        self.assertEqual(idle.returncode, 0, idle.stderr)
        self.assertEqual(json.loads(idle.stdout), {'result': None})
        created = run('enqueue', 'Review the dashboard copy')
        self.assertEqual(created.returncode, 0, created.stderr)
        queued = json.loads(created.stdout)['result']
        self.assertEqual(queued['status'], 'queued')
        missing_token = run('plan-next')
        self.assertEqual(missing_token.returncode, 1)
        self.assertIn('Set DEVPILOT_READ_TOKEN or use --public-read', missing_token.stderr)
        shown = run('show', queued['task_id'])
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(json.loads(shown.stdout)['result'], queued)
