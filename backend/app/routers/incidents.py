from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.ai import complaint_index
from app.ai.pipeline import SEVERITIES
from app.core.deps import get_current_user
from app.core.rbac import require_staff
from app.database import get_db
from app.models.user import User, UserRole
from app.schemas.incident import (
    IncidentCreate,
    IncidentNearby,
    IncidentOut,
    IncidentSubmitResponse,
    IncidentUpdate,
    PipelineResult,
    SimilarComplaint,
)
from app.services import geo
from app.services import incidents as service

router = APIRouter(prefix="/incidents", tags=["Incidents"])

STATUSES = ["Pending", "Assigned", "In Progress", "Resolved", "Closed"]
# Reassigning or re-prioritising an incident is an authority decision.
OFFICER_FORBIDDEN_FIELDS = ("department", "officer", "officer_id", "severity")


def _report_dict(req: IncidentCreate) -> dict:
    if req.severity and req.severity not in SEVERITIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Severity must be one of: {', '.join(SEVERITIES)}")
    return req.model_dump()


def _get_or_404(db: Session, code: str):
    incident = service.get_by_code(db, code)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Incident {code} not found")
    return incident


@router.post(
    "",
    response_model=IncidentSubmitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a report: classify, check duplicates, prioritize, route, then save",
)
def submit_incident(
    req: IncidentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """
    Runs the LangChain incident pipeline. A report that repeats an open incident is merged
    into it (`merged: true`); otherwise a new incident is opened. Either way the report is
    stored in SQL and embedded into the `complaints` collection of the vector database.
    """
    result = service.submit_report(db, user, _report_dict(req))
    return IncidentSubmitResponse(
        incident=service.to_dict(result["incident"], user),
        merged=result["merged"],
        analysis=PipelineResult(**result["analysis"]),
    )


@router.post(
    "/analyse",
    response_model=PipelineResult,
    summary="Run the pipeline on a draft report without saving it",
)
def analyse_incident(
    req: IncidentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return PipelineResult(**service.analyse_report(db, _report_dict(req)))


@router.get("", response_model=List[IncidentOut], summary="List incidents, newest first")
def list_incidents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [service.to_dict(i, user) for i in service.list_incidents(db)]


@router.get(
    "/nearby",
    response_model=List[IncidentNearby],
    summary="Incidents within a radius of a point, nearest first (PostGIS on PostgreSQL)",
)
def nearby_incidents(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius_m: float = Query(500, gt=0, le=10_000),
    category: Optional[str] = None,
    include_closed: bool = False,
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    found = geo.nearby_incidents(
        db, lat, lng, radius_m, category=category or None,
        statuses=None if include_closed else geo.OPEN_STATUSES, limit=limit,
    )
    return [{**service.to_dict(f["incident"], user), "distance_m": f["distance_m"]} for f in found]


@router.get("/{code}", response_model=IncidentOut, summary="Get one incident by its ID, e.g. INC-1042")
def get_incident(code: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return service.to_dict(_get_or_404(db, code), user)


@router.get(
    "/{code}/similar",
    response_model=List[SimilarComplaint],
    summary="Other incidents whose reports are semantically close to this one (vector search)",
)
def similar_incidents(code: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    incident = _get_or_404(db, code)
    text = complaint_index.report_document(incident.title, incident.description, incident.location)
    return [
        SimilarComplaint(incident_code=m["incident_code"], similarity=m["similarity"], text=m["text"])
        for m in complaint_index.search(text, k=5, exclude_incident=incident.code)
    ]


@router.patch(
    "/{code}",
    response_model=IncidentOut,
    summary="Update an incident. Authority: any field. Field officer: status only, on incidents assigned to them",
)
def update_incident(
    code: str,
    req: IncidentUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    incident = _get_or_404(db, code)
    if user.role == UserRole.FIELD_OFFICER.value:
        if incident.officer_id != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Incident {incident.code} is not assigned to you.")
        not_allowed = [f for f in OFFICER_FORBIDDEN_FIELDS if getattr(req, f) is not None]
        if not_allowed:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Field officers can only change the status. Ask an authority to change: {', '.join(not_allowed)}.",
            )
    if req.officer_id is not None and service.find_field_officer(db, user_id=req.officer_id) is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"User {req.officer_id} is not an active field officer")
    if req.status is not None and req.status not in STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Status must be one of: {', '.join(STATUSES)}")
    if req.severity is not None and req.severity not in SEVERITIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Severity must be one of: {', '.join(SEVERITIES)}")
    changes = req.model_dump(exclude={"message"}, exclude_none=True)
    return service.to_dict(service.update_incident(db, incident, changes, req.message), user)
