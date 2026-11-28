"""Trusted-host in-memory registry; never accepts caller-supplied plans.

This is a provenance foundation, not durable storage or execution authority.
"""
from threading import RLock
from uuid import UUID

from .orchestrator import create_task, TaskStatus
from .planning import prepare_plan
from .github_read import PILOT_REPOSITORY


class RegistryDenied(ValueError):
    pass


class TrustedPlanRegistry:
    def __init__(self, capacity=128):
        if type(capacity) is not int or not 1 <= capacity <= 1024:
            raise RegistryDenied("invalid capacity")
        self._capacity = capacity
        self._entries = {}
        self._lock = RLock()

    def enqueue(self, title):
        with self._lock:
            if len(self._entries) >= self._capacity:
                raise RegistryDenied("registry full")
            if type(title) is not str or not 1 <= len(title.strip()) <= 512:
                raise RegistryDenied("invalid title")
            task = create_task(PILOT_REPOSITORY, title)
            self._entries[task.id] = (task, None)
            return task.id

    def _lookup(self, task_id):
        if type(task_id) is not UUID or task_id not in self._entries:
            raise RegistryDenied("unknown task")
        return self._entries[task_id]

    def plan(self, task_id, snapshot):
        with self._lock:
            task, plan = self._lookup(task_id)
            if task.status is not TaskStatus.QUEUED or plan is not None:
                raise RegistryDenied("task already planned")
            pending, proposal = prepare_plan(task, snapshot)
            self._entries[task_id] = (pending, proposal)
            return proposal

    def resolve(self, task_id):
        with self._lock:
            task, plan = self._lookup(task_id)
            if task.status is not TaskStatus.AWAITING_APPROVAL or plan is None:
                raise RegistryDenied("no trusted pending plan")
            return task, plan
