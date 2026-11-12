from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.ai import complaint_index
from app.ai.pipeline import SEVERITIES
from app.core.deps import get_current_user
from app.core.rbac import require_staff
from app.database import get_db
from app.models.user import User
from app.schemas.incident import (
    IncidentCreate,
    IncidentOut,
    IncidentSubmitResponse,
    IncidentUpdate,
    PipelineResult,
    SimilarComplaint,
)
from app.services import incidents as service

router = APIRouter(prefix="/incidents", tags=["Incidents"])

STATUSES = ["Pending", "Assigned", "In Progress", "Resolved", "Closed"]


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
    summary="Update status, department, officer or severity (authority and field officers)",
)
def update_incident(
    code: str,
    req: IncidentUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_staff),
):
    incident = _get_or_404(db, code)
    if req.status is not None and req.status not in STATUSES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Status must be one of: {', '.join(STATUSES)}")
    if req.severity is not None and req.severity not in SEVERITIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Severity must be one of: {', '.join(SEVERITIES)}")
    changes = req.model_dump(exclude={"message"}, exclude_none=True)
    return service.to_dict(service.update_incident(db, incident, changes, req.message), user)
