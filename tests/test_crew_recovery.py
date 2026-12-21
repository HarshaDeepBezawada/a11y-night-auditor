"""End-to-end tests for NightAuditorCrew handoffs and Morning Report output."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from a11y_night_auditor.agents import NightAuditorCrew
from a11y_night_auditor.models import TaskStatus
from a11y_night_auditor.runlog import RunLogger
from a11y_night_auditor.state import StateStore


class TestCrewRecovery(unittest.TestCase):
    """Validates full Scout -> Mechanic -> Inspector -> Chronicler execution."""

    def test_full_cycle_fixes_safe_issues_and_escalates_subjective_ones(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "site"
            target.mkdir()
            (target / "index.html").write_text(
                "<!DOCTYPE html>\n"
                "<html>\n"
                "<head>\n"
                '  <meta charset="UTF-8">\n'
                "</head>\n"
                "<body>\n"
                "  <h1>Portal</h1>\n"
                '  <a href="/help"></a>\n'
                "  <h4>Sign In</h4>\n"
                '  <input type="email" placeholder="Work email" tabindex="3">\n'
                '  <button type="submit"></button>\n'
                '  <img src="banner.png">\n'
                "</body>\n"
                "</html>\n",
                encoding="utf-8",
            )
            db_path = root / "runs" / "nightshift.sqlite3"
            log_path = root / "runs" / "test.jsonl"
            report_path = root / "reports" / "morning-report.md"

            with StateStore(db_path) as state:
                logger = RunLogger(log_path, "test-run")
                crew = NightAuditorCrew(
                    target_dir=target,
                    state=state,
                    logger=logger,
                    report_path=report_path,
                    max_attempts=2,
                    use_git_branches=False,
                )
                summary = crew.run_cycle()

                self.assertGreater(summary["processed"], 0)
                self.assertLess(summary["remaining_findings"], summary["queued"])

                tasks = state.list_tasks()
                statuses = {t.status for t in tasks}
                self.assertIn(TaskStatus.READY_FOR_REVIEW, statuses)
                self.assertIn(TaskStatus.NEEDS_HUMAN, statuses)

            report_text = report_path.read_text(encoding="utf-8")
            self.assertIn("Morning Report", report_text)
            self.assertIn("Escalated to Human Review", report_text)
            self.assertIn("A11Y_IMG_MISSING_ALT", report_text)

            lines = log_path.read_text(encoding="utf-8").strip().splitlines()
            self.assertGreaterEqual(len(lines), 4)
            first = json.loads(lines[0])
            self.assertIn("timestamp", first)
            self.assertIn("agent", first)


if __name__ == "__main__":
    unittest.main()
