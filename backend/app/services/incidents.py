"""
Incident service
──────────────────────────────────────────────────────────────────
Saves reports, merges duplicates and keeps the SQL database and the vector
database in step. The SQL tables are the source of truth. The `complaints`
vector collection is an index over them and can always be rebuilt with
sync_vector_index().
"""

from __future__ import annotations

import logging
import zlib
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.ai import complaint_index
from app.ai.pipeline import priority_score, place_criticality, run_pipeline
from app import taxonomy
from app.config import settings
from app.services import bbmp_seed, geo, wards
from app.models.incident import Incident, IncidentReport
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)

CODE_OFFSET = 1041  # the first incident is INC-1042, matching the original demo data

# The demo incidents the frontend used to keep in memory.
# code, title, category, location, map_x, map_y, severity, status, officer, date, score, confidence
DEMO_INCIDENTS = [
    ("Large pothole on Main Road", "Pothole", "BTM Layout, Bengaluru", 34, 22, "High", "In Progress", "Rahul Verma", "2026-09-22", 82, 94),
    ("Garbage accumulation near market", "Garbage dump", "Koramangala 5th Block", 58, 30, "Medium", "Assigned", "Priya Nair", "2026-09-21", 55, 91),
    ("Broken streetlight on 80 Feet Road", "Streetlight not working", "Indiranagar", 70, 14, "Medium", "Pending", "", "2026-09-23", 48, 88),
    ("Water leakage from main pipeline", "Water leakage on road", "HSR Layout Sector 2", 46, 44, "High", "Assigned", "Imran Sheikh", "2026-09-20", 76, 93),
    ("Blocked drainage outside apartment", "Roadside drain blocked", "Electronic City Phase 1", 80, 50, "High", "Resolved", "Anita Rao", "2026-09-15", 71, 90),
    ("Waterlogging on service road", "Water stagnation", "Silk Board Junction", 52, 52, "Critical", "In Progress", "Rahul Verma", "2026-09-23", 94, 96),
    ("Road surface cracked near school", "Pothole", "Jayanagar 4th Block", 22, 40, "Low", "Pending", "", "2026-09-24", 30, 85),
    ("Overflowing bins at bus stop", "Garbage dump", "Whitefield Main Road", 90, 20, "Medium", "Closed", "Priya Nair", "2026-09-10", 50, 89),
]
# Approximate centre of each demo locality, so the demo incidents appear on the map.
DEMO_COORDINATES = {
    "BTM Layout, Bengaluru": (12.9166, 77.6101),
    "Koramangala 5th Block": (12.9352, 77.6245),
    "Indiranagar": (12.9719, 77.6412),
    "HSR Layout Sector 2": (12.9116, 77.6389),
    "Electronic City Phase 1": (12.8452, 77.6602),
    "Silk Board Junction": (12.9177, 77.6238),
    "Jayanagar 4th Block": (12.9250, 77.5830),
    "Whitefield Main Road": (12.9698, 77.7500),
}


def _clock() -> str:
    return datetime.now(timezone.utc).strftime("%d %b, %H:%M UTC")


def _add_history(incident: Incident, message: str) -> None:
    incident.history = [*(incident.history or []), [_clock(), message]]
    flag_modified(incident, "history")


def _map_position(seed: str) -> Tuple[float, float]:
    """A stable spot on the schematic city map for incidents without one."""
    h = zlib.crc32(seed.encode("utf-8"))
    return 10 + (h % 8000) / 100.0, 8 + ((h >> 13) % 4400) / 100.0


# ── Serialising ───────────────────────────────────────────────────────────────

def to_dict(incident: Incident, current_user: Optional[User] = None) -> Dict[str, Any]:
    return {
        "id": incident.code,
        "title": incident.title,
        "description": incident.description,
        "category": incident.category,
        "subcategory": incident.subcategory or "",
        "department": incident.department,
        "severity": incident.severity,
        "status": incident.status,
        "officer": incident.officer or "",
        "officer_id": incident.officer_id,
        "location": incident.location or "",
        "latitude": incident.latitude,
        "longitude": incident.longitude,
        "ward_no": incident.ward_no,
        "ward": incident.ward,
        "zone": incident.zone,
        "map_x": incident.map_x,
        "map_y": incident.map_y,
        "priority_score": incident.priority_score,
        "confidence": incident.confidence,
        "duplicate_score": incident.duplicate_score,
        "sla_hours": incident.sla_hours,
        "report_count": incident.report_count,
        "mine": bool(current_user and incident.reporter_id == current_user.id)
        or bool(current_user and any(r.reporter_id == current_user.id for r in incident.reports)),
        "history": incident.history or [],
        "created_at": incident.created_at.isoformat() if incident.created_at else None,
        "updated_at": incident.updated_at.isoformat() if incident.updated_at else None,
    }


# ── Queries ───────────────────────────────────────────────────────────────────

def get_by_code(db: Session, code: str) -> Optional[Incident]:
    return db.query(Incident).filter(Incident.code == code.upper()).first()


def list_incidents(db: Session) -> List[Incident]:
    return db.query(Incident).order_by(Incident.created_at.desc(), Incident.id.desc()).all()


def _report_count_lookup(db: Session):
    def lookup(code: str) -> int:
        incident = get_by_code(db, code)
        return incident.report_count if incident else 0
    return lookup


# ── Creating and merging ──────────────────────────────────────────────────────

def _nearby_lookup(db: Session):
    def lookup(lat: float, lon: float, radius_m: float, category: Optional[str], exclude: Optional[str]) -> List[str]:
        found = geo.nearby_incidents(db, lat, lon, radius_m, category=category, exclude_code=exclude, limit=10)
        return [f["incident"].code for f in found]
    return lookup


def analyse_report(db: Session, report: Dict[str, Any]) -> Dict[str, Any]:
    """Run the LangChain pipeline on a report without saving anything."""
    return run_pipeline(report, _report_count_lookup(db), _nearby_lookup(db))


def submit_report(db: Session, user: Optional[User], report: Dict[str, Any]) -> Dict[str, Any]:
    """Run the pipeline, then either merge the report into an open incident or open a new one.

    Returns {"incident": Incident, "merged": bool, "analysis": pipeline state}.
    """
    analysis = analyse_report(db, report)
    title = (report.get("title") or "").strip()
    description = (report.get("description") or "").strip()
    location = (analysis.get("location") or "").strip()
    lat, lon = report.get("latitude"), report.get("longitude")

    target = get_by_code(db, analysis["duplicate_of"]) if analysis.get("is_duplicate") else None
    if target is not None and target.status not in complaint_index.OPEN_STATUSES:
        target = None  # closed since it was indexed; open a new incident instead

    if target is not None:
        incident, merged = target, True
        incident.report_count += 1
        incident.duplicate_score = max(incident.duplicate_score, int(round(analysis["duplicate_score"] * 100)))
        incident.priority_score = max(
            incident.priority_score,
            priority_score(
                incident.severity,
                place_criticality(f"{incident.title} {incident.description} {incident.location}"),
                incident.report_count,
            ),
        )
        _add_history(
            incident,
            f"Duplicate report merged ({incident.report_count} reports, match {analysis['duplicate_score']:.0%})",
        )
    else:
        merged = False
        analysis["is_duplicate"], analysis["duplicate_of"] = False, None
        incident = Incident(
            title=title or analysis.get("subcategory") or analysis["category"],
            description=description,
            category=analysis["category"],
            subcategory=analysis.get("subcategory") or "",
            department=analysis["department"],
            severity=analysis["severity"],
            status="Pending",
            officer="",
            location=location,
            latitude=lat,
            longitude=lon,
            priority_score=analysis["priority_score"],
            confidence=int(round(float(analysis.get("confidence") or 0) * 100)),
            duplicate_score=int(round(float(analysis.get("duplicate_score") or 0) * 100)),
            sla_hours=analysis.get("sla_hours"),
            report_count=1,
            reporter_id=user.id if user else None,
            history=[],
        )
        db.add(incident)
        db.flush()
        incident.code = f"INC-{CODE_OFFSET + incident.id}"
        incident.map_x, incident.map_y = _map_position(incident.code)
        wards.assign_ward(db, incident)
        _add_history(incident, "Incident submitted")
        _add_history(incident, f"Automatically classified as {incident.category}")
        if analysis.get("seasonal_note"):
            _add_history(incident, "Seasonal priority: " + analysis["seasonal_note"])
        _add_history(incident, f"Priority calculated: {incident.severity} ({incident.priority_score}/100)")
        _add_history(incident, f"Routed to {incident.department} Department")

    entry = IncidentReport(
        incident_id=incident.id,
        reporter_id=user.id if user else None,
        title=title,
        description=description,
        location=location,
        latitude=lat,
        longitude=lon,
        match_score=analysis["duplicate_score"] if merged else None,
    )
    db.add(entry)
    db.commit()
    db.refresh(incident)
    db.refresh(entry)

    _index_report(incident, entry)
    return {"incident": incident, "merged": merged, "analysis": analysis}


def _index_report(incident: Incident, entry: IncidentReport) -> bool:
    return complaint_index.index_report(
        entry.id,
        complaint_index.report_document(entry.title or incident.title, entry.description, entry.location),
        incident_code=incident.code,
        category=incident.category,
        status=incident.status,
        latitude=entry.latitude if entry.latitude is not None else incident.latitude,
        longitude=entry.longitude if entry.longitude is not None else incident.longitude,
        created_at=entry.created_at,
    )


# ── Updating ──────────────────────────────────────────────────────────────────

def find_field_officer(db: Session, name: Optional[str] = None, user_id: Optional[int] = None) -> Optional[User]:
    """The active field officer with this id, or with exactly this name (only when the name is unique)."""
    query = db.query(User).filter(User.role == UserRole.FIELD_OFFICER.value, User.is_active == True)  # noqa: E712
    if user_id is not None:
        return query.filter(User.id == user_id).first()
    if not name or not name.strip():
        return None
    matches = query.filter(func.lower(User.full_name) == name.strip().lower()).limit(2).all()
    return matches[0] if len(matches) == 1 else None


def update_incident(db: Session, incident: Incident, changes: Dict[str, Any], message: Optional[str]) -> Incident:
    """Apply changes the router has already authorised.

    Assigning an officer by name links the incident to that officer's account when the name
    matches exactly one active field officer; an unmatched name (or an empty one) leaves the
    incident with no linked account, so no field officer can update it.
    """
    status_changed = "status" in changes and changes["status"] != incident.status
    for field in ("status", "department", "severity"):
        if field in changes and changes[field] is not None:
            setattr(incident, field, changes[field])
    if changes.get("officer_id") is not None:
        officer = find_field_officer(db, user_id=changes["officer_id"])
        incident.officer_id = officer.id if officer else None
        incident.officer = officer.full_name if officer else (changes.get("officer") or "")
    elif changes.get("officer") is not None:
        incident.officer = changes["officer"]
        officer = find_field_officer(db, name=changes["officer"])
        incident.officer_id = officer.id if officer else None
    if message:
        _add_history(incident, message)
    db.commit()
    db.refresh(incident)
    if status_changed:
        complaint_index.set_incident_status(incident.code, incident.status)
    return incident


# ── Startup tasks ─────────────────────────────────────────────────────────────

def link_officers_by_name(db: Session) -> int:
    """Link incidents assigned before officer_id existed to the officer's account, by name."""
    linked = 0
    for incident in db.query(Incident).filter(Incident.officer_id.is_(None), Incident.officer != "").all():
        officer = find_field_officer(db, name=incident.officer)
        if officer:
            incident.officer_id = officer.id
            linked += 1
    if linked:
        db.commit()
    return linked


def seed_demo_incidents(db: Session) -> int:
    """Insert the demo incidents once, into an empty table."""
    if db.query(Incident).count() > 0:
        return 0
    for title, category, location, x, y, severity, status, officer, date, score, confidence in DEMO_INCIDENTS:
        created = datetime.fromisoformat(date).replace(hour=10, minute=42, tzinfo=timezone.utc)
        department = taxonomy.department_for(category)
        assigned = status != "Pending"
        description = (
            f"{title}. Reported by a resident; affects daily commute and public safety. "
            "Requires on-site inspection."
        )
        history = [
            ["10:42 AM", "Incident submitted"],
            ["10:44 AM", f"Automatically classified as {category}"],
            ["10:45 AM", f"Priority calculated: {severity}"],
        ]
        if assigned:
            history += [["10:46 AM", f"Assigned to {department} Department"],
                        ["11:20 AM", f"Field officer assigned: {officer}"]]
        if status in ("In Progress", "Resolved", "Closed"):
            history.append(["01:05 PM", "Work in progress"])
        if status in ("Resolved", "Closed"):
            history.append(["04:30 PM", "Marked resolved"])

        lat, lon = DEMO_COORDINATES[location]
        incident = Incident(
            title=title, description=description, category=category, subcategory="",
            department=department, severity=severity, status=status,
            officer=officer if assigned else "", location=location, map_x=x, map_y=y,
            latitude=lat, longitude=lon,
            priority_score=score, confidence=confidence, duplicate_score=0,
            report_count=1, history=history, created_at=created, updated_at=created,
            source="demo",
        )
        db.add(incident)
        db.flush()
        incident.code = f"INC-{CODE_OFFSET + incident.id}"
        db.add(IncidentReport(
            incident_id=incident.id, title=title, description=description,
            location=location, latitude=lat, longitude=lon, created_at=created,
        ))
    db.commit()
    return len(DEMO_INCIDENTS)


def seed_sample_incidents(db: Session) -> int:
    """Fill an empty database with the sample incidents chosen by SEED_DATASET."""
    if db.query(Incident).count() > 0:
        return 0
    if settings.SEED_DATASET.strip().lower() == "demo":
        return seed_demo_incidents(db)
    return bbmp_seed.import_incidents(db)


def demo_incidents(db: Session) -> List[Incident]:
    """The eight original demo incidents still in the database, untouched by real reports.

    Older databases did not mark them (and some versions filed a few as the demo citizen's
    own), so an unmarked one is recognised by its code together with that code's demo
    title. One that a real report was merged into (more than one report) is kept.
    """
    expected = {f"INC-{CODE_OFFSET + n}": d[0] for n, d in enumerate(DEMO_INCIDENTS, start=1)}
    candidates = db.query(Incident).filter(
        (Incident.source == "demo")
        | (Incident.source.is_(None) & Incident.code.in_(list(expected)))
    ).all()
    return [
        i for i in candidates
        if (i.source == "demo" or expected.get(i.code) == i.title) and len(i.reports) <= 1
    ]


def replace_demo_with_bbmp(db: Session) -> Dict[str, int]:
    """Remove the eight demo incidents and add the BBMP sample incidents. Real reports
    (anything a person submitted) are kept. Safe to run more than once."""
    removed = 0
    for incident in demo_incidents(db):
        complaint_index.remove_incident(incident.code)
        db.delete(incident)  # its reports go with it
        removed += 1
    db.commit()
    return {"removed_demo": removed, "imported": bbmp_seed.import_incidents(db)}


def rename_legacy_categories(db: Session) -> int:
    """Move incidents stored under the app's original six categories to the BBMP ones.

    Each old category maps to one BBMP category (taxonomy.LEGACY_CATEGORIES), and the
    department follows from it. Returns how many incidents changed.
    """
    rows = db.query(Incident).filter(Incident.category.in_(list(taxonomy.LEGACY_CATEGORIES))).all()
    for incident in rows:
        new = taxonomy.category(incident.category)
        _add_history(incident, f"Category renamed from {incident.category} to {new['name']} (BBMP categories)")
        incident.category, incident.department = new["name"], new["department"]
        incident.sla_hours = incident.sla_hours or new["sla_hours"]
    if rows:
        db.commit()
    return len(rows)


def locate_demo_incidents(db: Session) -> int:
    """Give demo incidents created before they had coordinates their locality's centre."""
    titles = {t[0]: t[2] for t in DEMO_INCIDENTS}
    fixed = 0
    rows = db.query(Incident).filter(Incident.latitude.is_(None), Incident.title.in_(list(titles))).all()
    for incident in rows:
        if titles[incident.title] != incident.location:
            continue
        incident.latitude, incident.longitude = DEMO_COORDINATES[incident.location]
        for report in incident.reports:
            if report.latitude is None:
                report.latitude, report.longitude = incident.latitude, incident.longitude
        fixed += 1
    if fixed:
        db.commit()
    return fixed


def sync_vector_index(db: Session) -> int:
    """Make sure every stored report is in the vector database. Returns how many are indexed."""
    indexed = 0
    reports = db.query(IncidentReport).join(Incident).all()
    already = complaint_index.indexed_ids()  # embedding is slow, so skip reports already stored
    for entry in reports:
        if f"report:{entry.id}" in already or _index_report(entry.incident, entry):
            indexed += 1
    if reports:
        logger.info(f"✅ Complaint index synced: {indexed}/{len(reports)} reports.")
    return indexed
