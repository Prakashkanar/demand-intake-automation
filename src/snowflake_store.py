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
        "SNOWFLAKE_PASSWORD",
        "SNOWFLAKE_WAREHOUSE",
        "SNOWFLAKE_DATABASE",
        "SNOWFLAKE_SCHEMA",
    )
    return all((os.getenv(k) or "").strip() for k in required)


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


def _connect():
    import snowflake.connector
    from snowflake.connector.errors import Error as SnowflakeError

    kwargs: dict[str, Any] = {
        "account": os.getenv("SNOWFLAKE_ACCOUNT", "").strip(),
        "user": os.getenv("SNOWFLAKE_USER", "").strip(),
        "password": os.getenv("SNOWFLAKE_PASSWORD", "").strip(),
        "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE", "").strip(),
        "database": os.getenv("SNOWFLAKE_DATABASE", "").strip(),
        "schema": os.getenv("SNOWFLAKE_SCHEMA", "PUBLIC").strip(),
        "login_timeout": 30,
    }
    role = (os.getenv("SNOWFLAKE_ROLE") or "").strip()
    if role:
        kwargs["role"] = role
    try:
        return snowflake.connector.connect(**kwargs)
    except SnowflakeError as exc:
        if "404" in str(exc) or "250001" in str(exc):
            raise RuntimeError(
                "Snowflake login failed. SNOWFLAKE_ACCOUNT must be the full account "
                "identifier from Snowsight (bottom-left → Copy account identifier), "
                "for example ORGNAME-ACCOUNTNAME — not only CX52308."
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
