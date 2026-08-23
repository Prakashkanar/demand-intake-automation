"""Snowflake persistence for demand records."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=True)

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def snowflake_configured() -> bool:
    required = (
        "SNOWFLAKE_ACCOUNT",
        "SNOWFLAKE_USER",
        "SNOWFLAKE_WAREHOUSE",
        "SNOWFLAKE_DATABASE",
        "SNOWFLAKE_SCHEMA",
    )
    if not all((os.getenv(k) or "").strip() for k in required):
        return False
    authenticator = (os.getenv("SNOWFLAKE_AUTHENTICATOR") or "snowflake").strip().lower()
    if authenticator in {"externalbrowser", "oauth"}:
        return True
    return bool((os.getenv("SNOWFLAKE_PASSWORD") or "").strip())


def _ident(name: str, label: str) -> str:
    value = (name or "").strip()
    if not _IDENT.match(value):
        raise ValueError(f"Invalid Snowflake {label}: use letters, numbers, and underscore only.")
    return value


def _table_ref() -> str:
    database = _ident(os.getenv("SNOWFLAKE_DATABASE", ""), "database")
    schema = _ident(os.getenv("SNOWFLAKE_SCHEMA", "PUBLIC"), "schema")
    table = _ident(os.getenv("SNOWFLAKE_TABLE", "DEMANDS"), "table")
    return f"{database}.{schema}.{table}"


def _employees_table_ref() -> str:
    database = _ident(os.getenv("SNOWFLAKE_DATABASE", ""), "database")
    schema = _ident(os.getenv("SNOWFLAKE_SCHEMA", "PUBLIC"), "schema")
    table = _ident(os.getenv("SNOWFLAKE_EMPLOYEES_TABLE", "EMPLOYEE"), "employees table")
    return f"{database}.{schema}.{table}"


def _assignments_table_ref() -> str:
    database = _ident(os.getenv("SNOWFLAKE_DATABASE", ""), "database")
    schema = _ident(os.getenv("SNOWFLAKE_SCHEMA", "PUBLIC"), "schema")
    table = _ident(os.getenv("SNOWFLAKE_ASSIGNMENTS_TABLE", "DEMAND_ASSIGNMENTS"), "assignments table")
    return f"{database}.{schema}.{table}"


def _lower_row(rec: dict[str, Any]) -> dict[str, Any]:
    return {str(k).lower(): v for k, v in rec.items()}


def _cell(row: dict[str, Any], *names: str, default: Any = "") -> Any:
    for name in names:
        if name.lower() in row and row[name.lower()] is not None:
            return row[name.lower()]
    return default


def _connect():
    import snowflake.connector
    from snowflake.connector.errors import Error as SnowflakeError

    authenticator = (os.getenv("SNOWFLAKE_AUTHENTICATOR") or "snowflake").strip()
    kwargs: dict[str, Any] = {
        "account": os.getenv("SNOWFLAKE_ACCOUNT", "").strip(),
        "user": os.getenv("SNOWFLAKE_USER", "").strip(),
        "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE", "").strip(),
        "database": os.getenv("SNOWFLAKE_DATABASE", "").strip(),
        "schema": os.getenv("SNOWFLAKE_SCHEMA", "PUBLIC").strip(),
        "login_timeout": 120,
        "client_session_keep_alive": True,
    }
    role = (os.getenv("SNOWFLAKE_ROLE") or "").strip()
    if role:
        kwargs["role"] = role
    if authenticator.lower() == "externalbrowser":
        kwargs["authenticator"] = "externalbrowser"
        kwargs["client_store_temporary_credential"] = True
    else:
        kwargs["password"] = os.getenv("SNOWFLAKE_PASSWORD", "").strip()
        kwargs["authenticator"] = authenticator
    try:
        return snowflake.connector.connect(**kwargs)
    except SnowflakeError as exc:
        if "404" in str(exc) or "250001" in str(exc):
            raise RuntimeError(
                "Snowflake login failed. SNOWFLAKE_ACCOUNT must be the full identifier "
                "(example: KYHHJKU-CX52308), and the warehouse/database must exist."
            ) from exc
        raise


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else None)


def _loads(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def ensure_demands_table() -> None:
    table = _table_ref()
    ddl = f"""
        CREATE TABLE IF NOT EXISTS {table} (
            DEMAND_ID VARCHAR(32) PRIMARY KEY,
            TITLE VARCHAR(500),
            DESCRIPTION VARCHAR(16777216),
            REQUIRED_ROLE VARCHAR(120),
            REQUIRED_SKILLS VARIANT,
            PRIORITY VARCHAR(20),
            STATUS VARCHAR(40),
            CREATED_AT VARCHAR(40),
            UPDATED_AT VARCHAR(40),
            SHORTLIST VARIANT,
            CONFIRMED_EMPLOYEE_IDS VARIANT,
            CONFIRMATION_NOTES VARCHAR(16777216),
            JIRA_KEY VARCHAR(80),
            JIRA_URL VARCHAR(1000),
            ERROR VARCHAR(16777216),
            AUDIT VARIANT
        )
    """
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)


def upsert_demand_row(demand: dict[str, Any]) -> None:
    if not snowflake_configured():
        raise RuntimeError(
            "Snowflake is not configured. Add SNOWFLAKE_* values to the project .env file "
            "and restart Streamlit."
        )
    ensure_demands_table()
    table = _table_ref()
    sql = f"""
        MERGE INTO {table} t
        USING (
            SELECT
                %s AS DEMAND_ID,
                %s AS TITLE,
                %s AS DESCRIPTION,
                %s AS REQUIRED_ROLE,
                PARSE_JSON(%s) AS REQUIRED_SKILLS,
                %s AS PRIORITY,
                %s AS STATUS,
                %s AS CREATED_AT,
                %s AS UPDATED_AT,
                PARSE_JSON(%s) AS SHORTLIST,
                PARSE_JSON(%s) AS CONFIRMED_EMPLOYEE_IDS,
                %s AS CONFIRMATION_NOTES,
                %s AS JIRA_KEY,
                %s AS JIRA_URL,
                %s AS ERROR,
                PARSE_JSON(%s) AS AUDIT
        ) s
        ON t.DEMAND_ID = s.DEMAND_ID
        WHEN MATCHED THEN UPDATE SET
            TITLE = s.TITLE,
            DESCRIPTION = s.DESCRIPTION,
            REQUIRED_ROLE = s.REQUIRED_ROLE,
            REQUIRED_SKILLS = s.REQUIRED_SKILLS,
            PRIORITY = s.PRIORITY,
            STATUS = s.STATUS,
            CREATED_AT = s.CREATED_AT,
            UPDATED_AT = s.UPDATED_AT,
            SHORTLIST = s.SHORTLIST,
            CONFIRMED_EMPLOYEE_IDS = s.CONFIRMED_EMPLOYEE_IDS,
            CONFIRMATION_NOTES = s.CONFIRMATION_NOTES,
            JIRA_KEY = s.JIRA_KEY,
            JIRA_URL = s.JIRA_URL,
            ERROR = s.ERROR,
            AUDIT = s.AUDIT
        WHEN NOT MATCHED THEN INSERT (
            DEMAND_ID, TITLE, DESCRIPTION, REQUIRED_ROLE, REQUIRED_SKILLS,
            PRIORITY, STATUS, CREATED_AT, UPDATED_AT, SHORTLIST,
            CONFIRMED_EMPLOYEE_IDS, CONFIRMATION_NOTES, JIRA_KEY, JIRA_URL,
            ERROR, AUDIT
        ) VALUES (
            s.DEMAND_ID, s.TITLE, s.DESCRIPTION, s.REQUIRED_ROLE, s.REQUIRED_SKILLS,
            s.PRIORITY, s.STATUS, s.CREATED_AT, s.UPDATED_AT, s.SHORTLIST,
            s.CONFIRMED_EMPLOYEE_IDS, s.CONFIRMATION_NOTES, s.JIRA_KEY, s.JIRA_URL,
            s.ERROR, s.AUDIT
        )
    """
    params = (
        demand.get("demand_id"),
        demand.get("title"),
        demand.get("description"),
        demand.get("required_role"),
        _dumps(demand.get("required_skills") or []),
        demand.get("priority"),
        demand.get("status"),
        demand.get("created_at"),
        demand.get("updated_at"),
        _dumps(demand.get("shortlist") or []),
        _dumps(demand.get("confirmed_employee_ids") or []),
        demand.get("confirmation_notes") or "",
        demand.get("jira_key"),
        demand.get("jira_url"),
        demand.get("error"),
        _dumps(demand.get("audit") or []),
    )
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
        conn.commit()


def fetch_demands() -> list[dict[str, Any]]:
    if not snowflake_configured():
        return []
    ensure_demands_table()
    table = _table_ref()
    import snowflake.connector

    rows: list[dict[str, Any]] = []
    with _connect() as conn:
        with conn.cursor(snowflake.connector.DictCursor) as cur:
            cur.execute(
                f"""
                SELECT
                    DEMAND_ID, TITLE, DESCRIPTION, REQUIRED_ROLE, REQUIRED_SKILLS,
                    PRIORITY, STATUS, CREATED_AT, UPDATED_AT, SHORTLIST,
                    CONFIRMED_EMPLOYEE_IDS, CONFIRMATION_NOTES, JIRA_KEY, JIRA_URL,
                    ERROR, AUDIT
                FROM {table}
                ORDER BY UPDATED_AT ASC
                """
            )
            for rec in cur.fetchall() or []:
                rows.append(
                    {
                        "demand_id": rec.get("DEMAND_ID"),
                        "title": rec.get("TITLE") or "",
                        "description": rec.get("DESCRIPTION") or "",
                        "required_role": rec.get("REQUIRED_ROLE") or "",
                        "required_skills": _loads(rec.get("REQUIRED_SKILLS"), []),
                        "priority": rec.get("PRIORITY") or "Medium",
                        "status": rec.get("STATUS") or "draft",
                        "created_at": rec.get("CREATED_AT") or "",
                        "updated_at": rec.get("UPDATED_AT") or "",
                        "shortlist": _loads(rec.get("SHORTLIST"), []),
                        "confirmed_employee_ids": _loads(rec.get("CONFIRMED_EMPLOYEE_IDS"), []),
                        "confirmation_notes": rec.get("CONFIRMATION_NOTES") or "",
                        "jira_key": rec.get("JIRA_KEY"),
                        "jira_url": rec.get("JIRA_URL"),
                        "error": rec.get("ERROR"),
                        "audit": _loads(rec.get("AUDIT"), []),
                    }
                )
    return rows


def fetch_employees() -> list[dict[str, Any]]:
    if not snowflake_configured():
        return []
    table = _employees_table_ref()
    import snowflake.connector

    rows: list[dict[str, Any]] = []
    with _connect() as conn:
        with conn.cursor(snowflake.connector.DictCursor) as cur:
            cur.execute(f"SELECT * FROM {table}")
            for rec in cur.fetchall() or []:
                lower = _lower_row(rec)
                allocation = _cell(lower, "allocation_pct", default=0)
                try:
                    allocation_pct = int(float(allocation))
                except (TypeError, ValueError):
                    allocation_pct = 0
                rows.append(
                    {
                        "employee_id": str(_cell(lower, "employee_id") or ""),
                        "name": str(_cell(lower, "name") or ""),
                        "role": str(_cell(lower, "role") or ""),
                        "skills": str(_cell(lower, "skills") or ""),
                        "allocation_pct": allocation_pct,
                        "availability": str(_cell(lower, "availability") or "available").lower(),
                        "contact": str(_cell(lower, "contact") or ""),
                        "jira_account_id": str(_cell(lower, "jira_account_id") or ""),
                    }
                )
    return [row for row in rows if row["employee_id"]]


def update_employees(rows: list[dict[str, Any]]) -> None:
    if not snowflake_configured():
        return
    table = _employees_table_ref()
    sql = f"""
        UPDATE {table}
        SET ALLOCATION_PCT = %s, AVAILABILITY = %s
        WHERE EMPLOYEE_ID = %s
    """
    quoted_sql = f"""
        UPDATE {table}
        SET "allocation_pct" = %s, "availability" = %s
        WHERE "employee_id" = %s
    """
    with _connect() as conn:
        with conn.cursor() as cur:
            for row in rows:
                params = (
                    int(row.get("allocation_pct") or 0),
                    str(row.get("availability") or "available"),
                    str(row.get("employee_id") or ""),
                )
                try:
                    cur.execute(sql, params)
                except Exception:
                    cur.execute(quoted_sql, params)
        conn.commit()


def ensure_assignments_table() -> None:
    table = _assignments_table_ref()
    ddl = f"""
        CREATE TABLE IF NOT EXISTS {table} (
            DEMAND_ID VARCHAR(32) NOT NULL,
            EMPLOYEE_ID VARCHAR(32) NOT NULL,
            EMPLOYEE_NAME VARCHAR(200),
            EMPLOYEE_ROLE VARCHAR(120),
            DEMAND_TITLE VARCHAR(500),
            NOTES VARCHAR(16777216),
            ASSIGNED_AT VARCHAR(40),
            STATUS VARCHAR(40),
            JIRA_KEY VARCHAR(80),
            PRIMARY KEY (DEMAND_ID, EMPLOYEE_ID)
        )
    """
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)


def replace_demand_assignments(
    *,
    demand_id: str,
    demand_title: str,
    notes: str,
    assigned_at: str,
    assignees: list[dict[str, Any]],
    jira_key: str | None = None,
) -> None:
    if not snowflake_configured():
        raise RuntimeError(
            "Snowflake is not configured. Add SNOWFLAKE_* values to .env and restart Streamlit."
        )
    ensure_assignments_table()
    table = _assignments_table_ref()
    insert_sql = f"""
        INSERT INTO {table} (
            DEMAND_ID, EMPLOYEE_ID, EMPLOYEE_NAME, EMPLOYEE_ROLE,
            DEMAND_TITLE, NOTES, ASSIGNED_AT, STATUS, JIRA_KEY
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM {table} WHERE DEMAND_ID = %s", (demand_id,))
            for person in assignees:
                cur.execute(
                    insert_sql,
                    (
                        demand_id,
                        person.get("employee_id"),
                        person.get("name"),
                        person.get("role"),
                        demand_title,
                        notes or "",
                        assigned_at,
                        "assigned",
                        jira_key,
                    ),
                )
        conn.commit()


def set_assignment_jira_key(demand_id: str, jira_key: str) -> None:
    if not snowflake_configured():
        return
    ensure_assignments_table()
    table = _assignments_table_ref()
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"UPDATE {table} SET JIRA_KEY = %s WHERE DEMAND_ID = %s",
                (jira_key, demand_id),
            )
        conn.commit()


