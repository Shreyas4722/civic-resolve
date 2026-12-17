"""
The complaint categories and departments the app uses: BBMP's 40 complaint types and
11 departments, read from app/data/bbmp/taxonomy.json (built by
scripts/build_bbmp_data.py from the training data pack).

The frontend keeps an identical copy at CivicResolve/src/data/taxonomy.json; a test
checks that the two match.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent / "data" / "bbmp"
TAXONOMY_PATH = DATA_DIR / "taxonomy.json"

# The base priority in the data (low/medium/high) as the app's severity levels.
# "Critical" is never a base priority; the classifier raises a report to it when the
# text describes an immediate danger (see app/ai/classifier.py).
SEVERITY_FOR_PRIORITY = {"low": "Low", "medium": "Medium", "high": "High"}

# The six categories the app used before the BBMP list, and what each became. Incidents
# stored under an old name are renamed at startup.
LEGACY_CATEGORIES = {
    "Road Damage": "Pothole",
    "Waste": "Garbage dump",
    "Streetlight": "Streetlight not working",
    "Water": "Water leakage on road",
    "Drainage": "Roadside drain blocked",
    "Flooding": "Water stagnation",
}
LEGACY_DEPARTMENTS = {"Roads", "Solid Waste", "Electricity", "Water Supply", "Storm Drains"}


@lru_cache(maxsize=1)
def _data() -> Dict[str, Any]:
    return json.loads(TAXONOMY_PATH.read_text(encoding="utf-8"))


def categories() -> List[Dict[str, Any]]:
    """All categories: key, name, department, priority, sla_hours, bbmp_subcategories,
    bbmp_grievances, seasonality_pct."""
    return _data()["categories"]


def departments() -> List[Dict[str, Any]]:
    """All departments: name, code, color, description."""
    return _data()["departments"]


@lru_cache(maxsize=1)
def _by_name() -> Dict[str, Dict[str, Any]]:
    return {c["name"]: c for c in categories()}


@lru_cache(maxsize=1)
def _by_key() -> Dict[str, Dict[str, Any]]:
    return {c["key"]: c for c in categories()}


def category(name_or_key: str) -> Optional[Dict[str, Any]]:
    """Look a category up by its display name ("Pothole") or key ("pothole")."""
    if not name_or_key:
        return None
    name_or_key = LEGACY_CATEGORIES.get(name_or_key, name_or_key)
    return _by_name().get(name_or_key) or _by_key().get(name_or_key)


def department_for(name_or_key: str) -> Optional[str]:
    c = category(name_or_key)
    return c["department"] if c else None


def sla_hours_for(name_or_key: str) -> int:
    c = category(name_or_key)
    return int(c["sla_hours"]) if c else 72


def base_severity(name_or_key: str) -> str:
    c = category(name_or_key)
    return SEVERITY_FOR_PRIORITY.get(c["priority"], "Medium") if c else "Medium"


def engine_categories() -> List[Dict[str, Any]]:
    """The categories in the shape the local assistant engine and knowledge index use."""
    out = []
    for c in categories():
        severity = SEVERITY_FOR_PRIORITY[c["priority"]]
        out.append({
            "id": c["key"],
            "name": c["name"],
            "department": c["department"],
            "default_priority": severity,
            "sla_hours": c["sla_hours"],
            "sla_description": (
                f"Target: within {c['sla_hours']} hours ({c['priority']} priority). "
                f"BBMP received {c['bbmp_grievances']:,} grievances of this type "
                f"({', '.join(c['bbmp_subcategories'])})."
            ),
            "subcategories": [{
                "name": c["name"],
                "severity": severity,
                "sla_hours": c["sla_hours"],
                "keywords": [c["name"].lower(), *(s.lower() for s in c["bbmp_subcategories"])],
            }],
        })
    return out


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def seasonal_factor(name_or_key: str, month: int) -> Optional[float]:
    """How much more often this category is reported in `month` (1-12) than in an average
    month, from BBMP's grievance history: 2.0 means twice the usual share. None when the
    data has no monthly figures for the category (34 of the 40)."""
    c = category(name_or_key)
    pct = c.get("seasonality_pct") if c else None
    if not pct or not 1 <= month <= 12:
        return None
    return pct[month - 1] / (100 / 12)

