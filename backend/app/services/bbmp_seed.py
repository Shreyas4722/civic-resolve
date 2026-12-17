"""
The BBMP sample incidents (app/data/bbmp/seed_incidents.csv) as app incidents.

The file holds 726 complaints placed on real ward positions between August and December
2026: 552 separate problems, and 174 repeat reports, each marked as a duplicate of an
earlier one (`duplicate_of`). Each problem becomes an incident; each repeat report is
added to the incident it repeats, as the app's duplicate detection would have done, so
that incident's report count goes up.

The file's statuses become the app's:

    registered  -> Pending         assigned  -> Assigned
    in_progress -> In Progress     resolved  -> Resolved
    reopened    -> Pending, with a "Reopened" line in the history
    rejected    -> Closed, with a "Closed without action" line in the history

The incidents are marked source="bbmp-sample" so they can be told apart from real
reports, and so they are never imported twice.
"""

from __future__ import annotations

import csv
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app import taxonomy
from app.ai.pipeline import place_criticality, priority_score
from app.models.incident import Incident, IncidentReport
from app.models.user import User, UserRole

logger = logging.getLogger(__name__)

SEED_CSV = taxonomy.DATA_DIR / "seed_incidents.csv"
SOURCE = "bbmp-sample"
IST = ZoneInfo("Asia/Kolkata")

STATUS = {
    "registered": "Pending",
    "assigned": "Assigned",
    "in_progress": "In Progress",
    "resolved": "Resolved",
    "reopened": "Pending",
    "rejected": "Closed",
}
CHANNEL = {
    "citizen_app": "the citizen app",
    "web": "the website",
    "helpline": "the helpline",
    "whatsapp": "WhatsApp",
    "assistant_chat": "the AI assistant",
}
# The demo field officer account looks after this zone's active incidents, so the officer
# pages have work in them. Active incidents in other zones get a zone team name, which no
# account matches, so only staff can update them.
OFFICER_ZONE = "South"


def _when(value: str) -> datetime:
    """A time in the file (Bengaluru local time) as UTC."""
    return datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=IST).astimezone(timezone.utc)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%d %b, %H:%M UTC")


def read_rows() -> List[Dict[str, str]]:
    with open(SEED_CSV, encoding="utf-8", newline="") as f:
        return sorted(csv.DictReader(f), key=lambda r: (r["reported_at"], r["incident_id"]))


def already_imported(db: Session) -> bool:
    return db.query(Incident.id).filter(Incident.source == SOURCE).first() is not None


def give_zone_to_officer(db: Session) -> int:
    """Hand the active sample incidents in OFFICER_ZONE to the first field officer account.

    Runs after import, at startup and after the demo users are created (python -m
    app.seed), because the users are usually created after the server first starts.
    Returns how many incidents were handed over.
    """
    officer = (
        db.query(User)
        .filter(User.role == UserRole.FIELD_OFFICER, User.is_active.is_(True))
        .order_by(User.id)
        .first()
    )
    if officer is None:
        return 0
    rows = db.query(Incident).filter(
        Incident.source == SOURCE, Incident.zone == OFFICER_ZONE, Incident.officer_id.is_(None),
        Incident.officer == f"{OFFICER_ZONE} zone field team",
        Incident.status.in_(["Assigned", "In Progress"]),
    ).all()
    for incident in rows:
        incident.officer, incident.officer_id = officer.full_name, officer.id
        incident.history = [*incident.history, [incident.history[-1][0], f"Field officer assigned: {officer.full_name}"]]
    if rows:
        db.commit()
    return len(rows)


def import_incidents(db: Session) -> int:
    """Add the sample incidents. Does nothing if they are already in the database.
    Returns how many incidents were added."""
    if already_imported(db):
        return 0
    from app.services.incidents import CODE_OFFSET, _map_position  # avoid a circular import

    rows = read_rows()
    by_seed_id: Dict[str, Incident] = {}
    repeats: Dict[str, List[Dict[str, str]]] = defaultdict(list)

    for r in rows:
        if r["status"] == "merged":
            repeats[r["duplicate_of"]].append(r)
            continue
        cat = taxonomy.category(r["category"])
        status = STATUS[r["status"]]
        reported = _when(r["reported_at"])
        severity = taxonomy.SEVERITY_FOR_PRIORITY[r["priority"]]
        location = f"{r['ward']}, Bengaluru"
        history = [
            [_stamp(reported), f"Incident submitted via {CHANNEL.get(r['channel'], r['channel'])}"],
            [_stamp(reported), f"Category: {cat['name']} (from the BBMP sample data)"],
            [_stamp(reported), f"Routed to {cat['department']} Department"],
        ]
        officer_name = f"{r['zone']} zone field team" if status in ("Assigned", "In Progress") else ""
        if officer_name:
            history.append([_stamp(reported), f"Assigned to the {officer_name}"])
        if status == "In Progress":
            history.append([_stamp(reported), "Work in progress"])
        updated = reported
        if status == "Resolved" and r["resolved_at"]:
            updated = _when(r["resolved_at"])
            history.append([_stamp(updated), "Marked resolved"])
        if r["status"] == "reopened":
            history.append([_stamp(reported), "Reopened: the citizen reported the problem is not fixed"])
        if r["status"] == "rejected":
            history.append([_stamp(reported), "Closed without action (rejected by the department)"])

        incident = Incident(
            title=r["title"], description=r["description"],
            category=cat["name"], subcategory="", department=cat["department"],
            severity=severity, status=status, officer=officer_name,
            location=location, latitude=float(r["latitude"]), longitude=float(r["longitude"]),
            ward_no=int(r["ward_no"]), ward=r["ward"], zone=r["zone"],
            confidence=100,  # the category comes from the record, not from the classifier
            duplicate_score=0, sla_hours=cat["sla_hours"], report_count=1,
            source=SOURCE, history=history, created_at=reported, updated_at=updated,
        )
        db.add(incident)
        db.flush()
        incident.code = f"INC-{CODE_OFFSET + incident.id}"
        incident.map_x, incident.map_y = _map_position(incident.code)
        db.add(IncidentReport(
            incident_id=incident.id, title=r["title"], description=r["description"],
            location=location, latitude=incident.latitude, longitude=incident.longitude,
            created_at=reported,
        ))
        by_seed_id[r["incident_id"]] = incident

    for seed_id, incident in by_seed_id.items():
        for r in repeats.get(seed_id, []):
            reported = _when(r["reported_at"])
            db.add(IncidentReport(
                incident_id=incident.id, title=r["title"], description=r["description"],
                location=f"{r['ward']}, Bengaluru",
                latitude=float(r["latitude"]), longitude=float(r["longitude"]),
                created_at=reported,
            ))
            incident.report_count += 1
            incident.history.append([
                _stamp(reported),
                f"Another report of the same problem merged (via {CHANNEL.get(r['channel'], r['channel'])})",
            ])
        incident.priority_score = priority_score(
            incident.severity, place_criticality(f"{incident.title} {incident.description}"),
            incident.report_count,
        )
        flag_modified(incident, "history")

    # Problems that came back at the same spot after an earlier one was dealt with.
    for r in rows:
        if r["recurrence_of"] and r["incident_id"] in by_seed_id and r["recurrence_of"] in by_seed_id:
            incident, earlier = by_seed_id[r["incident_id"]], by_seed_id[r["recurrence_of"]]
            incident.history.insert(1, [incident.history[0][0],
                                        f"The same problem was reported here before as {earlier.code}"])
            flag_modified(incident, "history")

    db.commit()
    give_zone_to_officer(db)
    logger.info(f"Imported {len(by_seed_id)} BBMP sample incidents "
                f"({sum(len(v) for v in repeats.values())} repeat reports merged into them).")
    return len(by_seed_id)
