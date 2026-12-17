"""
Complaint vectors
──────────────────────────────────────────────────────────────────
Stores every citizen report in the `complaints` collection of the vector
database, so the platform can:

  - find earlier reports of the same physical incident (duplicate detection)
  - show the assistant similar past complaints as RAG context

Each vector carries the incident code, category, coordinates, time and an
`open` flag. Closed and resolved incidents stay in the index for the
assistant, but are not offered as merge targets.

Every function degrades to a no-op when the vector database is unavailable,
so reporting still works without it.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.ai import vector_store

logger = logging.getLogger(__name__)

OPEN_STATUSES = {"Pending", "Assigned", "In Progress"}


def _collection():
    try:
        return vector_store.get_collection(vector_store.COMPLAINTS_COLLECTION)
    except Exception as e:
        logger.warning(f"Complaint index unavailable ({type(e).__name__}: {e}).")
        return None


def _timestamp(value: Optional[datetime]) -> float:
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.timestamp()


def report_document(title: str, description: str, location: str) -> str:
    """The text that gets embedded for one report."""
    parts = [title.strip(), description.strip()]
    if location and location.strip():
        parts.append(f"Location: {location.strip()}")
    return ". ".join(p for p in parts if p)


def index_report(
    report_id: int,
    text: str,
    *,
    incident_code: str,
    category: str,
    status: str,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    created_at: Optional[datetime] = None,
) -> bool:
    """Add or update one report in the vector database. Returns False if it could not be stored."""
    col = _collection()
    if col is None or not text.strip():
        return False
    meta: Dict[str, Any] = {
        "incident_code": incident_code,
        "category": category,
        "open": status in OPEN_STATUSES,
        "status": status,
        "created_ts": _timestamp(created_at),
    }
    if latitude is not None and longitude is not None:
        meta["lat"] = float(latitude)
        meta["lon"] = float(longitude)
    try:
        col.upsert(ids=[f"report:{report_id}"], documents=[text], metadatas=[meta])
        return True
    except Exception as e:
        logger.warning(f"Could not index report {report_id} ({type(e).__name__}: {e}).")
        return False


def remove_incident(incident_code: str) -> None:
    """Remove all of an incident's reports from the vector database."""
    col = _collection()
    if col is None:
        return
    try:
        col.delete(where={"incident_code": incident_code})
    except Exception as e:
        logger.warning(f"Could not remove {incident_code} ({type(e).__name__}: {e}).")


def indexed_ids() -> set:
    """The ids of every report already in the vector database."""
    col = _collection()
    if col is None:
        return set()
    try:
        return set(col.get(include=[])["ids"])
    except Exception as e:
        logger.warning(f"Could not list indexed reports ({type(e).__name__}: {e}).")
        return set()


def set_incident_status(incident_code: str, status: str) -> None:
    """Keep the `open` flag in step with the incident's status."""
    col = _collection()
    if col is None:
        return
    try:
        found = col.get(where={"incident_code": incident_code}, include=["metadatas"])
        if not found["ids"]:
            return
        metas = [{**m, "status": status, "open": status in OPEN_STATUSES} for m in found["metadatas"]]
        col.update(ids=found["ids"], metadatas=metas)
    except Exception as e:
        logger.warning(f"Could not update status for {incident_code} ({type(e).__name__}: {e}).")


def search(
    text: str,
    k: int = 5,
    *,
    category: Optional[str] = None,
    open_only: bool = False,
    exclude_incident: Optional[str] = None,
    incident_codes: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Return the most similar stored reports, best first.

    `incident_codes` limits the search to reports of those incidents (for example the ones
    PostGIS found near the new report), so a nearby match is scored even when its wording
    is not among the closest texts in the whole city.

    Each result: {"incident_code", "text", "similarity", "category", "status",
                  "lat", "lon", "created_ts"}. Several reports of one incident
    collapse into its best match.
    """
    col = _collection()
    if col is None or not text.strip():
        return []
    try:
        total = col.count()
        if total == 0:
            return []
        conditions: List[Dict[str, Any]] = []
        if category:
            conditions.append({"category": category})
        if open_only:
            conditions.append({"open": True})
        if incident_codes is not None:
            if not incident_codes:
                return []
            conditions.append({"incident_code": {"$in": list(incident_codes)}})
        where = None
        if len(conditions) == 1:
            where = conditions[0]
        elif conditions:
            where = {"$and": conditions}
        res = col.query(query_texts=[text], n_results=min(max(k * 3, k), total), where=where)
    except Exception as e:
        logger.warning(f"Complaint search failed ({type(e).__name__}: {e}).")
        return []

    best: Dict[str, Dict[str, Any]] = {}
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        code = meta.get("incident_code")
        if not code or code == exclude_incident:
            continue
        similarity = round(max(0.0, 1 - dist), 4)
        if code not in best or similarity > best[code]["similarity"]:
            best[code] = {
                "incident_code": code,
                "text": doc,
                "similarity": similarity,
                "category": meta.get("category"),
                "status": meta.get("status"),
                "lat": meta.get("lat"),
                "lon": meta.get("lon"),
                "created_ts": meta.get("created_ts"),
            }
    return sorted(best.values(), key=lambda r: r["similarity"], reverse=True)[:k]


def count() -> int:
    col = _collection()
    try:
        return col.count() if col is not None else 0
    except Exception:
        return 0
