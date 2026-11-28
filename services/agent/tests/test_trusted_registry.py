import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from devpilot.github_read import PILOT_REPOSITORY
from devpilot.planning import RepositorySnapshot
from devpilot.trusted_registry import TrustedPlanRegistry, RegistryDenied


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = TrustedPlanRegistry(2)
        self.snapshot = RepositorySnapshot(PILOT_REPOSITORY, (), ())

    def test_unknown_and_unplanned_denied(self):
        with self.assertRaises(RegistryDenied):
            self.registry.resolve(uuid4())
        with self.assertRaises(RegistryDenied):
            self.registry.resolve(self.registry.enqueue("review"))

    def test_exact_generated_plan(self):
        key = self.registry.enqueue("review")
        proposal = self.registry.plan(key, self.snapshot)
        task, stored = self.registry.resolve(key)
        self.assertIs(stored, proposal)
        self.assertEqual(str(task.id), stored.task_id)
        with self.assertRaises(RegistryDenied):
            self.registry.plan(key, self.snapshot)

    def test_capacity(self):
        self.registry.enqueue("one")
        self.registry.enqueue("two")
        with self.assertRaises(RegistryDenied):
            self.registry.enqueue("three")

    def test_concurrent_plan_only_once(self):
        key = self.registry.enqueue("review")
        def attempt(_):
            try:
                self.registry.plan(key, self.snapshot)
                return True
            except RegistryDenied:
                return False
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(8))), 1)
