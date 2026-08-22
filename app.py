"""Streamlit coordinator UI. Business logic lives in src/, not here."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st

from src.jira_client import jira_configured
from src.pipeline import (
    confirm_team,
    create_demand,
    generate_shortlist,
    pipeline_status_counts,
    submit_to_jira,
)
from src.schema import Demand, PRIORITIES, ROLES
from src.storage import load_demands, load_employees, load_ticket_log, parse_skills

st.set_page_config(page_title="Demand Intake & Team Formation", layout="wide")


def _reload_demand(demand_id: str) -> Demand | None:
    for row in load_demands():
        if row.get("demand_id") == demand_id:
            return Demand.from_dict(row)
    return None


def _skill_options() -> list[str]:
    skills: set[str] = set()
    for raw in load_employees()["skills"]:
        skills.update(parse_skills(str(raw)))
    return sorted(skills)


def render_sidebar() -> None:
    st.sidebar.title("Demand Intake")
    st.sidebar.caption("Phase 1 coordinator tool")
    if jira_configured():
        st.sidebar.success("Jira: connected")
    else:
        st.sidebar.warning("Jira: demo mode (no API token). Tickets are simulated.")

    counts = pipeline_status_counts(load_demands())
    st.sidebar.markdown("**Pipeline**")
    st.sidebar.write(
        f"draft {counts.get('draft', 0)} · matched {counts.get('matched', 0)} · "
        f"confirmed/team {counts.get('confirmed', 0) + counts.get('team_formed', 0)} · "
        f"jira {counts.get('jira_created', 0)}"
    )
    st.sidebar.markdown("---")
    st.sidebar.caption("Statuses are stored from day one so later automation can replace a step without a rewrite.")


def page_new_demand() -> None:
    st.header("Capture demand")
    skills = _skill_options()
    with st.form("intake"):
        title = st.text_input("Title", placeholder="Build an executive dashboard")
        description = st.text_area(
            "Description",
            placeholder="What is needed, deadline, stakeholders, constraints…",
            height=140,
        )
        col1, col2 = st.columns(2)
        with col1:
            role = st.selectbox("Required role", ROLES)
            priority = st.selectbox("Priority", PRIORITIES, index=1)
        with col2:
            required_skills = st.multiselect("Required skills", skills)
            extra_skills = st.text_input("Additional skills (semicolon-separated)")
        submitted = st.form_submit_button("Create demand & rank candidates", type="primary")

    if not submitted:
        return
    if not title.strip() or not description.strip():
        st.error("Title and description are required.")
        return

    all_skills = list(required_skills) + parse_skills(extra_skills)
    demand = create_demand(title, description, role, all_skills, priority)
    demand = generate_shortlist(demand)
    st.session_state["active_demand_id"] = demand.demand_id
    st.session_state["nav"] = "Review & assign"
    st.success(f"Created {demand.demand_id} and generated a ranked shortlist.")
    st.rerun()


def page_review() -> None:
    st.header("Review shortlist & confirm")
    demands = load_demands()
    open_demands = [
        d
        for d in demands
        if d.get("status") not in {"jira_created"}
    ]
    if not open_demands:
        st.info("No open demands. Capture one on the Intake tab.")
        return

    labels = {
        d["demand_id"]: f"{d['demand_id']} · {d['title']} · {d['status']}"
        for d in reversed(open_demands)
    }
    default_id = st.session_state.get("active_demand_id")
    ids = list(labels.keys())
    index = ids.index(default_id) if default_id in ids else 0
    selected_id = st.selectbox("Open demand", ids, index=index, format_func=lambda k: labels[k])
    demand = Demand.from_dict(next(d for d in open_demands if d["demand_id"] == selected_id))

    meta1, meta2, meta3, meta4 = st.columns(4)
    meta1.metric("Status", demand.status)
    meta2.metric("Role", demand.required_role)
    meta3.metric("Priority", demand.priority)
    meta4.metric("Jira", demand.jira_key or "—")
    st.markdown(demand.description)
    if demand.required_skills:
        st.caption("Skills: " + ", ".join(demand.required_skills))

    if not demand.shortlist:
        if st.button("Generate shortlist"):
            generate_shortlist(demand)
            st.rerun()
        return

    short_df = pd.DataFrame(demand.shortlist)
    display_cols = [
        "employee_id",
        "name",
        "role",
        "score",
        "availability",
        "allocation_pct",
        "matched_skills",
        "missing_skills",
        "rationale",
    ]
    st.subheader("Ranked candidates")
    st.caption("Matching is ranked, not auto-assigned. Confirm availability in person or by chat, then select below.")
    st.dataframe(short_df[display_cols], use_container_width=True, hide_index=True)

    options = [f"{row['employee_id']} — {row['name']}" for row in demand.shortlist]
    preselect = [o for o in options if o.split(" — ")[0] in demand.confirmed_employee_ids]
    chosen = st.multiselect("Confirm assigned employee(s)", options, default=preselect)
    notes = st.text_area(
        "Availability confirmation notes (system of record)",
        value=demand.confirmation_notes,
        placeholder="Called Priya 23 Aug — available from Monday. Arjun declined (sprint crunch).",
    )
    ids_chosen = [c.split(" — ")[0] for c in chosen]

    c1, c2 = st.columns(2)
    with c1:
        if st.button("Save confirmation", disabled=not ids_chosen):
            try:
                confirm_team(demand, ids_chosen, notes)
                st.success("Team confirmed.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    with c2:
        ready = demand.status in {"confirmed", "team_formed"} and bool(demand.confirmed_employee_ids)
        if st.button("Create Jira issue & update availability", type="primary", disabled=not ready):
            try:
                fresh = _reload_demand(demand.demand_id) or demand
                result = submit_to_jira(fresh)
                st.success(f"Issue {result.jira_key} recorded. Employee allocation updated.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    if demand.audit:
        with st.expander("Audit trail"):
            st.dataframe(pd.DataFrame(demand.audit), use_container_width=True, hide_index=True)


def page_employees() -> None:
    st.header("Employee capacity")
    df = load_employees()
    st.caption("Updated after each Jira assignment (allocation bump by priority).")
    st.dataframe(df, use_container_width=True, hide_index=True)
    avail = df["availability"].value_counts()
    cols = st.columns(3)
    cols[0].metric("Available", int(avail.get("available", 0)))
    cols[1].metric("Limited", int(avail.get("limited", 0)))
    cols[2].metric("Unavailable", int(avail.get("unavailable", 0)))


def page_log() -> None:
    st.header("Ticket log")
    rows = load_ticket_log()
    if not rows:
        st.info("No tickets yet. Confirmed submissions appear here.")
        return
    st.dataframe(pd.DataFrame(rows).iloc[::-1], use_container_width=True, hide_index=True)


if "nav" not in st.session_state:
    st.session_state.nav = "Intake"

render_sidebar()
nav = st.sidebar.radio(
    "Go to",
    ["Intake", "Review & assign", "Employees", "Ticket log"],
    key="nav",
)
if nav == "Intake":
    page_new_demand()
elif nav == "Review & assign":
    page_review()
elif nav == "Employees":
    page_employees()
else:
    page_log()
