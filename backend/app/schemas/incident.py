from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class IncidentCreate(BaseModel):
    title: str = Field(default="", max_length=200)
    description: str = Field(min_length=3, max_length=5000)
    category: Optional[str] = None      # chosen by the citizen; the classifier decides when empty
    severity: Optional[str] = None      # Low | Medium | High | Critical
    location: str = Field(default="", max_length=255)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)


class IncidentUpdate(BaseModel):
    status: Optional[str] = None
    department: Optional[str] = None
    officer: Optional[str] = None       # field officer's name; linked to their account when it matches one
    officer_id: Optional[int] = None    # or the field officer's user id
    severity: Optional[str] = None
    message: Optional[str] = Field(default=None, max_length=300)  # line added to the incident history


class IncidentOut(BaseModel):
    id: str
    title: str
    description: str
    category: str
    subcategory: str
    department: str
    severity: str
    status: str
    officer: str
    officer_id: Optional[int] = None
    location: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    ward_no: Optional[int] = None
    ward: Optional[str] = None
    zone: Optional[str] = None
    map_x: Optional[float] = None
    map_y: Optional[float] = None
    priority_score: int
    confidence: int
    duplicate_score: int
    sla_hours: Optional[int] = None
    report_count: int
    mine: bool
    history: List[List[str]]
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class IncidentNearby(IncidentOut):
    distance_m: float


class SimilarComplaint(BaseModel):
    incident_code: str
    similarity: float
    score: Optional[float] = None
    distance_m: Optional[float] = None
    hours_apart: Optional[float] = None
    text: str


class PipelineResult(BaseModel):
    category: str
    subcategory: str
    department: str
    severity: str
    confidence: float
    sla_hours: int
    priority_score: int
    report_count: int
    is_duplicate: bool
    duplicate_of: Optional[str] = None
    duplicate_score: float
    similar: List[SimilarComplaint] = Field(default_factory=list)
    steps: List[Dict[str, Any]] = Field(default_factory=list)
    seasonal_note: str = ""  # why severity was raised for the season, if it was


class IncidentSubmitResponse(BaseModel):
    incident: IncidentOut
    merged: bool
    analysis: PipelineResult
