from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
EMPLOYEES_PATH = DATA_DIR / "employees.csv"
DEMANDS_PATH = DATA_DIR / "demands.json"
TICKET_LOG_PATH = DATA_DIR / "ticket_log.json"

EMPLOYEE_COLUMNS = [
    "employee_id",
    "name",
    "role",
    "skills",
    "allocation_pct",
    "availability",
    "contact",
    "jira_account_id",
]


def _ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_employees(path: Path | None = None) -> pd.DataFrame:
    from src.snowflake_store import fetch_employees, snowflake_configured

    if snowflake_configured():
        records = fetch_employees()
        if not records:
            raise RuntimeError(
                "Snowflake is connected but the employee table is empty. "
                "Check DEMAND_INTAKE.PUBLIC.EMPLOYEE, then restart the app."
            )
        df = pd.DataFrame(records)
    else:
        csv_path = path or EMPLOYEES_PATH
        df = pd.read_csv(csv_path, dtype=str).fillna("")
    df["allocation_pct"] = pd.to_numeric(df["allocation_pct"], errors="coerce").fillna(0).astype(int)
    df["skills"] = df["skills"].astype(str)
    for col in EMPLOYEE_COLUMNS:
        if col not in df.columns:
            df[col] = "" if col != "allocation_pct" else 0
    return df[EMPLOYEE_COLUMNS]


def save_employees(df: pd.DataFrame, path: Path | None = None) -> None:
    from src.snowflake_store import snowflake_configured, update_employees

    csv_path = path or EMPLOYEES_PATH
    out = df.copy()
    out["allocation_pct"] = out["allocation_pct"].astype(int)
    out.to_csv(csv_path, index=False)
    if snowflake_configured():
        update_employees(out.to_dict(orient="records"))


def parse_skills(raw: str) -> list[str]:
    if not raw:
        return []
    parts = [p.strip() for p in str(raw).replace("|", ";").replace(",", ";").split(";")]
    return [p for p in parts if p]


def load_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def save_json_list(path: Path, rows: list[dict[str, Any]]) -> None:
    _ensure_data_dir()
    with path.open("w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)


def load_demands() -> list[dict[str, Any]]:
    from src.snowflake_store import fetch_demands, snowflake_configured

    if snowflake_configured():
        return fetch_demands()
    return load_json_list(DEMANDS_PATH)


def save_demands(rows: list[dict[str, Any]]) -> None:
    save_json_list(DEMANDS_PATH, rows)


def upsert_demand(demand: dict[str, Any]) -> None:
    from src.snowflake_store import snowflake_configured, upsert_demand_row

    local_rows = load_json_list(DEMANDS_PATH)
    found = False
    for i, row in enumerate(local_rows):
        if row.get("demand_id") == demand["demand_id"]:
            local_rows[i] = demand
            found = True
            break
    if not found:
        local_rows.append(demand)
    save_demands(local_rows)
    upsert_demand_row(demand)


def load_ticket_log() -> list[dict[str, Any]]:
    return load_json_list(TICKET_LOG_PATH)


def append_ticket_log(entry: dict[str, Any]) -> None:
    rows = load_ticket_log()
    rows.append(entry)
    save_json_list(TICKET_LOG_PATH, rows)

