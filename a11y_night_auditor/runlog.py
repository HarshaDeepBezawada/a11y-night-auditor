"""Append-only structured JSONL run logger for 6+ hour audit trails."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with second precision."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunLogger:
    """Writes timestamped JSONL events to ``runs/<run_id>.jsonl``."""

    def __init__(self, log_path: Path, run_id: str) -> None:
        self.log_path = log_path
        self.run_id = run_id
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def emit(
        self,
        agent: str,
        event: str,
        message: str,
        *,
        task_id: str = "",
        status: str = "ok",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append one structured event line and return the written payload."""
        record: dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "run_id": self.run_id,
            "agent": agent,
            "event": event,
            "status": status,
            "task_id": task_id,
            "message": message,
            "details": details or {},
        }
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")
        return record
