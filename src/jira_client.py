"""Jira issue create + assign. Isolated so Phase 2 orchestration can call the same functions."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv

load_dotenv()


@dataclass
class JiraResult:
    demo: bool
    key: str
    url: str
    raw: dict[str, Any]


def jira_configured() -> bool:
    return bool(
        os.getenv("JIRA_SERVER")
        and os.getenv("JIRA_EMAIL")
        and os.getenv("JIRA_API_TOKEN")
        and os.getenv("JIRA_PROJECT_KEY")
        and "your-domain" not in (os.getenv("JIRA_SERVER") or "")
    )


def _priority_name(priority: str) -> str:
    mapping = {"Low": "Low", "Medium": "Medium", "High": "High", "Critical": "Highest"}
    return mapping.get(priority, "Medium")


def build_issue_fields(
    *,
    title: str,
    description: str,
    demand_id: str,
    required_role: str,
    required_skills: list[str],
    priority: str,
    assignees: list[dict[str, Any]],
    project_key: str,
    issue_type: str,
) -> dict[str, Any]:
    names = ", ".join(a["name"] for a in assignees) or "unassigned"
    skill_line = ", ".join(required_skills) or "n/a"
    body = (
        f"{description}\n\n"
        f"---\n"
        f"*Demand ID:* {demand_id}\n"
        f"*Required role:* {required_role}\n"
        f"*Required skills:* {skill_line}\n"
        f"*Confirmed team:* {names}\n"
    )
    fields: dict[str, Any] = {
        "project": {"key": project_key},
        "summary": title[:255],
        "description": body,
        "issuetype": {"name": issue_type},
        "labels": ["demand-intake", demand_id.lower().replace(" ", "-")],
    }
    # Priority names vary by Jira site; callers should tolerate missing priority.
    fields["priority"] = {"name": _priority_name(priority)}
    return fields


def create_and_assign_issue(
    *,
    title: str,
    description: str,
    demand_id: str,
    required_role: str,
    required_skills: list[str],
    priority: str,
    assignees: list[dict[str, Any]],
) -> JiraResult:
    project_key = os.getenv("JIRA_PROJECT_KEY", "DEM")
    issue_type = os.getenv("JIRA_ISSUE_TYPE", "Task")
    fields = build_issue_fields(
        title=title,
        description=description,
        demand_id=demand_id,
        required_role=required_role,
        required_skills=required_skills,
        priority=priority,
        assignees=assignees,
        project_key=project_key,
        issue_type=issue_type,
    )

    if not jira_configured():
        key = f"{project_key}-DEMO-{demand_id.split('-')[-1]}"
        return JiraResult(
            demo=True,
            key=key,
            url=f"demo://jira/{key}",
            raw={"mode": "demo", "fields": fields},
        )

    from jira import JIRA

    server = os.getenv("JIRA_SERVER", "").rstrip("/")
    client = JIRA(
        server=server,
        basic_auth=(os.getenv("JIRA_EMAIL"), os.getenv("JIRA_API_TOKEN")),
    )

    try:
        issue = client.create_issue(fields=fields)
    except Exception:
        fields.pop("priority", None)
        issue = client.create_issue(fields=fields)

    primary = assignees[0] if assignees else None
    if primary:
        account = (primary.get("jira_account_id") or "").strip()
        email = (primary.get("contact") or "").strip()
        try:
            if account:
                client.assign_issue(issue, account)
            elif email:
                client.assign_issue(issue, email)
        except Exception:
            # Assignment is best-effort; the issue still exists as a system of record.
            pass

    return JiraResult(
        demo=False,
        key=issue.key,
        url=f"{server}/browse/{issue.key}",
        raw={"key": issue.key},
    )
