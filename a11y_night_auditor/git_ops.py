"""Safe git helpers that keep ``main`` untouched during overnight runs."""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitOps:
    """Isolates every automated fix on a dedicated ``nightshift/<task-id>`` branch."""

    def __init__(self, repo_root: Path) -> None:
        self.repo_root = repo_root

    def is_repo(self) -> bool:
        """Return True if ``repo_root`` is inside a git working tree."""
        return (self.repo_root / ".git").exists()

    def current_branch(self) -> str:
        """Return the current branch name or ``detached``."""
        if not self.is_repo():
            return "no-git"
        res = self._run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        return res.stdout.strip() if res.returncode == 0 else "unknown"

    def ensure_branch(self, branch_name: str) -> bool:
        """Create or switch to an isolated fix branch without touching ``main``."""
        if not self.is_repo():
            return True
        exists = self._run(["git", "show-ref", "--verify", f"refs/heads/{branch_name}"])
        cmd = (
            ["git", "checkout", branch_name]
            if exists.returncode == 0
            else ["git", "checkout", "-b", branch_name]
        )
        return self._run(cmd).returncode == 0

    def commit_file(self, rel_path: str, message: str) -> bool:
        """Stage and commit a single verified file on the active branch."""
        if not self.is_repo():
            return True
        if self._run(["git", "add", rel_path]).returncode != 0:
            return False
        return self._run(["git", "commit", "-m", message]).returncode == 0

    def restore_file(self, rel_path: str) -> None:
        """Revert an unverified change cleanly."""
        if not self.is_repo():
            return
        self._run(["git", "checkout", "--", rel_path])

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args,
            cwd=str(self.repo_root),
            capture_output=True,
            text=True,
            check=False,
        )
