"""Availability updates as a byproduct of assignment. Human confirmation stays outside this module."""

from __future__ import annotations

from typing import Any

import pandas as pd

PRIORITY_ALLOCATION_BUMP = {
    "Low": 15,
    "Medium": 25,
    "High": 40,
    "Critical": 50,
}


def availability_from_allocation(allocation_pct: int) -> str:
    if allocation_pct >= 90:
        return "unavailable"
    if allocation_pct >= 70:
        return "limited"
    return "available"


def apply_assignment(
    employees: pd.DataFrame,
    employee_ids: list[str],
    priority: str,
) -> pd.DataFrame:
    """Increase allocation for confirmed assignees and refresh availability labels."""
    df = employees.copy()
    bump = PRIORITY_ALLOCATION_BUMP.get(priority, 25)
    mask = df["employee_id"].isin(employee_ids)
    df.loc[mask, "allocation_pct"] = (
        df.loc[mask, "allocation_pct"].astype(int) + bump
    ).clip(upper=100)
    df.loc[mask, "availability"] = df.loc[mask, "allocation_pct"].map(availability_from_allocation)
    return df


def snapshot_employees(employees: pd.DataFrame, employee_ids: list[str]) -> list[dict[str, Any]]:
    subset = employees[employees["employee_id"].isin(employee_ids)]
    return subset.to_dict(orient="records")
