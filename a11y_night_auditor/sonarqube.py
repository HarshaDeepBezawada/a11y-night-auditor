"""SonarQube Cloud REST API client for reading issues and Quality Gate status."""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .auditor import make_fingerprint
from .models import Finding, RiskLevel


_HIGH_RISK_RULE_HINTS = ("security", "crypto", "auth", "injection", "xss")
_SEVERITY_MAP = {
    "BLOCKER": "CRITICAL",
    "CRITICAL": "CRITICAL",
    "MAJOR": "HIGH",
    "MINOR": "MEDIUM",
    "INFO": "LOW",
}


@dataclass(frozen=True)
class SonarConfig:
    """Connection settings loaded from environment variables."""

    token: str
    project_key: str
    organization: str = ""
    host_url: str = "https://sonarcloud.io"

    @classmethod
    def from_env(cls) -> SonarConfig | None:
        token = os.getenv("SONAR_TOKEN", "").strip()
        project_key = os.getenv("SONAR_PROJECT_KEY", "").strip()
        if not token or not project_key:
            return None
        return cls(
            token=token,
            project_key=project_key,
            organization=os.getenv("SONAR_ORGANIZATION", "").strip(),
            host_url=os.getenv("SONAR_HOST_URL", "https://sonarcloud.io").rstrip("/"),
        )


class SonarQubeClient:
    """Minimal stdlib client for SonarQube Cloud read endpoints."""

    def __init__(self, config: SonarConfig, timeout: float = 20.0) -> None:
        self.config = config
        self.timeout = timeout

    def fetch_quality_gate_status(self) -> str:
        """Return ``OK``, ``ERROR``, ``WARN``, or ``UNKNOWN``."""
        params = urllib.parse.urlencode({"projectKey": self.config.project_key})
        payload = self._get_json(f"/api/qualitygates/project_status?{params}")
        if not payload:
            return "UNKNOWN"
        status = payload.get("projectStatus", {}).get("status")
        return str(status) if status else "UNKNOWN"

    def fetch_open_issues(self, max_items: int = 50) -> list[Finding]:
        """Fetch unresolved issues from SonarQube Cloud and normalize them."""
        params = urllib.parse.urlencode(
            {
                "componentKeys": self.config.project_key,
                "resolved": "false",
                "ps": str(min(max_items, 100)),
            }
        )
        payload = self._get_json(f"/api/issues/search?{params}")
        if not payload:
            return []
        findings: list[Finding] = []
        for issue in payload.get("issues", []):
            rule_id = str(issue.get("rule", "SONAR_UNKNOWN"))
            component = str(issue.get("component", ""))
            rel_path = component.split(":", 1)[1] if ":" in component else component
            line = int(issue.get("line") or 1)
            raw_sev = str(issue.get("severity", "MAJOR")).upper()
            severity = _SEVERITY_MAP.get(raw_sev, "MEDIUM")
            message = str(issue.get("message", "SonarQube issue reported."))
            is_high_risk = any(
                hint in rule_id.lower() or hint in message.lower()
                for hint in _HIGH_RISK_RULE_HINTS
            )
            findings.append(
                Finding(
                    fingerprint=make_fingerprint("sonarqube", rule_id, rel_path, line),
                    rule_id=rule_id,
                    source="sonarqube",
                    file_path=rel_path,
                    line=line,
                    severity=severity,
                    risk=RiskLevel.HIGH if is_high_risk else RiskLevel.LOW,
                    message=message,
                    suggestion=f"Resolve SonarQube rule {rule_id} with a minimal change.",
                    auto_fixable=not is_high_risk,
                    wcag_ref="SonarQube Web/Quality Rule",
                )
            )
        return findings

    def _get_json(self, path: str) -> dict[str, object] | None:
        url = f"{self.config.host_url}{path}"
        auth_bytes = f"{self.config.token}:".encode("utf-8")
        encoded = base64.b64encode(auth_bytes).decode("ascii")
        request = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Basic {encoded}",
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                data = json.loads(raw)
                return data if isinstance(data, dict) else None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return None
