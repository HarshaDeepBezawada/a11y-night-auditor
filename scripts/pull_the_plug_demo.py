"""Reproducible pull-the-plug crash recovery demo for video recording."""

from __future__ import annotations

import tempfile
from pathlib import Path

from a11y_night_auditor.agents import NightAuditorCrew
from a11y_night_auditor.models import TaskStatus
from a11y_night_auditor.runlog import RunLogger
from a11y_night_auditor.state import StateStore


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / "site"
        target.mkdir()
        (target / "index.html").write_text(
            "<!DOCTYPE html><html><head></head><body>"
            "<h1>Portal</h1><button></button><img src='hero.png'>"
            "</body></html>\n",
            encoding="utf-8",
        )
        db_path = root / "runs" / "crash_demo.sqlite3"
        log_path = root / "runs" / "crash_demo.jsonl"
        report_path = root / "reports" / "crash_demo_report.md"

        print("=== [1/3] Starting Scout & simulating mid-task crash (kill -9) ===")
        with StateStore(db_path) as state:
            logger = RunLogger(log_path, "pull-the-plug-demo")
            crew = NightAuditorCrew(
                target_dir=target,
                state=state,
                logger=logger,
                report_path=report_path,
            )
            queued = crew.run_scout(snapshot_label="before")
            task = state.next_queued_task()
            assert task is not None
            state.transition(
                task.id,
                "mechanic",
                TaskStatus.PATCHED,
                "Simulated power cut immediately after patching.",
                increment_attempts=True,
                branch_name=f"nightshift/{task.id}",
            )
            print(f"Queued tasks: {queued}")
            print(f"CRASHED mid-flight on task {task.id} ({task.rule_id}) in phase: patched")

        print("\n=== [2/3] Restarting process from SQLite WAL checkpoint ===")
        with StateStore(db_path) as state:
            logger = RunLogger(log_path, "pull-the-plug-demo-resume")
            crew = NightAuditorCrew(
                target_dir=target,
                state=state,
                logger=logger,
                report_path=report_path,
            )
            summary = crew.run_cycle()
            print(f"Recovered interrupted tasks: {summary['recovered']}")
            print(f"Processed after resume:      {summary['processed']}")
            print(f"Remaining (human review):    {summary['remaining_findings']}")
            print(f"Total recovery events:       {state.count_recovery_events()}")

        print("\n=== [3/3] Honesty check from generated Morning Report ===")
        for line in report_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("- **") or line.startswith("| "):
                print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
