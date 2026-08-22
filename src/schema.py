"""Shared schemas for Phase 1 that map onto future Snowflake tables."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class DemandStatus(str, Enum):
    DRAFT = "draft"
    CLASSIFIED = "classified"  # reserved for Phase 2 NLP slot filling
    MATCHED = "matched"
    CONFIRMED = "confirmed"
    TEAM_FORMED = "team_formed"
    JIRA_CREATED = "jira_created"
    FAILED = "failed"


PRIORITIES = ("Low", "Medium", "High", "Critical")

ROLES = (
    "Data Analyst",
    "Data Engineer",
    "ML Engineer",
    "AI Engineer",
    "Backend Developer",
    "Frontend Developer",
    "Full Stack Developer",
    "QA Engineer",
    "DevOps Engineer",
    "Business Analyst",
    "Project Coordinator",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Demand:
    demand_id: str
    title: str
    description: str
    required_role: str
    required_skills: list[str]
    priority: str
    status: str = DemandStatus.DRAFT.value
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)
    shortlist: list[dict[str, Any]] = field(default_factory=list)
    confirmed_employee_ids: list[str] = field(default_factory=list)
    confirmation_notes: str = ""
    jira_key: str | None = None
    jira_url: str | None = None
    error: str | None = None
    audit: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Demand":
        known = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**known)

    def log(self, event: str, detail: str = "") -> None:
        self.audit.append(
            {
                "at": utc_now_iso(),
                "event": event,
                "detail": detail,
                "status": self.status,
            }
        )
        self.updated_at = utc_now_iso()
