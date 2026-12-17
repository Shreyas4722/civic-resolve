from app.database import engine, SessionLocal, Base, add_missing_columns, setup_postgis
from app.models.user import User, UserRole
from app.models.department import Department
from app.models.incident import Incident, IncidentReport
from app.models.ward import Ward  # noqa: F401  (registers the table)
from app.services import bbmp_seed
from app.services import wards as ward_service
from app.services.incidents import seed_sample_incidents
from app.core.security import hash_password
from app import taxonomy

def seed_database():
    print("Creating tables if they do not exist...")
    Base.metadata.create_all(bind=engine)
    add_missing_columns()
    setup_postgis()

    db = SessionLocal()
    try:
        ward_service.load_wards(db)
        # 1. Seed Departments
        # The 11 BBMP departments (app/data/bbmp/taxonomy.json); the app's original five
        # are removed.
        departments_data = [(d["name"], d["code"], d["description"]) for d in taxonomy.departments()]
        for old in db.query(Department).filter(Department.name.in_(list(taxonomy.LEGACY_DEPARTMENTS))).all():
            db.delete(old)
            print(f"  - Removed old department: {old.name}")
        db.flush()

        print("Seeding departments...")
        for name, code, desc in departments_data:
            existing_dept = db.query(Department).filter(Department.name == name).first()
            if not existing_dept:
                dept = Department(name=name, code=code, description=desc)
                db.add(dept)
                print(f"  + Added Department: {name} ({code})")
            else:
                print(f"  = Department exists: {name}")

        # 2. Seed Demo Users
        users_data = [
            {
                "full_name": "Shreyas",
                "email": "citizen@civicresolve.in",
                "phone": "+91 98765 43210",
                "password": "Citizen@123",
                "role": UserRole.CITIZEN.value,
            },
            {
                "full_name": "Authority",
                "email": "authority@civicresolve.in",
                "phone": "+91 98765 43211",
                "password": "Authority@123",
                "role": UserRole.AUTHORITY.value,
            },
            {
                "full_name": "Officer",
                "email": "officer@civicresolve.in",
                "phone": "+91 98765 43212",
                "password": "Officer@123",
                "role": UserRole.FIELD_OFFICER.value,
            },
        ]

        # Existing demo accounts are brought in line with this list (name, phone, role), so
        # editing it and running the seed again takes effect. Passwords are left alone.
        print("Seeding demo users...")
        for u in users_data:
            existing_user = db.query(User).filter(User.email == u["email"]).first()
            if not existing_user:
                hashed_pw = hash_password(u["password"])
                user = User(
                    full_name=u["full_name"],
                    email=u["email"],
                    phone=u["phone"],
                    hashed_password=hashed_pw,
                    role=u["role"],
                    is_active=True,
                )
                db.add(user)
                print(f"  + Added User: {u['full_name']} <{u['email']}> [{u['role']}]")
            else:
                changed = [
                    field for field in ("full_name", "phone", "role")
                    if getattr(existing_user, field) != u[field]
                ]
                for field in changed:
                    setattr(existing_user, field, u[field])
                if changed:
                    print(f"  ~ Updated User: {u['email']} ({', '.join(changed)})")
                else:
                    print(f"  = User exists: {u['email']}")

        db.commit()

        # 3. Seed the sample incidents (SEED_DATASET: BBMP sample data or the eight demo
        #    incidents) and give five to the demo citizen, so "My Reports" is not empty on
        #    a fresh install. The demo field officer gets the South zone's active work.
        added = seed_sample_incidents(db)
        print(f"Seeding sample incidents... {added} added")
        citizen = db.query(User).filter(User.email == "citizen@civicresolve.in").first()
        if citizen and not db.query(Incident).filter(Incident.reporter_id == citizen.id).first():
            samples = (
                db.query(Incident)
                .filter(Incident.reporter_id.is_(None), Incident.source.in_(["demo", bbmp_seed.SOURCE]))
                .order_by(Incident.created_at.desc() if bbmp_seed.already_imported(db) else Incident.id)
                .limit(5)
                .all()
            )
            for incident in samples:
                incident.reporter_id = citizen.id
                first = (
                    db.query(IncidentReport)
                    .filter(IncidentReport.incident_id == incident.id)
                    .order_by(IncidentReport.id)
                    .first()
                )
                if first and first.reporter_id is None:
                    first.reporter_id = citizen.id
            db.commit()
            print(f"Gave {len(samples)} sample incidents to {citizen.email}")
        handed = bbmp_seed.give_zone_to_officer(db)
        if handed:
            print(f"Gave {handed} {bbmp_seed.OFFICER_ZONE} zone incidents to the field officer")

        print("Database seeding completed successfully!")
    finally:
        db.close()

if __name__ == "__main__":
    seed_database()
