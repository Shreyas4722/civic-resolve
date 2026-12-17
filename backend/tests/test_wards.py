"""BBMP wards (app/services/wards.py) and the ward on each incident."""

import csv
import random

from app.services import wards
from app.services.geo import haversine_m

API = "/api/v1/wards"

with open(wards.WARDS_CSV, encoding="utf-8", newline="") as f:
    CSV_WARDS = list(csv.DictReader(f))


def test_all_wards_are_loaded(client):
    res = client.get(API)
    assert res.status_code == 200
    body = res.json()
    assert len(body) == 243
    assert body[0]["ward_no"] == 1 and body[0]["name"] == CSV_WARDS[0]["ward_name"]


def test_locate_a_ward_centre(client):
    w = CSV_WARDS[100]
    res = client.get(f"{API}/locate", params={"lat": w["lat"], "lon": w["lon"]}).json()
    assert res["ward_no"] == int(w["ward_no"])
    assert res["zone"] == w["zone"]


def test_point_outside_bbmp_has_no_ward(client):
    # Mysuru, about 130 km away
    assert client.get(f"{API}/locate", params={"lat": 12.30, "lon": 76.64}).json() is None


def test_database_search_matches_plain_distance(client):
    """The PostGIS search (or the SQLite fallback) picks the ward a direct
    distance calculation picks."""
    from app.database import SessionLocal

    rng = random.Random(7)
    with SessionLocal() as db:
        for _ in range(25):
            lat, lon = rng.uniform(12.85, 13.10), rng.uniform(77.50, 77.72)
            expected = min(CSV_WARDS, key=lambda w: haversine_m(lat, lon, float(w["lat"]), float(w["lon"])))
            assert wards.nearest_ward(db, lat, lon).ward_no == int(expected["ward_no"])


def test_new_report_gets_its_ward(client, citizen):
    w = CSV_WARDS[42]
    res = client.post("/api/v1/incidents", headers=citizen, json={
        "title": "Streetlight not working",
        "description": "The streetlight at the corner has been off for a week.",
        "location": "Corner of 3rd Cross",
        "latitude": float(w["lat"]) + 0.001, "longitude": float(w["lon"]) + 0.001,
    })
    assert res.status_code == 201, res.text
    inc = res.json()["incident"]
    assert inc["ward_no"] == int(w["ward_no"])
    assert inc["ward"] == w["ward_name"] and inc["zone"] == w["zone"]


def test_demo_incidents_have_wards(client, citizen):
    demo = {f"INC-{n}" for n in range(1042, 1050)}
    located = [i for i in client.get("/api/v1/incidents", headers=citizen).json() if i["id"] in demo]
    assert len(located) == 8
    missing = [(i["id"], i["location"]) for i in located if not i["ward"] or not i["zone"]]
    assert not missing, missing
