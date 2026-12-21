"""Tirion coding-agent adapter with safe deterministic local fallback."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .models import TaskRecord


@dataclass(frozen=True)
class FixResult:
    """Outcome returned by the Mechanic agent after attempting a patch."""

    applied: bool
    engine: str
    summary: str


class TirionAdapter:
    """Dispatches accessibility fixes to Tirion CLI or a deterministic local patcher."""

    def __init__(self, command: str | None = None, timeout: int = 180) -> None:
        self.command = command or os.getenv("TIRION_CMD", "tirion").strip() or "tirion"
        self.timeout = timeout

    def is_cli_available(self) -> bool:
        """Return True if the configured Tirion CLI binary is installed on PATH."""
        return shutil.which(self.command) is not None

    def apply_fix(self, repo_root: Path, task: TaskRecord) -> FixResult:
        """Try Tirion CLI first when present, otherwise apply safe rule-based fixes."""
        target = repo_root / task.file_path
        if not target.exists():
            return FixResult(False, "none", f"Target file not found: {task.file_path}")

        if self.is_cli_available():
            prompt = (
                f"Fix accessibility issue {task.rule_id} ({task.wcag_ref}) in "
                f"{task.file_path} line {task.line}. Problem: {task.message} "
                f"Guidance: {task.suggestion} Keep the change minimal and preserve layout."
            )
            try:
                completed = subprocess.run(
                    [self.command, "--prompt", prompt, "--file", str(target)],
                    cwd=str(repo_root),
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                    check=False,
                )
                if completed.returncode == 0:
                    return FixResult(True, "tirion-cli", f"Patched via {self.command}.")
            except (OSError, subprocess.TimeoutExpired):
                pass

        return self._apply_deterministic_fix(target, task)

    def _apply_deterministic_fix(self, target: Path, task: TaskRecord) -> FixResult:
        """Apply conservative, verifiable HTML fixes for known WCAG rules."""
        original = target.read_text(encoding="utf-8", errors="replace")
        updated = original
        rule = task.rule_id

        if rule == "A11Y_HTML_LANG":
            updated = re.sub(
                r"<html(?![^>]*\blang=)",
                '<html lang="en"',
                original,
                count=1,
                flags=re.IGNORECASE,
            )
        elif rule == "A11Y_MISSING_TITLE":
            if "</head>" in original.lower():
                updated = re.sub(
                    r"</head>",
                    "  <title>Application Page</title>\n</head>",
                    original,
                    count=1,
                    flags=re.IGNORECASE,
                )
        elif rule == "A11Y_POSITIVE_TABINDEX":
            updated = re.sub(
                r'tabindex\s*=\s*["\'][1-9]\d*["\']',
                'tabindex="0"',
                original,
                count=1,
                flags=re.IGNORECASE,
            )
        elif rule == "A11Y_EMPTY_BUTTON":
            updated = re.sub(
                r"<button(?![^>]*\baria-label=)([^>]*)>\s*</button>",
                r'<button\1 aria-label="Action button"></button>',
                original,
                count=1,
                flags=re.IGNORECASE,
            )
        elif rule == "A11Y_EMPTY_LINK":
            updated = re.sub(
                r"<a(?![^>]*\baria-label=)([^>]*)>\s*</a>",
                r'<a\1 aria-label="Open link"></a>',
                original,
                count=1,
                flags=re.IGNORECASE,
            )
        elif rule == "A11Y_UNLABELED_CONTROL":
            updated = _add_aria_label_at_line(original, task.line)
        elif rule == "A11Y_SKIPPED_HEADING":
            updated = _normalize_heading_at_line(original, task.line)

        if updated == original:
            return FixResult(
                False,
                "deterministic-fallback",
                f"No safe automatic patch matched {rule} at line {task.line}.",
            )
        target.write_text(updated, encoding="utf-8")
        return FixResult(
            True,
            "deterministic-fallback",
            f"Applied minimal safe fix for {rule}.",
        )


def _add_aria_label_at_line(content: str, line_number: int) -> str:
    lines = content.splitlines(keepends=True)
    idx = max(0, min(line_number - 1, len(lines) - 1))
    line = lines[idx]
    match = re.search(r'placeholder\s*=\s*["\']([^"\']+)["\']', line, flags=re.IGNORECASE)
    label = match.group(1).strip() if match else "Form field"
    patched = re.sub(
        r"<(input|select|textarea)(?![^>]*\baria-label=)",
        rf'<\1 aria-label="{label}"',
        line,
        count=1,
        flags=re.IGNORECASE,
    )
    lines[idx] = patched
    return "".join(lines)


def _normalize_heading_at_line(content: str, line_number: int) -> str:
    lines = content.splitlines(keepends=True)
    idx = max(0, min(line_number - 1, len(lines) - 1))
    line = lines[idx]
    match = re.search(r"<h([2-6])\b", line, flags=re.IGNORECASE)
    if not match:
        return content
    current = int(match.group(1))
    replacement = max(2, current - 1)
    patched = re.sub(
        rf"<h{current}\b",
        f"<h{replacement}",
        line,
        count=1,
        flags=re.IGNORECASE,
    )
    patched = re.sub(
        rf"</h{current}>",
        f"</h{replacement}>",
        patched,
        count=1,
        flags=re.IGNORECASE,
    )
    lines[idx] = patched
    return "".join(lines)
