"""Optional Omega client bridge for syncing run state & memory to Future AGI Omega."""

from __future__ import annotations

import os
from typing import Any


class OmegaBridge:
    """Thin optional wrapper around ``omega-client`` when installed & configured."""

    def __init__(self) -> None:
        self.api_url = os.getenv("OMEGA_API_URL", "").strip()
        self.api_key = os.getenv("OMEGA_API_KEY", "").strip()
        self._enabled = bool(self.api_url)
        self._client: Any = None
        if self._enabled:
            try:
                import omega_client  # type: ignore[import-not-found]

                self._client = omega_client
            except ImportError:
                self._enabled = False

    @property
    def enabled(self) -> bool:
        """Return True when live Omega sync is active."""
        return self._enabled

    def describe_team(self) -> dict[str, Any]:
        """Return the declarative Omega agent topology for logs and reports."""
        return {
            "orchestrator": "omega-nightshift-v1",
            "live_sync": self._enabled,
            "agents": [
                {"name": "scout", "role": "SonarQube Cloud & WCAG accessibility auditor"},
                {"name": "mechanic", "role": "Branch-isolated Tirion fix dispatcher"},
                {"name": "inspector", "role": "Verifier & rollback guardrail"},
                {"name": "chronicler", "role": "JSONL run logger & Morning Report writer"},
            ],
        }
