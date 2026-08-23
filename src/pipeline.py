"""Coordinator-facing pipeline: match → confirm → Jira → availability write-back."""

from __future__ import annotations

import uuid
from typing import Any

from src.availability import apply_assignment, snapshot_employees
from src.jira_client import create_and_assign_issue
from src.matching import rank_candidates
from src.schema import Demand, DemandStatus, utc_now_iso
from src.storage import (
    append_ticket_log,
    load_employees,
    parse_skills,
    save_employees,
    upsert_demand,
)


def new_demand_id() -> str:
    return "DEM-" + uuid.uuid4().hex[:8].upper()


def create_demand(
    title: str,
    description: str,
    required_role: str,
    required_skills: list[str] | str,
    priority: str,
) -> Demand:
    skills = required_skills if isinstance(required_skills, list) else parse_skills(required_skills)
    demand = Demand(
        demand_id=new_demand_id(),
        title=title.strip(),
        description=description.strip(),
        required_role=required_role,
        required_skills=skills,
        priority=priority,
        status=DemandStatus.DRAFT.value,
    )
    demand.log("created", "Demand captured in intake form")
    upsert_demand(demand.to_dict())
    return demand


def generate_shortlist(
    demand: Demand,
    *,
    include_unavailable: bool = False,
    limit: int = 8,
) -> Demand:
    employees = load_employees()
    shortlist = rank_candidates(
        employees,
        demand.required_role,
        demand.required_skills,
        include_unavailable=include_unavailable,
        limit=limit,
    )
    demand.shortlist = shortlist
    demand.status = DemandStatus.MATCHED.value
    demand.log("matched", f"{len(shortlist)} candidates ranked")
    upsert_demand(demand.to_dict())
    return demand


def confirm_team(demand: Demand, employee_ids: list[str], notes: str = "") -> Demand:
    if not employee_ids:
        raise ValueError("Select at least one employee before confirming.")
    valid = {row["employee_id"] for row in demand.shortlist}
    unknown = [eid for eid in employee_ids if eid not in valid]
    if unknown:
        raise ValueError(f"Employees not on shortlist: {', '.join(unknown)}")
    demand.confirmed_employee_ids = employee_ids
    demand.confirmation_notes = notes.strip()
    demand.status = DemandStatus.CONFIRMED.value
    demand.log(
        "confirmed",
        f"Coordinator confirmed {', '.join(employee_ids)}. {notes.strip()}".strip(),
    )
    if len(employee_ids) > 0:
        demand.status = DemandStatus.TEAM_FORMED.value
        demand.log("team_formed", f"{len(employee_ids)} assignee(s)")
    upsert_demand(demand.to_dict())
    employees = load_employees()
    assignees = snapshot_employees(employees, employee_ids)
    from src.snowflake_store import replace_demand_assignments

    replace_demand_assignments(
        demand_id=demand.demand_id,
        demand_title=demand.title,
        notes=demand.confirmation_notes,
        assigned_at=utc_now_iso(),
        assignees=assignees,
        jira_key=demand.jira_key,
    )
    return demand


def submit_to_jira(demand: Demand) -> Demand:
    if demand.status not in {DemandStatus.CONFIRMED.value, DemandStatus.TEAM_FORMED.value}:
        raise ValueError("Confirm the team before creating a Jira issue.")
    if demand.jira_key:
        raise ValueError(f"Jira issue already exists: {demand.jira_key}")

    employees = load_employees()
    assignees = snapshot_employees(employees, demand.confirmed_employee_ids)
    if not assignees:
        raise ValueError("Confirmed employees were not found in the employee file.")

    try:
        result = create_and_assign_issue(
            title=demand.title,
            description=demand.description,
            demand_id=demand.demand_id,
            required_role=demand.required_role,
            required_skills=demand.required_skills,
            priority=demand.priority,
            assignees=assignees,
        )
    except Exception as exc:
        demand.status = DemandStatus.FAILED.value
        demand.error = str(exc)
        demand.log("jira_failed", str(exc))
        upsert_demand(demand.to_dict())
        raise

    updated = apply_assignment(employees, demand.confirmed_employee_ids, demand.priority)
    save_employees(updated)

    demand.jira_key = result.key
    demand.jira_url = result.url
    demand.status = DemandStatus.JIRA_CREATED.value
    demand.error = None
    mode = "demo" if result.demo else "jira"
    demand.log("jira_created", f"{result.key} ({mode})")
    upsert_demand(demand.to_dict())

    from src.snowflake_store import set_assignment_jira_key

    set_assignment_jira_key(demand.demand_id, result.key)

    append_ticket_log(
        {
            "at": utc_now_iso(),
            "demand_id": demand.demand_id,
            "title": demand.title,
            "jira_key": result.key,
            "jira_url": result.url,
            "demo": result.demo,
            "assignees": [a["name"] for a in assignees],
            "priority": demand.priority,
        }
    )
    return demand


def pipeline_status_counts(demands: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {s.value: 0 for s in DemandStatus}
    for row in demands:
        status = row.get("status", DemandStatus.DRAFT.value)
        counts[status] = counts.get(status, 0) + 1
    return counts
