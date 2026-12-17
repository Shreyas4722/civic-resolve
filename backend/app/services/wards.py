"""
BBMP wards: loading the list and finding the ward an incident is in.

Only each ward's centre point is known (app/data/bbmp/wards.csv), not its boundary, so an
incident's ward is the ward with the nearest centre. Near a ward border this can pick the
neighbouring ward. On PostgreSQL the search runs in PostGIS (ordering by distance with the
`<->` operator on the wards' `geog` points); on SQLite it is done in Python.
"""

from __future__ import annotations

import csv
from typing import List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app import taxonomy
from app.database import uses_postgis
from app.models.incident import Incident
from app.models.ward import Ward
from app.services.geo import haversine_m, valid_point

WARDS_CSV = taxonomy.DATA_DIR / "wards.csv"

# A point further than this from every ward centre is outside BBMP (the largest wards are
# about 30 km², so their edges are within ~4 km of the centre).
MAX_DISTANCE_M = 6_000


def load_wards(db: Session) -> int:
    """Add or update the wards from wards.csv. Returns how many rows changed."""
    with open(WARDS_CSV, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    existing = {w.ward_no: w for w in db.query(Ward).all()}
    changed = 0
    for r in rows:
        values = {
            "name": r["ward_name"], "zone": r["zone"],
            "latitude": float(r["lat"]), "longitude": float(r["lon"]),
            "area_km2": float(r["area_km2"]) if r["area_km2"] else None,
        }
        ward = existing.get(int(r["ward_no"]))
        if ward is None:
            db.add(Ward(ward_no=int(r["ward_no"]), **values))
            changed += 1
        elif any(getattr(ward, k) != v for k, v in values.items()):
            for k, v in values.items():
                setattr(ward, k, v)
            changed += 1
    if changed:
        db.commit()
    return changed


def list_wards(db: Session) -> List[Ward]:
    return db.query(Ward).order_by(Ward.ward_no).all()


def nearest_ward(db: Session, lat, lon) -> Optional[Ward]:
    """The ward whose centre is nearest the point, or None outside BBMP."""
    if not valid_point(lat, lon):
        return None
    lat, lon = float(lat), float(lon)
    if uses_postgis():
        row = db.execute(text(
            "SELECT ward_no, ST_Distance(geog, p) AS d "
            "FROM wards, (SELECT ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography AS p) q "
            "ORDER BY geog <-> p LIMIT 1"
        ), {"lat": lat, "lon": lon}).first()
        if row is None or row.d > MAX_DISTANCE_M:
            return None
        return db.get(Ward, row.ward_no)
    best, best_d = None, float("inf")
    for ward in db.query(Ward).all():
        d = haversine_m(lat, lon, ward.latitude, ward.longitude)
        if d < best_d:
            best, best_d = ward, d
    return best if best_d <= MAX_DISTANCE_M else None


def assign_ward(db: Session, incident: Incident) -> bool:
    """Set the incident's ward from its location. Returns True if a ward was found."""
    ward = nearest_ward(db, incident.latitude, incident.longitude)
    incident.ward_no = ward.ward_no if ward else None
    incident.ward = ward.name if ward else None
    incident.zone = ward.zone if ward else None
    return ward is not None


def fill_missing_wards(db: Session) -> int:
    """Give a ward to every located incident that has none yet. Returns how many got one."""
    rows = db.query(Incident).filter(
        Incident.ward_no.is_(None), Incident.latitude.isnot(None), Incident.longitude.isnot(None)
    ).all()
    found = sum(assign_ward(db, i) for i in rows)
    if rows:
        db.commit()
    return found
