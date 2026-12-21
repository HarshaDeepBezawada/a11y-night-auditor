"""Command-line entrypoint for A11y Night Auditor."""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from .agents import NightAuditorCrew
from .runlog import RunLogger
from .sonarqube import SonarConfig, SonarQubeClient
from .state import StateStore


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="a11y-night-auditor",
        description="Autonomous overnight accessibility & SonarQube agent team.",
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=Path("demo_site"),
        help="Target directory containing HTML/web files to audit.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=Path("runs/nightshift.sqlite3"),
        help="Path to the SQLite WAL checkpoint database.",
    )
    parser.add_argument(
        "--run-log",
        type=Path,
        default=None,
        help="Path to JSONL run log file (defaults to runs/run-<timestamp>.jsonl).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("reports/morning-report.md"),
        help="Output path for the Morning Report Markdown file.",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=int(os.getenv("NIGHTSHIFT_MAX_ATTEMPTS", "2")),
        help="Maximum fix attempts per task before escalating to human review.",
    )
    parser.add_argument(
        "--hours",
        type=float,
        default=0.0,
        help="If > 0, keep running unattended cycles with heartbeats for this many hours.",
    )
    parser.add_argument(
        "--poll-seconds",
        type=int,
        default=int(os.getenv("NIGHTSHIFT_POLL_SECONDS", "60")),
        help="Sleep interval between unattended audit cycles.",
    )
    parser.add_argument(
        "--git-branches",
        action="store_true",
        help="Isolate each fix on a dedicated nightshift/<task-id> git branch.",
    )
    parser.add_argument(
        "--max-tasks",
        type=int,
        default=20,
        help="Maximum number of tasks to process per cycle.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one cycle or an unattended multi-hour night shift."""
    args = _build_parser().parse_args(argv)
    if not args.target.exists() or not args.target.is_dir():
        print(f"Error: target directory not found: {args.target}")
        return 1
    if args.max_attempts < 1:
        print("Error: --max-attempts must be at least 1.")
        return 1

    run_id = datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ")
    log_path = args.run_log or Path("runs") / f"{run_id}.jsonl"
    logger = RunLogger(log_path, run_id)

    sonar_cfg = SonarConfig.from_env()
    sonar_client = SonarQubeClient(sonar_cfg) if sonar_cfg else None

    try:
        state_store = StateStore(args.db)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1

    with state_store as state:
        crew = NightAuditorCrew(
            target_dir=args.target.resolve(),
            state=state,
            logger=logger,
            report_path=args.report,
            max_attempts=max(1, args.max_attempts),
            sonar_client=sonar_client,
            use_git_branches=args.git_branches,
        )
        logger.emit(
            "system",
            "session_started",
            f"Starting A11y Night Auditor against {args.target}.",
            details={
                "hours": args.hours,
                "poll_seconds": args.poll_seconds,
                "sonar_connected": sonar_client is not None,
                "tirion_cli": crew.tirion.is_cli_available(),
            },
        )

        if args.hours <= 0:
            summary = crew.run_cycle(max_tasks=args.max_tasks)
            print(
                f"Done | recovered={summary['recovered']} queued={summary['queued']} "
                f"processed={summary['processed']} remaining={summary['remaining_findings']}"
            )
            print(f"Morning Report: {args.report}")
            print(f"Run Log:        {log_path}")
            return 0

        deadline = time.monotonic() + (args.hours * 3600.0)
        cycle = 0
        while time.monotonic() < deadline:
            cycle += 1
            summary = crew.run_cycle(max_tasks=args.max_tasks)
            logger.emit(
                "system",
                "heartbeat",
                f"Cycle {cycle} complete; sleeping {args.poll_seconds}s.",
                details={"cycle": cycle, **summary},
            )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(args.poll_seconds, remaining))

        logger.emit("system", "session_completed", f"Completed {cycle} overnight cycle(s).")
    return 0
