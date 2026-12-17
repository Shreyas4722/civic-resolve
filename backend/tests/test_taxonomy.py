"""The BBMP category and department list (app/taxonomy.py)."""

from app import taxonomy

API = "/api/v1/incidents"


def test_forty_categories_eleven_departments():
    cats, depts = taxonomy.categories(), taxonomy.departments()
    assert len(cats) == 40
    assert len(depts) == 11
    dept_names = {d["name"] for d in depts}
    # every category belongs to a known department, and every department has a category
    assert {c["department"] for c in cats} == dept_names
    assert len({c["key"] for c in cats}) == 40 and len({c["name"] for c in cats}) == 40
    for c in cats:
        assert c["priority"] in {"low", "medium", "high"}
        assert c["sla_hours"] > 0


def test_lookup_by_name_key_and_old_name():
    assert taxonomy.category("Pothole")["key"] == "pothole"
    assert taxonomy.category("pothole")["name"] == "Pothole"
    assert taxonomy.department_for("Pothole") == "Roads and Infrastructure"
    # the app's original categories still resolve, to their BBMP equivalent
    assert taxonomy.category("Road Damage")["name"] == "Pothole"
    assert taxonomy.department_for("Streetlight") == "Electrical"
    assert taxonomy.category("not a category") is None


def test_old_incidents_are_renamed(client, authority):
    from app.database import SessionLocal
    from app.models.incident import Incident
    from app.services import incidents as incident_service

    with SessionLocal() as db:
        db.add(Incident(code="INC-OLD1", title="Old pothole", description="Old style record",
                        category="Road Damage", department="Roads", history=[]))
        db.commit()
        assert incident_service.rename_legacy_categories(db) == 1
        assert incident_service.rename_legacy_categories(db) == 0  # nothing left to rename

    inc = client.get(f"{API}/INC-OLD1", headers=authority).json()
    assert inc["category"] == "Pothole"
    assert inc["department"] == "Roads and Infrastructure"
    assert "renamed from Road Damage" in inc["history"][-1][1]


def test_frontend_copy_matches():
    """The frontend reads CivicResolve/src/data/taxonomy.json; it must equal the backend's."""
    frontend = taxonomy.TAXONOMY_PATH.parents[3].parent / "CivicResolve" / "src" / "data" / "taxonomy.json"
    assert frontend.read_text(encoding="utf-8") == taxonomy.TAXONOMY_PATH.read_text(encoding="utf-8"), (
        "Copy backend/app/data/bbmp/taxonomy.json to CivicResolve/src/data/taxonomy.json"
    )
