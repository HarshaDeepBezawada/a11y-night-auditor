"""The four-agent A11y Night Auditor team: Scout, Mechanic, Inspector, Chronicler."""

from __future__ import annotations

from pathlib import Path

from .auditor import scan_directory, scan_html_file
from .git_ops import GitOps
from .models import TaskRecord, TaskStatus
from .omega_bridge import OmegaBridge
from .runlog import RunLogger, utc_now_iso
from .sonarqube import SonarQubeClient
from .state import StateStore
from .tirion import TirionAdapter


class NightAuditorCrew:
    """Coordinates handoffs between Scout, Mechanic, Inspector, and Chronicler."""

    def __init__(
        self,
        *,
        target_dir: Path,
        state: StateStore,
        logger: RunLogger,
        report_path: Path,
        max_attempts: int = 2,
        sonar_client: SonarQubeClient | None = None,
        tirion: TirionAdapter | None = None,
        omega: OmegaBridge | None = None,
        git_ops: GitOps | None = None,
        use_git_branches: bool = False,
    ) -> None:
        self.target_dir = target_dir
        self.state = state
        self.logger = logger
        self.report_path = report_path
        self.max_attempts = max_attempts
        self.sonar_client = sonar_client
        self.tirion = tirion or TirionAdapter()
        self.omega = omega or OmegaBridge()
        self.git_ops = git_ops or GitOps(target_dir)
        self.use_git_branches = use_git_branches

    def recover_on_startup(self) -> int:
        """Resume cleanly after an unexpected shutdown (pull-the-plug test)."""
        recovered = self.state.recover_interrupted_tasks(self.max_attempts)
        for task in recovered:
            self.logger.emit(
                "recovery",
                "task_recovered",
                task.last_error,
                task_id=task.id,
                status=task.status.value,
            )
        return len(recovered)

    def run_scout(self, snapshot_label: str = "scan") -> int:
        """Scout agent: scan HTML/WCAG rules and SonarQube Cloud issues."""
        findings = scan_directory(self.target_dir)
        qg_status = "LOCAL_ONLY"
        if self.sonar_client is not None:
            sonar_issues = self.sonar_client.fetch_open_issues()
            findings.extend(sonar_issues)
            qg_status = self.sonar_client.fetch_quality_gate_status()

        high_sev = sum(1 for item in findings if item.severity in {"CRITICAL", "HIGH"})
        self.state.record_snapshot(snapshot_label, len(findings), high_sev, qg_status)
        added = self.state.upsert_findings(findings)
        self.logger.emit(
            "scout",
            "scan_completed",
            f"Scanned {len(findings)} finding(s); queued {added} new task(s).",
            details={
                "total_findings": len(findings),
                "high_severity": high_sev,
                "new_tasks": added,
                "quality_gate": qg_status,
            },
        )
        return added

    def run_next_task(self) -> TaskRecord | None:
        """Process one queued task through Mechanic -> Inspector handoff."""
        task = self.state.next_queued_task()
        if task is None:
            return None

        branch_name = f"nightshift/{task.id}"
        original_branch = self.git_ops.current_branch() if self.use_git_branches else ""
        if self.use_git_branches:
            self.git_ops.ensure_branch(branch_name)

        self.state.transition(
            task.id,
            "mechanic",
            TaskStatus.BRANCHED,
            f"Prepared isolated workspace branch '{branch_name}'.",
            increment_attempts=True,
            branch_name=branch_name,
        )
        self.logger.emit(
            "mechanic",
            "branch_ready",
            f"Working on {task.rule_id} in {task.file_path}:{task.line}.",
            task_id=task.id,
            details={"branch": branch_name, "attempt": task.attempts + 1},
        )

        target_file = self.target_dir / task.file_path
        before_count = (
            len(scan_html_file(target_file, self.target_dir))
            if target_file.exists() and target_file.suffix.lower() in {".html", ".htm"}
            else 0
        )

        fix_result = self.tirion.apply_fix(self.target_dir, task)
        if not fix_result.applied:
            self._handle_failure(task, fix_result.summary, original_branch)
            return task

        self.state.transition(
            task.id,
            "mechanic",
            TaskStatus.PATCHED,
            fix_result.summary,
            resolved_by=fix_result.engine,
            before_count=before_count,
        )
        self.logger.emit(
            "mechanic",
            "patch_applied",
            fix_result.summary,
            task_id=task.id,
            details={"engine": fix_result.engine},
        )

        self._verify_task(task, target_file, before_count, fix_result.engine, original_branch)
        return task

    def _verify_task(
        self,
        task: TaskRecord,
        target_file: Path,
        before_count: int,
        engine: str,
        original_branch: str,
    ) -> None:
        """Inspector agent: confirm issue count dropped and no regression occurred."""
        self.state.transition(
            task.id,
            "inspector",
            TaskStatus.VERIFYING,
            "Re-running WCAG accessibility audit on patched file.",
        )
        after_count = (
            len(scan_html_file(target_file, self.target_dir))
            if target_file.exists() and target_file.suffix.lower() in {".html", ".htm"}
            else 0
        )
        if after_count < before_count:
            if self.use_git_branches:
                self.git_ops.commit_file(
                    task.file_path,
                    f"fix(a11y): resolve {task.rule_id} in {task.file_path}",
                )
                if original_branch and original_branch not in {"no-git", "unknown"}:
                    self.git_ops.ensure_branch(original_branch)
            self.state.transition(
                task.id,
                "inspector",
                TaskStatus.READY_FOR_REVIEW,
                f"Verified fix via {engine}: findings {before_count} -> {after_count}.",
                after_count=after_count,
                resolved_by=engine,
            )
            self.logger.emit(
                "inspector",
                "verification_passed",
                f"{task.file_path} findings dropped {before_count} -> {after_count}.",
                task_id=task.id,
                details={"before": before_count, "after": after_count, "engine": engine},
            )
            return

        if self.use_git_branches:
            self.git_ops.restore_file(task.file_path)
            if original_branch and original_branch not in {"no-git", "unknown"}:
                self.git_ops.ensure_branch(original_branch)
        self._handle_failure(
            task,
            f"Verification failed: findings stayed {before_count} -> {after_count}.",
            original_branch,
        )

    def _handle_failure(self, task: TaskRecord, reason: str, original_branch: str) -> None:
        if self.use_git_branches and original_branch not in {"", "no-git", "unknown"}:
            self.git_ops.ensure_branch(original_branch)
        attempts_used = task.attempts + 1
        next_status = (
            TaskStatus.NEEDS_HUMAN
            if attempts_used >= self.max_attempts
            else TaskStatus.QUEUED
        )
        self.state.transition(
            task.id,
            "inspector",
            next_status,
            reason,
            last_error=reason,
        )
        self.logger.emit(
            "inspector",
            "verification_failed",
            reason,
            task_id=task.id,
            status=next_status.value,
            details={"attempts_used": attempts_used, "max_attempts": self.max_attempts},
        )

    def run_cycle(self, max_tasks: int = 20) -> dict[str, int]:
        """Run one complete overnight cycle: recover -> scout -> fix -> report."""
        recovered = self.recover_on_startup()
        queued = self.run_scout(snapshot_label="before")
        processed = 0
        while processed < max_tasks:
            task = self.run_next_task()
            if task is None:
                break
            processed += 1
        post_findings = scan_directory(self.target_dir)
        high_sev = sum(1 for item in post_findings if item.severity in {"CRITICAL", "HIGH"})
        qg_status = (
            self.sonar_client.fetch_quality_gate_status()
            if self.sonar_client is not None
            else "LOCAL_ONLY"
        )
        self.state.record_snapshot("after", len(post_findings), high_sev, qg_status)
        self.write_morning_report()
        return {
            "recovered": recovered,
            "queued": queued,
            "processed": processed,
            "remaining_findings": len(post_findings),
        }

    def write_morning_report(self) -> Path:
        """Chronicler agent: generate an honest, judge-ready Morning Report."""
        tasks = self.state.list_tasks()
        snapshots = self.state.list_snapshots()
        recoveries = self.state.count_recovery_events()
        ready = [t for t in tasks if t.status == TaskStatus.READY_FOR_REVIEW]
        needs_human = [t for t in tasks if t.status == TaskStatus.NEEDS_HUMAN]
        queued = [t for t in tasks if t.status == TaskStatus.QUEUED]

        before_total = snapshots[0]["total_findings"] if snapshots else 0
        after_total = snapshots[-1]["total_findings"] if snapshots else 0
        latest_qg = snapshots[-1]["quality_gate"] if snapshots else "UNKNOWN"
        team = self.omega.describe_team()

        lines = [
            "# A11y Night Auditor — Morning Report",
            "",
            f"- **Generated:** `{utc_now_iso()}`",
            f"- **Target directory:** `{self.target_dir}`",
            f"- **SonarQube Quality Gate:** `{latest_qg}`",
            f"- **Omega live sync:** `{'enabled' if team['live_sync'] else 'local durable mode'}`",
            f"- **Findings delta:** `{before_total}` → `{after_total}`",
            f"- **Crash recoveries logged:** `{recoveries}`",
            "",
            "## Summary",
            "",
            "| Status | Count |",
            "|---|---:|",
            f"| Ready for human review (verified fixes) | {len(ready)} |",
            f"| Needs human judgment (escalated honestly) | {len(needs_human)} |",
            f"| Still queued | {len(queued)} |",
            "",
        ]

        lines.extend(["## Verified Fixes Ready for Review", ""])
        if ready:
            for item in ready:
                lines.append(
                    f"- **`{item.rule_id}`** in `{item.file_path}:{item.line}` "
                    f"({item.wcag_ref}) — fixed via `{item.resolved_by}` "
                    f"on branch `{item.branch_name}` "
                    f"(file findings: `{item.before_count}` → `{item.after_count}`)"
                )
        else:
            lines.append("- No automated fixes verified in this run.")

        lines.extend(["", "## Escalated to Human Review (What I Refused to Guess)", ""])
        if needs_human:
            for item in needs_human:
                reason = item.last_error or "Requires human context or design decision."
                lines.append(
                    f"- **`{item.rule_id}`** in `{item.file_path}:{item.line}` "
                    f"({item.severity}) — {item.message} *(Reason: {reason})*"
                )
        else:
            lines.append("- None.")

        lines.extend(
            [
                "",
                "## Run Transparency",
                "",
                f"- Structured JSONL run log: `{self.logger.log_path}`",
                f"- Checkpointed SQLite WAL database: `{self.state.db_path}`",
                "- `main` branch safety: agents never push directly to `main`.",
                "",
            ]
        )

        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text("\n".join(lines), encoding="utf-8")
        self.logger.emit(
            "chronicler",
            "report_written",
            f"Wrote Morning Report to {self.report_path}.",
            details={
                "ready": len(ready),
                "needs_human": len(needs_human),
                "recoveries": recoveries,
                "before_total": before_total,
                "after_total": after_total,
            },
        )
        return self.report_path
