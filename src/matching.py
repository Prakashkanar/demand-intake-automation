"""Rule-based candidate ranking. Phase 2 can swap the data source without changing this API."""

from __future__ import annotations

from typing import Any

import pandas as pd

from src.storage import parse_skills

AVAILABILITY_RANK = {"available": 0, "limited": 1, "unavailable": 2}


def normalize_skill(skill: str) -> str:
    return " ".join(skill.lower().split())


def skill_overlap(required: list[str], employee_skills: list[str]) -> tuple[int, list[str], list[str]]:
    emp_map = {normalize_skill(s): s for s in employee_skills}
    matched: list[str] = []
    missing: list[str] = []
    for req in required:
        key = normalize_skill(req)
        if key in emp_map:
            matched.append(emp_map[key])
        else:
            matched_alias = False
            for emp_key, emp_label in emp_map.items():
                if key in emp_key or emp_key in key:
                    matched.append(emp_label)
                    matched_alias = True
                    break
            if not matched_alias:
                missing.append(req)
    return len(matched), matched, missing


def rank_candidates(
    employees: pd.DataFrame,
    required_role: str,
    required_skills: list[str],
    *,
    include_unavailable: bool = False,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Return a ranked shortlist. Never auto-assigns."""
    rows: list[dict[str, Any]] = []
    required = [s.strip() for s in required_skills if s and s.strip()]
    role_key = required_role.strip().lower()

    for rec in employees.to_dict(orient="records"):
        availability = str(rec.get("availability") or "available").lower()
        if not include_unavailable and availability == "unavailable":
            continue

        emp_skills = parse_skills(str(rec.get("skills") or ""))
        overlap_n, matched, missing = skill_overlap(required, emp_skills)
        role_match = str(rec.get("role") or "").strip().lower() == role_key
        allocation = int(rec.get("allocation_pct") or 0)
        remaining = max(0, 100 - allocation)

        skill_score = (overlap_n / len(required)) if required else 0.5
        role_score = 1.0 if role_match else 0.25
        capacity_score = remaining / 100
        avail_penalty = {0: 1.0, 1: 0.7, 2: 0.15}[AVAILABILITY_RANK.get(availability, 1)]
        score = round(
            (0.45 * role_score + 0.35 * skill_score + 0.20 * capacity_score) * avail_penalty,
            4,
        )

        rows.append(
            {
                "employee_id": rec["employee_id"],
                "name": rec["name"],
                "role": rec["role"],
                "skills": emp_skills,
                "allocation_pct": allocation,
                "remaining_capacity_pct": remaining,
                "availability": availability,
                "contact": rec.get("contact", ""),
                "role_match": role_match,
                "matched_skills": matched,
                "missing_skills": missing,
                "score": score,
                "rationale": _rationale(role_match, matched, missing, remaining, availability),
            }
        )

    rows.sort(
        key=lambda r: (
            -r["score"],
            AVAILABILITY_RANK.get(r["availability"], 9),
            r["allocation_pct"],
            r["name"],
        )
    )
    return rows[:limit]


def _rationale(
    role_match: bool,
    matched: list[str],
    missing: list[str],
    remaining: int,
    availability: str,
) -> str:
    bits = []
    bits.append("role match" if role_match else "adjacent role")
    if matched:
        bits.append(f"skills: {', '.join(matched)}")
    if missing:
        bits.append(f"gaps: {', '.join(missing)}")
    bits.append(f"{remaining}% capacity")
    bits.append(availability)
    return "; ".join(bits)
