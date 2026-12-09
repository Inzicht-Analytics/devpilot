"""Durable bookkeeping for reviewed pilot handoffs, not dispatch authority."""
from contextlib import closing
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from enum import Enum
import json
import sqlite3
from uuid import UUID, uuid4

from .owner_auth import OwnerAuth
from .pilot_handoff import PilotHandoff, validate_handoff
from .pilot_receipt import PilotReceipt, verify_pilot_receipt


class ExecutionDenied(ValueError):
    """The execution intent or transition is unavailable or mismatched."""


class ExecutionState(str, Enum):
    PREPARED = "prepared"
    RESERVED = "reserved"
    RUN_OBSERVED = "run_observed"
    VERIFIED = "verified"


@dataclass(frozen=True)
class ExecutionRecord:
    task_id: UUID
    repository: str
    base_sha: str
    proposal_digest: str
    patch_sha256: str
    state: ExecutionState
    run_id: int | None
    receipt: PilotReceipt | None
    created_at: str
    reserved_at: str | None
    observed_at: str | None
    verified_at: str | None


class ExecutionLedger:
    """One trusted local host; same durable file across process restarts.

    A reservation is an owner-authenticated bookkeeping action, not a grant
    to dispatch. A crash after reservation leaves an unknown outcome held
    indefinitely. Never release or retry it automatically.
    """

    def __init__(self, path, auth: OwnerAuth, owner: str, *, simulation: bool = False):
        if type(auth) is not OwnerAuth or type(owner) is not str or not owner.strip():
            raise ExecutionDenied("owner authentication required")
        if type(simulation) is not bool:
            raise ExecutionDenied("invalid ledger mode")
        self.path, self.auth, self.owner = path, auth, owner
        self.simulation = simulation
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS pilot_execution (
                task_id TEXT PRIMARY KEY, repository TEXT NOT NULL,
                base_sha TEXT NOT NULL, proposal_digest TEXT NOT NULL,
                patch_sha256 TEXT NOT NULL, owner TEXT NOT NULL,
                state TEXT NOT NULL, run_id INTEGER UNIQUE, receipt TEXT,
                created_at TEXT NOT NULL, reserved_at TEXT, observed_at TEXT, verified_at TEXT,
                UNIQUE(repository, base_sha, patch_sha256),
                CHECK(
                    (state = 'prepared' AND reserved_at IS NULL AND run_id IS NULL
                     AND observed_at IS NULL AND receipt IS NULL AND verified_at IS NULL) OR
                    (state = 'reserved' AND reserved_at IS NOT NULL AND run_id IS NULL
                     AND observed_at IS NULL AND receipt IS NULL AND verified_at IS NULL) OR
                    (state = 'run_observed' AND reserved_at IS NOT NULL AND run_id IS NOT NULL
                     AND observed_at IS NOT NULL AND receipt IS NULL AND verified_at IS NULL) OR
                    (state = 'verified' AND reserved_at IS NOT NULL AND run_id IS NOT NULL
                     AND observed_at IS NOT NULL AND receipt IS NOT NULL AND verified_at IS NOT NULL)
                )
            )""")

            db.execute("""CREATE TABLE IF NOT EXISTS pilot_ledger_mode (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                mode TEXT NOT NULL CHECK(mode IN ('normal','simulation'))
            )""")
            mode = "simulation" if simulation else "normal"
            existing = db.execute("SELECT mode FROM pilot_ledger_mode WHERE singleton=1").fetchone()
            if existing is None:
                if simulation and db.execute("SELECT 1 FROM pilot_execution LIMIT 1").fetchone():
                    raise ExecutionDenied("existing normal ledger cannot become a simulation ledger")
                db.execute("INSERT INTO pilot_ledger_mode VALUES (1, ?)", (mode,))
            elif existing["mode"] != mode:
                raise ExecutionDenied("ledger mode mismatch")

            db.execute("""CREATE TABLE IF NOT EXISTS pilot_simulation_approval (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE,
                owner TEXT NOT NULL, base_sha TEXT NOT NULL,
                proposal_digest TEXT NOT NULL, patch_sha256 TEXT NOT NULL,
                approved_at TEXT NOT NULL, expires_at TEXT NOT NULL,
                consumed_at TEXT, revoked_at TEXT
            )""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _binding(handoff: PilotHandoff):
        try:
            validate_handoff(handoff)
        except ValueError:
            raise ExecutionDenied("invalid handoff") from None
        r = handoff.request
        return str(r.task_id), r.repository, r.commit_sha, r.proposal_digest, handoff.patch_sha256

    @staticmethod
    def _record(row):
        return ExecutionRecord(
            UUID(row["task_id"]), row["repository"], row["base_sha"], row["proposal_digest"],
            row["patch_sha256"], ExecutionState(row["state"]), row["run_id"],
            PilotReceipt(**json.loads(row["receipt"])) if row["receipt"] else None,
            row["created_at"], row["reserved_at"], row["observed_at"], row["verified_at"],
        )

    def _row(self, db, task_id):
        return db.execute("SELECT * FROM pilot_execution WHERE task_id=? AND owner=?",
                          (task_id, self.owner)).fetchone()

    def _bound(self, db, binding):
        row = self._row(db, binding[0])
        if row is None or tuple(row[k] for k in
                ("task_id", "repository", "base_sha", "proposal_digest", "patch_sha256")) != binding:
            raise ExecutionDenied("execution identity mismatch")
        return row

    def get(self, task_id: UUID) -> ExecutionRecord | None:
        if type(task_id) is not UUID:
            raise ExecutionDenied("invalid task")
        with closing(self._connect()) as db:
            row = self._row(db, str(task_id))
            return self._record(row) if row is not None else None

    def register(self, handoff: PilotHandoff) -> ExecutionRecord:
        """Register a trusted-host handoff; persist digests only, never patch bytes."""
        binding = self._binding(handoff)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self._row(db, binding[0]) is None:
                try:
                    db.execute("INSERT INTO pilot_execution "
                               "(task_id, repository, base_sha, proposal_digest, patch_sha256, owner, state, created_at) "
                               "VALUES (?, ?, ?, ?, ?, ?, 'prepared', ?)",
                               (*binding, self.owner, self._now()))
                except sqlite3.IntegrityError:
                    raise ExecutionDenied("task or exact patch already registered") from None
            return self._record(self._bound(db, binding))

    def reserve(self, handoff: PilotHandoff, token: str) -> ExecutionRecord:
        """Owner explicitly reserves this exact handoff once; no dispatch occurs."""
        binding = self._binding(handoff)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.auth.verify(token) != self.owner:
                raise ExecutionDenied("owner authentication required")
            row = self._bound(db, binding)
            if row["state"] != ExecutionState.PREPARED.value:
                raise ExecutionDenied("execution already reserved; reconcile, do not retry")
            db.execute("UPDATE pilot_execution SET state='reserved', reserved_at=? WHERE task_id=?",
                       (self._now(), binding[0]))
            return self._record(self._bound(db, binding))

    def approve_simulation(self, handoff: PilotHandoff, token: str, ttl_seconds=300) -> str:
        """Authorize one simulated dispatch only; never a live workflow write."""
        if not self.simulation:
            raise ExecutionDenied("dedicated simulation ledger required")
        binding = self._binding(handoff)
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 900:
            raise ExecutionDenied("invalid approval lifetime")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.auth.verify(token) != self.owner:
                raise ExecutionDenied("owner authentication required")
            row = self._bound(db, binding)
            if row["state"] != ExecutionState.PREPARED.value:
                raise ExecutionDenied("execution is not prepared")
            now = datetime.now(timezone.utc)
            approval_id = str(uuid4())
            try:
                db.execute("INSERT INTO pilot_simulation_approval "
                           "(id, task_id, owner, base_sha, proposal_digest, patch_sha256, approved_at, expires_at) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (approval_id, binding[0], self.owner, *binding[2:],
                            now.isoformat(), (now + timedelta(seconds=ttl_seconds)).isoformat()))
            except sqlite3.IntegrityError:
                raise ExecutionDenied("simulation approval already exists") from None
            return approval_id

    def revoke_simulation(self, approval_id: str, token: str) -> None:
        if not self.simulation:
            raise ExecutionDenied("dedicated simulation ledger required")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.auth.verify(token) != self.owner:
                raise ExecutionDenied("owner authentication required")
            result = db.execute("UPDATE pilot_simulation_approval SET revoked_at=? "
                                "WHERE id=? AND owner=? AND consumed_at IS NULL AND revoked_at IS NULL",
                                (self._now(), approval_id, self.owner))
            if result.rowcount != 1:
                raise ExecutionDenied("simulation approval unavailable")

    def claim_simulation(self, handoff: PilotHandoff, approval_id: str) -> ExecutionRecord:
        """Consume an exact simulation approval and reserve atomically."""
        if not self.simulation:
            raise ExecutionDenied("dedicated simulation ledger required")
        binding = self._binding(handoff)
        if type(approval_id) is not str or len(approval_id) != 36:
            raise ExecutionDenied("invalid approval identity")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self._bound(db, binding)
            if row["state"] != ExecutionState.PREPARED.value:
                raise ExecutionDenied("execution already reserved; reconcile, do not retry")
            now = self._now()
            approved = db.execute("UPDATE pilot_simulation_approval SET consumed_at=? "
                                  "WHERE id=? AND task_id=? AND owner=? AND base_sha=? "
                                  "AND proposal_digest=? AND patch_sha256=? "
                                  "AND consumed_at IS NULL AND revoked_at IS NULL AND expires_at > ?",
                                  (now, approval_id, binding[0], self.owner, *binding[2:], now))
            if approved.rowcount != 1:
                raise ExecutionDenied("simulation approval unavailable or mismatched")
            db.execute("UPDATE pilot_execution SET state='reserved', reserved_at=? WHERE task_id=?",
                       (now, binding[0]))
            return self._record(self._bound(db, binding))

    def observe_run(self, handoff: PilotHandoff, run_id: int) -> ExecutionRecord:
        """Trusted host reports a run ID; it is NOT proof of successful dispatch."""
        if type(run_id) is not int or not 1 <= run_id <= 2**63 - 1:
            raise ExecutionDenied("invalid run ID")
        binding = self._binding(handoff)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self._bound(db, binding)
            if row["state"] in (ExecutionState.RUN_OBSERVED.value, ExecutionState.VERIFIED.value):
                if row["run_id"] == run_id:
                    return self._record(row)
                raise ExecutionDenied("different run already bound")
            if row["state"] != ExecutionState.RESERVED.value:
                raise ExecutionDenied("reservation required")
            try:
                db.execute("UPDATE pilot_execution SET state='run_observed', run_id=?, observed_at=? "
                           "WHERE task_id=?", (run_id, self._now(), binding[0]))
            except sqlite3.IntegrityError:
                raise ExecutionDenied("run already bound to another intent") from None
            return self._record(self._bound(db, binding))

    def verify_and_record(self, handoff: PilotHandoff, **evidence) -> ExecutionRecord:
        """Invoke the actual receipt verifier before storing verified evidence."""
        binding = self._binding(handoff)
        receipt = verify_pilot_receipt(handoff, **evidence)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self._bound(db, binding)
            if row["run_id"] != receipt.run_id:
                raise ExecutionDenied("receipt does not match bound run")
            if row["state"] == ExecutionState.VERIFIED.value:
                # Draft flag is mutable; keep the original receipt snapshot.
                stored = self._record(row)
                original = asdict(stored.receipt)
                current = asdict(receipt)
                original.pop("draft")
                current.pop("draft")
                if original != current:
                    raise ExecutionDenied("verified receipt differs")
                return stored
            if row["state"] != ExecutionState.RUN_OBSERVED.value:
                raise ExecutionDenied("observed run required")
            db.execute("UPDATE pilot_execution SET state='verified', receipt=?, verified_at=? "
                       "WHERE task_id=?", (json.dumps(asdict(receipt), sort_keys=True),
                                           self._now(), binding[0]))
            return self._record(self._bound(db, binding))
