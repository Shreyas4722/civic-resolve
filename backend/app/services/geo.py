"""
Location queries for geotagged incidents.

On PostgreSQL they run in the database with PostGIS: ST_DWithin on the `geog` column uses
its GIST index, so finding reports near a point stays fast as the table grows. On SQLite
(tests and quick local runs) the same results come from a bounding-box filter followed by
an exact great-circle distance in Python.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.database import uses_postgis
from app.models.incident import Incident

EARTH_RADIUS_M = 6_371_000.0
OPEN_STATUSES = ("Pending", "Assigned", "In Progress")


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def valid_point(lat: Any, lon: Any) -> bool:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180


def nearby_incidents(
    db: Session,
    lat: float,
    lon: float,
    radius_m: float,
    *,
    category: Optional[str] = None,
    statuses: Optional[Iterable[str]] = OPEN_STATUSES,
    exclude_code: Optional[str] = None,
    limit: int = 20,
) -> List[Dict[str, Any]]:
    """Incidents within radius_m metres of the point, nearest first.

    Returns [{"incident": Incident, "distance_m": float}]. `statuses=None` includes every status.
    """
    if not valid_point(lat, lon) or radius_m <= 0:
        return []
    lat, lon = float(lat), float(lon)
    statuses = list(statuses) if statuses else None

    if uses_postgis():
        sql = [
            "SELECT id, ST_Distance(geog, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS d",
            "FROM incidents",
            "WHERE geog IS NOT NULL",
            "AND ST_DWithin(geog, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, :r)",
        ]
        params: Dict[str, Any] = {"lat": lat, "lon": lon, "r": float(radius_m), "limit": limit}
        if category:
            sql.append("AND category = :category"); params["category"] = category
        if statuses:
            sql.append("AND status = ANY(:statuses)"); params["statuses"] = statuses
        if exclude_code:
            sql.append("AND code <> :exclude"); params["exclude"] = exclude_code
        sql.append("ORDER BY d LIMIT :limit")
        rows = db.execute(text(" ".join(sql)), params).all()
        by_id = {i.id: i for i in db.query(Incident).filter(Incident.id.in_([r.id for r in rows])).all()}
        return [{"incident": by_id[r.id], "distance_m": round(float(r.d), 1)} for r in rows if r.id in by_id]

    # SQLite: a bounding box narrows the rows, then the exact distance decides.
    dlat = math.degrees(radius_m / EARTH_RADIUS_M)
    dlon = math.degrees(radius_m / (EARTH_RADIUS_M * max(math.cos(math.radians(lat)), 1e-6)))
    query = db.query(Incident).filter(
        Incident.latitude.isnot(None), Incident.longitude.isnot(None),
        Incident.latitude.between(lat - dlat, lat + dlat),
        Incident.longitude.between(lon - dlon, lon + dlon),
    )
    if category:
        query = query.filter(Incident.category == category)
    if statuses:
        query = query.filter(Incident.status.in_(statuses))
    if exclude_code:
        query = query.filter(Incident.code != exclude_code)
    found = []
    for incident in query.all():
        d = haversine_m(lat, lon, incident.latitude, incident.longitude)
        if d <= radius_m:
            found.append({"incident": incident, "distance_m": round(d, 1)})
    found.sort(key=lambda f: f["distance_m"])
    return found[:limit]
