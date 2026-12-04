"""Persist Career Journey tasks and reviewable plans on a trusted local runner."""

import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from uuid import UUID

from .github_read import GitHubReadAdapter, GitHubReadError, PILOT_REPOSITORY
from .orchestrator import AuditEvent, Task, TaskStatus, create_task
from .planning import PlanningDenied, ProposedPlan, RepositorySnapshot, gather_snapshot, prepare_plan


class PlanningQueue:
    """Single-host queue. The SQLite file is writable only by the trusted host."""

    def __init__(self, path: Path):
        self.path = path
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS planning_queue (
                    sequence INTEGER PRIMARY KEY,
                    task_id TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    events TEXT NOT NULL,
                    plan TEXT,
                    CHECK ((status = 'queued' AND plan IS NULL)
                        OR (status = 'awaiting_approval' AND plan IS NOT NULL))
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _encode_events(task: Task) -> str:
        return json.dumps([
            {"from_status": event.from_status, "to_status": event.to_status,
             "reason": event.reason, "occurred_at": event.occurred_at.isoformat()}
            for event in task.events
        ])

    @staticmethod
    def _decode(row: sqlite3.Row) -> tuple[Task, ProposedPlan | None]:
        task_id = UUID(row["task_id"])
        events = tuple(
            AuditEvent(task_id,
                       TaskStatus(event["from_status"]) if event["from_status"] else None,
                       TaskStatus(event["to_status"]), event["reason"],
                       datetime.fromisoformat(event["occurred_at"]))
            for event in json.loads(row["events"])
        )
        task = Task(task_id, PILOT_REPOSITORY, row["title"], TaskStatus(row["status"]), events)
        plan = None
        if row["plan"] is not None:
            payload = json.loads(row["plan"])
            plan = ProposedPlan(str(task.id), task.repository, task.title,
                                tuple(payload["observations"]), tuple(payload["proposed_steps"]))
        return task, plan

    def enqueue(self, title: str) -> Task:
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 512:
            raise PlanningDenied("invalid task title")
        task = create_task(PILOT_REPOSITORY, title)
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO planning_queue (task_id, title, status, events) VALUES (?, ?, ?, ?)",
                       (str(task.id), task.title, task.status.value, self._encode_events(task)))
        return task

    def get(self, task_id: UUID) -> tuple[Task, ProposedPlan | None] | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM planning_queue WHERE task_id = ?", (str(task_id),)).fetchone()
        return self._decode(row) if row is not None else None

    def has_queued_tasks(self) -> bool:
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM planning_queue WHERE status = 'queued' LIMIT 1").fetchone() is not None

    def plan_next(self, snapshot: RepositorySnapshot) -> tuple[Task, ProposedPlan] | None:
        # A prepared snapshot keeps network calls outside the write transaction.
        # The claim and the plan commit together, so an interrupted worker leaves
        # the task queued and concurrent workers cannot plan the same task twice.
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM planning_queue WHERE status = 'queued' ORDER BY sequence LIMIT 1").fetchone()
            if row is None:
                return None
            task, _ = self._decode(row)
            pending, plan = prepare_plan(task, snapshot)
            plan_body = json.dumps({"observations": plan.observations, "proposed_steps": plan.proposed_steps})
            db.execute("UPDATE planning_queue SET status = ?, events = ?, plan = ? WHERE task_id = ?",
                       (pending.status.value, self._encode_events(pending), plan_body, str(pending.id)))
        return pending, plan


def _report(result: tuple[Task, ProposedPlan | None] | None) -> dict | None:
    if result is None:
        return None
    task, plan = result
    return {"task_id": str(task.id), "repository": task.repository, "title": task.title,
            "status": task.status.value, "plan": asdict(plan) if plan else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("enqueue").add_argument("title")
    commands.add_parser("show").add_argument("task_id", type=UUID)
    plan_next = commands.add_parser("plan-next", help="Read Career Journey and prepare one plan")
    plan_next.add_argument("--public-read", action="store_true", help="Read only public GitHub data without a token")
    args = parser.parse_args()

    try:
        queue = PlanningQueue(args.db)
        if args.command == "enqueue":
            result = (queue.enqueue(args.title), None)
        elif args.command == "show":
            result = queue.get(args.task_id)
            if result is None:
                parser.exit(1, "Unknown planning task.\n")
        elif queue.has_queued_tasks():
            token = "" if args.public_read else os.environ.get("DEVPILOT_READ_TOKEN", "")
            if not token.strip() and not args.public_read:
                parser.exit(1, "Set DEVPILOT_READ_TOKEN or use --public-read to read Career Journey.\n")
            adapter = GitHubReadAdapter(token, public_read=args.public_read)
            result = queue.plan_next(gather_snapshot(adapter))
        else:
            result = None
    except GitHubReadError:
        parser.exit(1, "Career Journey metadata read failed. The task is still queued.\n")
    except (ValueError, sqlite3.Error):
        parser.exit(1, "Planning queue operation failed.\n")
    print(json.dumps({"result": _report(result)}))


if __name__ == "__main__":
    main()
