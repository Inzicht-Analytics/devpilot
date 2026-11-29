import unittest
from unittest.mock import patch
from devpilot.runtime import run, MockAdapter
from devpilot.trusted_registry import TrustedPlanRegistry, RegistryDenied


class RuntimeRegistryTests(unittest.TestCase):
    def test_runtime_resolves_registered_plans(self):
        registry = TrustedPlanRegistry(capacity=2)
        with patch("devpilot.runtime.TrustedPlanRegistry", return_value=registry):
            results = run(MockAdapter(), 2)
        from uuid import UUID
        self.assertEqual(len({r["task_id"] for r in results}), 2)
        for result in results:
            task, plan = registry.resolve(UUID(result["task_id"]))
            self.assertEqual(task.status.value, result["status"])
            self.assertEqual(plan.task_id, result["task_id"])
            self.assertTrue(result["requires_approval"])

    def test_registry_failure_is_not_bypassed(self):
        with patch("devpilot.runtime.TrustedPlanRegistry") as factory:
            factory.return_value.plan.side_effect = RegistryDenied("denied")
            with self.assertRaises(RegistryDenied):
                run(MockAdapter())
