"""A11y Night Auditor: autonomous overnight accessibility & quality crew."""

from .models import Finding, RiskLevel, TaskRecord, TaskStatus
from .state import StateStore

__all__ = ["Finding", "RiskLevel", "StateStore", "TaskRecord", "TaskStatus"]
__version__ = "0.1.0"
