from app.database import engine, SessionLocal, Base
from app.models.user import User, UserRole
from app.models.department import Department
from app.models.incident import Incident, IncidentReport
from app.services.incidents import seed_demo_incidents
from app.core.security import hash_password

def seed_database():
    print("Creating tables if they do not exist...")
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()
    try:
        # 1. Seed Departments
        departments_data = [
            ("Roads", "RDS", "Road maintenance, potholes, and street damage"),
            ("Solid Waste", "SWD", "Waste collection, garbage overflow, and public sanitation"),
            ("Electricity", "ELE", "Streetlights, wiring, and electrical infrastructure"),
            ("Water Supply", "WTR", "Pipeline leakage, water quality, and supply faults"),
            ("Storm Drains", "STM", "Drain blockage, urban flooding, and stormwater management"),
        ]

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

        # 3. Seed demo incidents and give the first five to the demo citizen,
        #    so "My Reports" is not empty on a fresh install.
        added = seed_demo_incidents(db)
        print(f"Seeding demo incidents... {added} added")
        citizen = db.query(User).filter(User.email == "citizen@civicresolve.in").first()
        if citizen:
            demo = (
                db.query(Incident)
                .filter(Incident.reporter_id.is_(None), Incident.code.in_(
                    ["INC-1042", "INC-1043", "INC-1044", "INC-1045", "INC-1046"]
                ))
                .all()
            )
            for incident in demo:
                incident.reporter_id = citizen.id
                db.query(IncidentReport).filter(
                    IncidentReport.incident_id == incident.id,
                    IncidentReport.reporter_id.is_(None),
                ).update({"reporter_id": citizen.id})
            db.commit()

        print("Database seeding completed successfully!")
    finally:
        db.close()

if __name__ == "__main__":
    seed_database()
