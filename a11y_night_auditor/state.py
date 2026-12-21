"""Durable SQLite WAL checkpoint store for pull-the-plug crash recovery."""

from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path
from typing import Iterable

from .models import ACTIVE_PHASES, Finding, RiskLevel, TaskRecord, TaskStatus
from .runlog import utc_now_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    fingerprint TEXT UNIQUE NOT NULL,
    rule_id TEXT NOT NULL,
    source TEXT NOT NULL,
    file_path TEXT NOT NULL,
    line INTEGER NOT NULL,
    severity TEXT NOT NULL,
    risk TEXT NOT NULL,
    message TEXT NOT NULL,
    suggestion TEXT NOT NULL,
    auto_fixable INTEGER NOT NULL,
    wcag_ref TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    branch_name TEXT NOT NULL DEFAULT '',
    last_error TEXT NOT NULL DEFAULT '',
    resolved_by TEXT NOT NULL DEFAULT '',
    before_count INTEGER NOT NULL DEFAULT 0,
    after_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    phase TEXT NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL,
    total_findings INTEGER NOT NULL,
    high_severity INTEGER NOT NULL,
    quality_gate TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _row_to_task(row: sqlite3.Row) -> TaskRecord:
    return TaskRecord(
        id=row["id"],
        fingerprint=row["fingerprint"],
        rule_id=row["rule_id"],
        source=row["source"],
        file_path=row["file_path"],
        line=row["line"],
        severity=row["severity"],
        risk=RiskLevel(row["risk"]),
        message=row["message"],
        suggestion=row["suggestion"],
        auto_fixable=bool(row["auto_fixable"]),
        wcag_ref=row["wcag_ref"],
        status=TaskStatus(row["status"]),
        attempts=row["attempts"],
        branch_name=row["branch_name"],
        last_error=row["last_error"],
        resolved_by=row["resolved_by"],
        before_count=row["before_count"],
        after_count=row["after_count"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class StateStore:
    """Atomic SQLite-backed task ledger with WAL durability."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=FULL;")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    def __enter__(self) -> StateStore:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def upsert_findings(self, findings: Iterable[Finding]) -> int:
        """Insert newly discovered findings; skip duplicates already tracked."""
        inserted = 0
        now = utc_now_iso()
        with self._conn:
            for item in findings:
                cursor = self._conn.execute(
                    "SELECT 1 FROM tasks WHERE fingerprint = ?",
                    (item.fingerprint,),
                )
                if cursor.fetchone() is not None:
                    continue
                task_id = f"a11y-{uuid.uuid4().hex[:8]}"
                initial_status = (
                    TaskStatus.QUEUED
                    if item.auto_fixable and item.risk == RiskLevel.LOW
                    else TaskStatus.NEEDS_HUMAN
                )
                note = (
                    "Queued for automated fix."
                    if initial_status == TaskStatus.QUEUED
                    else "Escalated for human review (high risk or subjective fix)."
                )
                self._conn.execute(
                    """
                    INSERT INTO tasks (
                        id, fingerprint, rule_id, source, file_path, line,
                        severity, risk, message, suggestion, auto_fixable,
                        wcag_ref, status, attempts, branch_name, last_error,
                        resolved_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', '', '', ?, ?)
                    """,
                    (
                        task_id,
                        item.fingerprint,
                        item.rule_id,
                        item.source,
                        item.file_path,
                        item.line,
                        item.severity,
                        item.risk.value,
                        item.message,
                        item.suggestion,
                        int(item.auto_fixable),
                        item.wcag_ref,
                        initial_status.value,
                        now,
                        now,
                    ),
                )
                self._record_event(task_id, "scout", initial_status.value, note, now)
                inserted += 1
        return inserted

    def recover_interrupted_tasks(self, max_attempts: int) -> list[TaskRecord]:
        """Detect tasks left mid-flight after a crash and safely requeue them."""
        active_values = tuple(phase.value for phase in ACTIVE_PHASES)
        placeholders = ",".join("?" for _ in active_values)
        rows = self._conn.execute(
            f"SELECT * FROM tasks WHERE status IN ({placeholders}) ORDER BY updated_at ASC",
            active_values,
        ).fetchall()
        recovered: list[TaskRecord] = []
        now = utc_now_iso()
        with self._conn:
            for row in rows:
                task = _row_to_task(row)
                next_status = (
                    TaskStatus.QUEUED
                    if task.attempts < max_attempts
                    else TaskStatus.NEEDS_HUMAN
                )
                reason = (
                    f"Recovered from interrupted phase '{task.status.value}'; requeued."
                    if next_status == TaskStatus.QUEUED
                    else f"Interrupted in '{task.status.value}' and attempt budget exhausted."
                )
                self._conn.execute(
                    """
                    UPDATE tasks
                    SET status = ?, last_error = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (next_status.value, reason, now, task.id),
                )
                self._record_event(task.id, "recovery", next_status.value, reason, now)
                task.status = next_status
                task.last_error = reason
                task.updated_at = now
                recovered.append(task)
        return recovered

    def next_queued_task(self) -> TaskRecord | None:
        """Fetch the highest-severity queued task."""
        row = self._conn.execute(
            """
            SELECT * FROM tasks
            WHERE status = ?
            ORDER BY
                CASE severity
                    WHEN 'CRITICAL' THEN 0
                    WHEN 'HIGH' THEN 1
                    WHEN 'MEDIUM' THEN 2
                    ELSE 3
                END,
                created_at ASC
            LIMIT 1
            """,
            (TaskStatus.QUEUED.value,),
        ).fetchone()
        return _row_to_task(row) if row is not None else None

    def transition(
        self,
        task_id: str,
        agent: str,
        status: TaskStatus,
        note: str,
        *,
        increment_attempts: bool = False,
        branch_name: str | None = None,
        last_error: str | None = None,
        resolved_by: str | None = None,
        before_count: int | None = None,
        after_count: int | None = None,
    ) -> None:
        """Atomically persist a task phase transition and audit event."""
        now = utc_now_iso()
        updates = ["status = ?", "updated_at = ?"]
        params: list[object] = [status.value, now]
        if increment_attempts:
            updates.append("attempts = attempts + 1")
        if branch_name is not None:
            updates.append("branch_name = ?")
            params.append(branch_name)
        if last_error is not None:
            updates.append("last_error = ?")
            params.append(last_error)
        if resolved_by is not None:
            updates.append("resolved_by = ?")
            params.append(resolved_by)
        if before_count is not None:
            updates.append("before_count = ?")
            params.append(before_count)
        if after_count is not None:
            updates.append("after_count = ?")
            params.append(after_count)
        params.append(task_id)
        with self._conn:
            self._conn.execute(
                f"UPDATE tasks SET {', '.join(updates)} WHERE id = ?",
                tuple(params),
            )
            self._record_event(task_id, agent, status.value, note, now)

    def list_tasks(self) -> list[TaskRecord]:
        """Return all tracked tasks ordered by creation time."""
        rows = self._conn.execute("SELECT * FROM tasks ORDER BY created_at ASC").fetchall()
        return [_row_to_task(row) for row in rows]

    def record_snapshot(
        self,
        label: str,
        total_findings: int,
        high_severity: int,
        quality_gate: str = "UNKNOWN",
    ) -> None:
        """Store a point-in-time metric snapshot for before/after reporting."""
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO snapshots (label, total_findings, high_severity, quality_gate, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (label, total_findings, high_severity, quality_gate, utc_now_iso()),
            )

    def list_snapshots(self) -> list[dict[str, object]]:
        """Return recorded metric snapshots in chronological order."""
        rows = self._conn.execute(
            "SELECT label, total_findings, high_severity, quality_gate, created_at FROM snapshots ORDER BY id ASC"
        ).fetchall()
        return [dict(row) for row in rows]

    def count_recovery_events(self) -> int:
        """Return how many crash-recovery transitions have occurred."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS total FROM events WHERE agent = 'recovery'"
        ).fetchone()
        return int(row["total"]) if row is not None else 0

    def _record_event(
        self,
        task_id: str,
        agent: str,
        phase: str,
        note: str,
        created_at: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO events (task_id, agent, phase, note, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, agent, phase, note, created_at),
        )
