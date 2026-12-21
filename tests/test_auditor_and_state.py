"""Unit tests for the WCAG auditor and durable SQLite WAL state store."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from a11y_night_auditor.auditor import scan_html_file
from a11y_night_auditor.models import Finding, RiskLevel, TaskStatus
from a11y_night_auditor.state import StateStore


class TestAuditorAndState(unittest.TestCase):
    """Covers rule detection, risk escalation, deduplication, and WAL recovery."""

    def test_scan_detects_auto_fixable_and_human_review_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            html = root / "page.html"
            html.write_text(
                "<!DOCTYPE html><html><head></head><body>"
                "<h1>Title</h1><h4>Sub</h4>"
                '<input type="text" placeholder="Email" tabindex="2">'
                "<button></button>"
                '<a href="/x"></a>'
                '<img src="pic.png">'
                "</body></html>",
                encoding="utf-8",
            )
            findings = scan_html_file(html, root)
            rule_ids = {f.rule_id for f in findings}
            self.assertIn("A11Y_HTML_LANG", rule_ids)
            self.assertIn("A11Y_MISSING_TITLE", rule_ids)
            self.assertIn("A11Y_MISSING_MAIN_LANDMARK", rule_ids)
            self.assertIn("A11Y_SKIPPED_HEADING", rule_ids)
            self.assertIn("A11Y_UNLABELED_CONTROL", rule_ids)
            self.assertIn("A11Y_POSITIVE_TABINDEX", rule_ids)
            self.assertIn("A11Y_EMPTY_BUTTON", rule_ids)
            self.assertIn("A11Y_EMPTY_LINK", rule_ids)
            self.assertIn("A11Y_IMG_MISSING_ALT", rule_ids)

            img_finding = next(f for f in findings if f.rule_id == "A11Y_IMG_MISSING_ALT")
            self.assertEqual(img_finding.risk, RiskLevel.HIGH)
            self.assertFalse(img_finding.auto_fixable)

    def test_upsert_deduplicates_and_escalates_high_risk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "state.sqlite3"
            finding_low = Finding(
                fingerprint="fp-low",
                rule_id="A11Y_HTML_LANG",
                source="wcag-local",
                file_path="index.html",
                line=1,
                severity="HIGH",
                risk=RiskLevel.LOW,
                message="Missing lang",
                suggestion="Add lang='en'",
                auto_fixable=True,
                wcag_ref="WCAG 3.1.1",
            )
            finding_high = Finding(
                fingerprint="fp-high",
                rule_id="A11Y_IMG_MISSING_ALT",
                source="wcag-local",
                file_path="index.html",
                line=5,
                severity="HIGH",
                risk=RiskLevel.HIGH,
                message="Missing alt",
                suggestion="Human supplies alt text",
                auto_fixable=False,
                wcag_ref="WCAG 1.1.1",
            )
            with StateStore(db) as store:
                self.assertEqual(store.upsert_findings([finding_low, finding_high]), 2)
                self.assertEqual(store.upsert_findings([finding_low, finding_high]), 0)
                tasks = {t.fingerprint: t for t in store.list_tasks()}
                self.assertEqual(tasks["fp-low"].status, TaskStatus.QUEUED)
                self.assertEqual(tasks["fp-high"].status, TaskStatus.NEEDS_HUMAN)

    def test_recover_interrupted_tasks_requeues_or_escalates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "state.sqlite3"
            f1 = Finding(
                fingerprint="fp-1",
                rule_id="A11Y_HTML_LANG",
                source="wcag-local",
                file_path="a.html",
                line=1,
                severity="HIGH",
                risk=RiskLevel.LOW,
                message="Missing lang",
                suggestion="Add lang",
                auto_fixable=True,
            )
            f2 = Finding(
                fingerprint="fp-2",
                rule_id="A11Y_EMPTY_BUTTON",
                source="wcag-local",
                file_path="b.html",
                line=2,
                severity="CRITICAL",
                risk=RiskLevel.LOW,
                message="Empty button",
                suggestion="Add aria-label",
                auto_fixable=True,
            )
            with StateStore(db) as store:
                store.upsert_findings([f1, f2])
                by_fp = {t.fingerprint: t for t in store.list_tasks()}
                # Simulate crash during PATCHED (attempt 1 of 2 -> should requeue)
                store.transition(
                    by_fp["fp-1"].id,
                    "mechanic",
                    TaskStatus.PATCHED,
                    "mid-write",
                    increment_attempts=True,
                )
                # Simulate crash during VERIFYING after exhausting budget (2 of 2 -> human)
                store.transition(
                    by_fp["fp-2"].id,
                    "mechanic",
                    TaskStatus.VERIFYING,
                    "attempt 1",
                    increment_attempts=True,
                )
                store.transition(
                    by_fp["fp-2"].id,
                    "mechanic",
                    TaskStatus.VERIFYING,
                    "attempt 2",
                    increment_attempts=True,
                )

            # Reopen fresh connection as if process restarted after kill -9
            with StateStore(db) as reopened:
                recovered = reopened.recover_interrupted_tasks(max_attempts=2)
                self.assertEqual(len(recovered), 2)
                self.assertEqual(reopened.count_recovery_events(), 2)
                after = {t.fingerprint: t for t in reopened.list_tasks()}
                self.assertEqual(after["fp-1"].status, TaskStatus.QUEUED)
                self.assertEqual(after["fp-2"].status, TaskStatus.NEEDS_HUMAN)


if __name__ == "__main__":
    unittest.main()
