"""
CivicResolve incident pipeline (LangChain)
──────────────────────────────────────────────────────────────────
Every new report runs through one LangChain chain of four steps:

    classify  →  check duplicates  →  prioritize  →  route

Each step is a Runnable that takes the running state and returns it with its
own results added, so the steps can be tested alone, reordered or replaced
(for example, swapping the trained classifier for a fine-tuned BERT model)
without touching the others.

Duplicate score for a new report i and a stored report j:

    s_ij = a * cos(e_i, e_j) + b * exp(-d_ij / d0) + g * exp(-dt_ij / tau)

where cos is the embedding similarity from the vector database, d is the
distance in metres and dt the time gap in hours. When either report has no
coordinates, the distance term is dropped and the other weights are rescaled.
The report is merged when s_ij reaches settings.DUP_THRESHOLD. Reports more
than settings.DUP_MAX_DISTANCE_M apart are never merged.

Priority score, scaled to 0-100:

    P = w1 * S + w2 * G + w3 * R + w4 * E

S is severity, G is how critical the place is, R grows with the number of
merged reports, and E is the equity term for wards that under-report. Severity
is raised one level (never to Critical) when the report arrives in its
category's peak month in BBMP's history (settings.SEASONAL_RAISE_FACTOR).
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from langchain_core.runnables import Runnable, RunnableLambda

from app import taxonomy
from app.ai import complaint_index
from app.ai.engine import ai_engine
from app.config import settings

logger = logging.getLogger(__name__)

State = Dict[str, Any]

SEVERITIES = ["Low", "Medium", "High", "Critical"]
SEVERITY_VALUE = {"Low": 0.3, "Medium": 0.55, "High": 0.8, "Critical": 1.0}

# Stand-in for geospatial criticality until ward and point-of-interest data is loaded.
CRITICAL_PLACES = {
    1.0: ["school", "hospital", "clinic", "college", "anganwadi"],
    0.6: ["main road", "highway", "junction", "market", "bus stop", "bus stand", "metro", "flyover", "signal"],
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def department_for(category: str) -> Optional[str]:
    """The department that handles a category (BBMP taxonomy)."""
    return taxonomy.department_for(category)


def default_sla_for(category: str) -> int:
    """Response-time target in hours for a category."""
    return taxonomy.sla_hours_for(category)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def duplicate_score(
    similarity: float,
    distance_m: Optional[float],
    hours_apart: float,
) -> float:
    """The combined duplicate score described in the module docstring."""
    a, b, g = settings.DUP_WEIGHT_TEXT, settings.DUP_WEIGHT_DISTANCE, settings.DUP_WEIGHT_TIME
    time_term = math.exp(-max(hours_apart, 0.0) / settings.DUP_TIME_SCALE_HOURS)
    if distance_m is None:
        total = a + g
        return (a * similarity + g * time_term) / total if total else 0.0
    distance_term = math.exp(-max(distance_m, 0.0) / settings.DUP_DISTANCE_SCALE_M)
    total = a + b + g
    return (a * similarity + b * distance_term + g * time_term) / total if total else 0.0


def priority_score(severity: str, criticality: float, report_count: int, equity: float = 0.0) -> int:
    """The priority score described in the module docstring, as an integer from 0 to 100."""
    s = SEVERITY_VALUE.get(severity, SEVERITY_VALUE["Medium"])
    r = min(1.0, math.log1p(max(report_count, 1) - 1) / math.log1p(20))
    p = (
        settings.PRI_WEIGHT_SEVERITY * s
        + settings.PRI_WEIGHT_CRITICALITY * max(0.0, min(1.0, criticality))
        + settings.PRI_WEIGHT_REPORTS * r
        + settings.PRI_WEIGHT_EQUITY * max(0.0, min(1.0, equity))
    )
    total = (
        settings.PRI_WEIGHT_SEVERITY + settings.PRI_WEIGHT_CRITICALITY
        + settings.PRI_WEIGHT_REPORTS + settings.PRI_WEIGHT_EQUITY
    )
    return int(round(100 * p / total)) if total else 0


def place_criticality(text: str) -> float:
    lowered = text.lower()
    for value, words in CRITICAL_PLACES.items():
        if any(w in lowered for w in words):
            return value
    return 0.0


def _report_text(state: State) -> str:
    return complaint_index.report_document(
        state.get("title") or "", state.get("description") or "", state.get("location") or ""
    )


def _trace(state: State, step: str, summary: str) -> List[Dict[str, str]]:
    return [*state.get("steps", []), {"step": step, "summary": summary}]


# ── Step 1: classify ──────────────────────────────────────────────────────────

def classify_step(state: State) -> State:
    """Assign category, subcategory and severity. A choice made by the citizen is kept."""
    text = f"{state.get('title') or ''}. {state.get('description') or ''}".strip(". ")
    predicted = ai_engine.classify_grievance(text)

    chosen = (state.get("category") or "").strip()
    if chosen and department_for(chosen):
        category = taxonomy.category(chosen)["name"]  # also accepts a key or an old name
        agrees = predicted["category"] == chosen
        subcategory = predicted["subcategory"] if agrees else ""
        confidence = predicted["confidence"] if agrees else 0.5
        source = "citizen choice"
    else:
        category = predicted["category"]
        subcategory = predicted["subcategory"]
        confidence = predicted["confidence"]
        agrees = True
        source = "classifier"

    severity = state.get("severity") if state.get("severity") in SEVERITIES else predicted["severity"]
    sla_hours = predicted["sla_hours"] if agrees else default_sla_for(category)

    return {
        **state,
        "category": category,
        "subcategory": subcategory,
        "severity": severity,
        "confidence": confidence,
        "sla_hours": int(sla_hours),
        "location": state.get("location") or predicted.get("location") or "",
        "predicted_category": predicted["category"],
        "steps": _trace(state, "classify", f"{category} ({source}), severity {severity}"),
    }


# ── Step 2: check duplicates ──────────────────────────────────────────────────

NearbyLookup = Callable[[float, float, float, Optional[str], Optional[str]], List[str]]


def duplicate_step(state: State, nearby_lookup: Optional[NearbyLookup] = None) -> State:
    """Look for an open incident that this report repeats.

    Candidates come from two places: the reports whose wording is closest (vector search),
    and, when the report has coordinates and a `nearby_lookup` is given, the open incidents
    of the same category within DUP_MAX_DISTANCE_M of it (a PostGIS radius query). Both
    are then scored the same way.
    """
    text = _report_text(state)
    candidates = complaint_index.search(
        text,
        k=5,
        category=state["category"],
        open_only=True,
        exclude_incident=state.get("exclude_incident"),
    )
    lat, lon = state.get("latitude"), state.get("longitude")
    if nearby_lookup is not None and lat is not None and lon is not None:
        try:
            codes = nearby_lookup(float(lat), float(lon), settings.DUP_MAX_DISTANCE_M,
                                  state["category"], state.get("exclude_incident"))
        except Exception as e:  # a failed spatial query must not stop the report
            logger.warning(f"Nearby incident lookup failed ({type(e).__name__}: {e}).")
            codes = []
        known = {c["incident_code"] for c in candidates}
        extra = [code for code in codes if code not in known]
        if extra:
            candidates += complaint_index.search(
                text, k=len(extra), open_only=True, incident_codes=extra,
            )

    now = time.time()
    scored = []
    for c in candidates:
        distance = None
        if lat is not None and lon is not None and c.get("lat") is not None and c.get("lon") is not None:
            distance = haversine_m(float(lat), float(lon), float(c["lat"]), float(c["lon"]))
        hours = abs(now - float(c.get("created_ts") or now)) / 3600.0
        scored.append({
            "incident_code": c["incident_code"],
            "similarity": c["similarity"],
            "distance_m": None if distance is None else round(distance, 1),
            "hours_apart": round(hours, 1),
            "score": round(duplicate_score(c["similarity"], distance, hours), 4),
            "text": c["text"],
        })
    scored.sort(key=lambda m: m["score"], reverse=True)

    # Like the radius query in the design: a report too far away can never be the same incident.
    in_range = [
        m for m in scored
        if m["distance_m"] is None or m["distance_m"] <= settings.DUP_MAX_DISTANCE_M
    ]
    best = in_range[0] if in_range else None
    is_duplicate = bool(
        best
        and best["score"] >= settings.DUP_THRESHOLD
        and best["similarity"] >= settings.DUP_MIN_TEXT_SIMILARITY
    )

    if is_duplicate:
        summary = f"matches {best['incident_code']} (score {best['score']:.2f})"
    elif best:
        summary = f"no duplicate; closest is {best['incident_code']} (score {best['score']:.2f})"
    else:
        summary = "no similar open reports"

    return {
        **state,
        "is_duplicate": is_duplicate,
        "duplicate_of": best["incident_code"] if is_duplicate else None,
        "duplicate_score": best["score"] if best else 0.0,
        "similar": scored,
        "steps": _trace(state, "check_duplicates", summary),
    }


# ── Step 3: prioritize ────────────────────────────────────────────────────────

RAISE_ONE_LEVEL = {"Low": "Medium", "Medium": "High"}


def seasonal_severity(category: str, severity: str, month: int) -> Tuple[str, str]:
    """Raise severity one level when the category is in its peak season.

    Returns (severity, note); the note says why it was raised, or is empty.
    """
    factor = taxonomy.seasonal_factor(category, month)
    if factor is None or factor < settings.SEASONAL_RAISE_FACTOR or severity not in RAISE_ONE_LEVEL:
        return severity, ""
    raised = RAISE_ONE_LEVEL[severity]
    note = (
        f"severity raised from {severity} to {raised}: {category} complaints are "
        f"{factor:.1f}x as common in {taxonomy.MONTHS[month - 1]} as in an average month"
    )
    return raised, note


def make_prioritize_step(report_count_lookup: Callable[[str], int]) -> Callable[[State], State]:
    def prioritize_step(state: State) -> State:
        """Score the incident from severity, place, number of reports and equity."""
        existing = report_count_lookup(state["duplicate_of"]) if state.get("duplicate_of") else 0
        report_count = existing + 1
        criticality = place_criticality(_report_text(state))
        equity = float(state.get("equity") or 0.0)
        severity, seasonal_note = seasonal_severity(
            state["category"], state["severity"], state.get("month") or datetime.now().month
        )
        score = priority_score(severity, criticality, report_count, equity)
        summary = f"score {score}/100 from {report_count} report(s)"
        return {
            **state,
            "severity": severity,
            "seasonal_note": seasonal_note,
            "report_count": report_count,
            "criticality": criticality,
            "equity": equity,
            "priority_score": score,
            "steps": _trace(state, "prioritize", f"{summary}; {seasonal_note}" if seasonal_note else summary),
        }

    return prioritize_step


# ── Step 4: route ─────────────────────────────────────────────────────────────

def route_step(state: State) -> State:
    """Pick the department that owns this category."""
    department = department_for(state["category"]) or "Roads and Infrastructure"
    return {
        **state,
        "department": department,
        "steps": _trace(state, "route", f"{department} department, SLA {state['sla_hours']}h"),
    }


# ── The chain ─────────────────────────────────────────────────────────────────

def build_pipeline(
    report_count_lookup: Optional[Callable[[str], int]] = None,
    nearby_lookup: Optional[NearbyLookup] = None,
) -> Runnable:
    """Link the four steps into one LangChain chain.

    `report_count_lookup` returns how many reports an incident already has. The
    incident API passes a database lookup. Without it, counts start from zero.
    `nearby_lookup(lat, lon, radius_m, category, exclude_code)` returns the codes of open
    incidents near a point; the incident API passes a PostGIS query.
    """
    lookup = report_count_lookup or (lambda code: 0)
    return (
        RunnableLambda(classify_step).with_config(run_name="classify")
        | RunnableLambda(lambda s: duplicate_step(s, nearby_lookup)).with_config(run_name="check_duplicates")
        | RunnableLambda(make_prioritize_step(lookup)).with_config(run_name="prioritize")
        | RunnableLambda(route_step).with_config(run_name="route")
    ).with_config(run_name="incident_pipeline")


def run_pipeline(
    report: State,
    report_count_lookup: Optional[Callable[[str], int]] = None,
    nearby_lookup: Optional[NearbyLookup] = None,
) -> State:
    """Run one report through the chain and return the final state."""
    return build_pipeline(report_count_lookup, nearby_lookup).invoke(dict(report))
