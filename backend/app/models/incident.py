from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Text, Float, DateTime, ForeignKey, JSON
from sqlalchemy.orm import relationship
from app.database import Base


def _now():
    return datetime.now(timezone.utc)


class Incident(Base):
    """One physical civic problem. Repeated reports of it are merged into this ticket."""
    __tablename__ = "incidents"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(20), unique=True, index=True, nullable=True)  # e.g. INC-1050
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False)
    category = Column(String(60), index=True, nullable=False)
    subcategory = Column(String(120), nullable=True)
    department = Column(String(100), index=True, nullable=False)
    severity = Column(String(20), nullable=False, default="Medium")
    status = Column(String(30), index=True, nullable=False, default="Pending")
    officer = Column(String(150), nullable=False, default="")  # display name
    officer_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)  # assigned field officer account
    location = Column(String(255), nullable=False, default="")
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    ward_no = Column(Integer, nullable=True, index=True)  # BBMP ward (nearest ward centre)
    ward = Column(String(100), nullable=True)
    zone = Column(String(60), nullable=True, index=True)
    source = Column(String(30), nullable=True)  # "bbmp-sample" or "demo" for seeded data; empty for real reports
    map_x = Column(Float, nullable=True)  # position on the schematic city map, 0-100
    map_y = Column(Float, nullable=True)
    priority_score = Column(Integer, nullable=False, default=50)  # 0-100
    confidence = Column(Integer, nullable=False, default=0)  # classifier confidence, 0-100
    duplicate_score = Column(Integer, nullable=False, default=0)  # best duplicate match, 0-100
    sla_hours = Column(Integer, nullable=True)
    report_count = Column(Integer, nullable=False, default=1)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    history = Column(JSON, nullable=False, default=list)  # [[time, message], ...]
    created_at = Column(DateTime, default=_now, nullable=False)
    updated_at = Column(DateTime, default=_now, onupdate=_now, nullable=False)

    reports = relationship("IncidentReport", back_populates="incident", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Incident(code='{self.code}', category='{self.category}', status='{self.status}')>"


class IncidentReport(Base):
    """One citizen submission. Kept even after a merge, so a wrong merge can be split."""
    __tablename__ = "incident_reports"

    id = Column(Integer, primary_key=True, index=True)
    incident_id = Column(Integer, ForeignKey("incidents.id"), index=True, nullable=False)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    title = Column(String(200), nullable=False, default="")
    description = Column(Text, nullable=False)
    location = Column(String(255), nullable=False, default="")
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    match_score = Column(Float, nullable=True)  # duplicate score when this report was merged
    created_at = Column(DateTime, default=_now, nullable=False)

    incident = relationship("Incident", back_populates="reports")
