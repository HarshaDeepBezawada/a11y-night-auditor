"""Core domain models for A11y Night Auditor."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TaskStatus(str, Enum):
    """Atomic lifecycle states persisted in SQLite for crash recovery."""

    QUEUED = "queued"
    BRANCHED = "branched"
    PATCHED = "patched"
    VERIFYING = "verifying"
    READY_FOR_REVIEW = "ready_for_review"
    NEEDS_HUMAN = "needs_human"
    SKIPPED = "skipped"


ACTIVE_PHASES = frozenset(
    {TaskStatus.BRANCHED, TaskStatus.PATCHED, TaskStatus.VERIFYING}
)


class RiskLevel(str, Enum):
    """Determines whether an agent may auto-fix or must escalate."""

    LOW = "low"
    HIGH = "high"


@dataclass(frozen=True)
class Finding:
    """Single accessibility or SonarQube issue detected in a file."""

    fingerprint: str
    rule_id: str
    source: str
    file_path: str
    line: int
    severity: str
    risk: RiskLevel
    message: str
    suggestion: str
    auto_fixable: bool
    wcag_ref: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskRecord:
    """Persisted unit of work tracked across restarts."""

    id: str
    fingerprint: str
    rule_id: str
    source: str
    file_path: str
    line: int
    severity: str
    risk: RiskLevel
    message: str
    suggestion: str
    auto_fixable: bool
    wcag_ref: str
    status: TaskStatus
    attempts: int
    branch_name: str
    last_error: str
    created_at: str
    updated_at: str
    resolved_by: str = ""
    before_count: int = 0
    after_count: int = 0
