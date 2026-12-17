"""Importing the BBMP sample incidents (app/services/bbmp_seed.py).

Runs in its own SQLite database, so the 552 sample incidents do not change what the
other tests see.
"""

import csv
import tempfile
from collections import Counter

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import taxonomy
from app.database import Base
from app.models import Incident, IncidentReport, User, UserRole
from app.services import bbmp_seed
from app.services import incidents as incident_service

with open(bbmp_seed.SEED_CSV, encoding="utf-8", newline="") as f:
    ROWS = list(csv.DictReader(f))


@pytest.fixture()
def db():
    path = tempfile.mkdtemp(prefix="bbmp-seed-")
    engine = create_engine(f"sqlite:///{path}/seed.db")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(User(email="officer@example.org", full_name="Officer", hashed_password="x",
                     role=UserRole.FIELD_OFFICER, is_active=True))
    session.commit()
    yield session
    session.close()
    engine.dispose()


def test_import_counts_and_statuses(db):
    added = bbmp_seed.import_incidents(db)
    problems = [r for r in ROWS if r["status"] != "merged"]
    assert added == len(problems) == 552
    assert db.query(IncidentReport).count() == 726  # every complaint is kept as a report

    statuses = Counter(s for (s,) in db.query(Incident.status).all())
    expected = Counter(bbmp_seed.STATUS[r["status"]] for r in problems)
    assert statuses == expected
    assert statuses["Resolved"] == 380 and statuses["Closed"] == 20


def test_repeat_reports_raise_the_report_count(db):
    bbmp_seed.import_incidents(db)
    assert sum(i.report_count for i in db.query(Incident).all()) == 726
    busiest = db.query(Incident).order_by(Incident.report_count.desc()).first()
    assert busiest.report_count == 5
    assert len(busiest.reports) == 5
    assert sum("Another report of the same problem merged" in h[1] for h in busiest.history) == 4


def test_incidents_match_the_taxonomy_and_wards(db):
    bbmp_seed.import_incidents(db)
    names = {c["name"] for c in taxonomy.categories()}
    for i in db.query(Incident).all():
        assert i.category in names
        assert i.department == taxonomy.department_for(i.category)
        assert i.ward and i.zone and i.ward_no
        assert i.code.startswith("INC-") and i.source == bbmp_seed.SOURCE


def test_officer_gets_the_south_zone(db):
    bbmp_seed.import_incidents(db)
    officer = db.query(User).filter(User.role == UserRole.FIELD_OFFICER).one()
    mine = db.query(Incident).filter(Incident.officer_id == officer.id).all()
    assert len(mine) == 13
    assert {i.zone for i in mine} == {"South"}
    assert {i.status for i in mine} <= {"Assigned", "In Progress"}


def test_import_runs_only_once(db):
    assert bbmp_seed.import_incidents(db) == 552
    assert bbmp_seed.import_incidents(db) == 0
    assert db.query(Incident).count() == 552


def test_replace_demo_keeps_real_reports(db):
    incident_service.seed_demo_incidents(db)
    # an older database: demo incidents not yet marked as demo, two filed as user 1's
    for i in db.query(Incident).all():
        i.source = None
        if i.code in ("INC-1042", "INC-1043"):
            i.reporter_id = 1
    # a real report merged into a demo incident: that incident stays
    kept = db.query(Incident).filter(Incident.code == "INC-1044").one()
    kept.reports.append(IncidentReport(title="Same streetlight", description="Still dark", reporter_id=1))
    kept.report_count = 2
    real = Incident(title="Pothole near my house", description="A real report", category="Pothole",
                    department="Roads and Infrastructure", reporter_id=1, history=[])
    db.add(real)
    db.commit()

    result = incident_service.replace_demo_with_bbmp(db)
    assert result == {"removed_demo": 7, "imported": 552}
    assert db.query(Incident).count() == 554
    assert db.get(Incident, real.id) is not None
    assert db.query(Incident).filter(Incident.code == "INC-1044").count() == 1
    assert incident_service.replace_demo_with_bbmp(db) == {"removed_demo": 0, "imported": 0}
