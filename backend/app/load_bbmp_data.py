"""
Put the BBMP sample incidents into an existing database.

    cd backend && python -m app.load_bbmp_data

A new, empty database gets them automatically when the server starts. Run this for a
database that already has the eight original demo incidents: it removes those eight and
adds the 552 BBMP sample incidents (with their 174 repeat reports). Incidents people
submitted are kept. Running it again changes nothing.

Stop the server first, and start it again afterwards: on startup it adds the new reports
to the vector database used for duplicate detection and the assistant.
"""

from app.database import Base, SessionLocal, add_missing_columns, engine, setup_postgis
from app.models import Department, Incident, IncidentReport, User, Ward  # noqa: F401  (register tables)
from app.services import incidents as incident_service
from app.services import wards as ward_service


def main() -> None:
    Base.metadata.create_all(bind=engine)
    add_missing_columns()
    setup_postgis()
    with SessionLocal() as db:
        ward_service.load_wards(db)
        incident_service.rename_legacy_categories(db)
        result = incident_service.replace_demo_with_bbmp(db)
        ward_service.fill_missing_wards(db)
        total = db.query(Incident).count()
    print(f"Removed {result['removed_demo']} demo incidents, imported {result['imported']} BBMP "
          f"sample incidents. The database now has {total} incidents.")
    if result["imported"] == 0:
        print("The BBMP sample incidents were already in the database, so none were added.")


if __name__ == "__main__":
    main()
