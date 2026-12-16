"""Geotagged incidents: the nearby query (PostGIS on PostgreSQL, Python on SQLite) and its use
in duplicate detection. Run against PostGIS with TEST_DATABASE_URL (see conftest.py)."""

import pytest
from sqlalchemy import text

from app.ai import complaint_index
from app.ai.pipeline import build_pipeline
from app.database import SessionLocal, engine
from app.services import geo

API = "/api/v1/incidents"
# Places outside the city, so other test modules' incidents never land near them.
NANDI_HILLS = (13.3702, 77.6835)
DEVANAHALLI = (13.2437, 77.7172)


def _report(client, headers, title, description, lat, lon):
    body = {"title": title, "description": description, "location": "Test area",
            "latitude": lat, "longitude": lon}
    res = client.post(API, json=body, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()


def test_haversine_matches_a_known_distance():
    # One degree of latitude on a 6371 km sphere is 111.195 km.
    assert geo.haversine_m(12.0, 77.6, 13.0, 77.6) == pytest.approx(111_195, abs=1)


def test_nearby_needs_a_login(client):
    assert client.get(f"{API}/nearby", params={"lat": 12.9, "lng": 77.6}).status_code == 401


@pytest.mark.parametrize("params", [{"lat": 95, "lng": 77.6}, {"lat": 12.9, "lng": 200},
                                    {"lat": 12.9, "lng": 77.6, "radius_m": 50_000}])
def test_nearby_rejects_bad_input(client, citizen, params):
    assert client.get(f"{API}/nearby", params=params, headers=citizen).status_code == 422


def test_demo_incidents_have_coordinates_and_are_found_nearby(client, citizen):
    res = client.get(f"{API}/nearby", params={"lat": 12.9177, "lng": 77.6238, "radius_m": 200},
                     headers=citizen)
    assert res.status_code == 200
    found = res.json()
    assert found and found[0]["location"] == "Silk Board Junction"
    assert found[0]["distance_m"] < 1


def test_nearby_is_sorted_and_limited_by_radius(client, citizen):
    lat, lon = NANDI_HILLS
    near = _report(client, citizen, "Streetlight not working at hill base",
                   "The lamp post at the hill base gate has been dark for a week.", lat, lon + 0.002)
    far = _report(client, citizen, "Garbage dumped beside the view point road",
                  "Piles of plastic bags dumped next to the view point road.", lat, lon + 0.008)
    res = client.get(f"{API}/nearby", params={"lat": lat, "lng": lon, "radius_m": 1500},
                     headers=citizen).json()
    codes = [r["id"] for r in res]
    assert codes[:2] == [near["incident"]["id"], far["incident"]["id"]]
    assert 200 < res[0]["distance_m"] < 230 and 850 < res[1]["distance_m"] < 880

    res = client.get(f"{API}/nearby", params={"lat": lat, "lng": lon, "radius_m": 500},
                     headers=citizen).json()
    assert [r["id"] for r in res] == [near["incident"]["id"]]


def test_nearby_filters_by_category_and_status(client, citizen, authority):
    lat, lon = DEVANAHALLI
    made = _report(client, citizen, "Deep pothole at the fort gate",
                   "A deep pothole has opened right at the fort gate on the main road.", lat, lon)
    code, category = made["incident"]["id"], made["incident"]["category"]
    point = {"lat": lat, "lng": lon, "radius_m": 100}

    same = client.get(f"{API}/nearby", params={**point, "category": category}, headers=citizen).json()
    other = client.get(f"{API}/nearby", params={**point, "category": "No Such Category"}, headers=citizen).json()
    assert [r["id"] for r in same] == [code] and other == []

    assert client.patch(f"{API}/{code}", json={"status": "Closed"}, headers=authority).status_code == 200
    assert client.get(f"{API}/nearby", params=point, headers=citizen).json() == []
    closed = client.get(f"{API}/nearby", params={**point, "include_closed": True}, headers=citizen).json()
    assert [r["id"] for r in closed] == [code]


def test_vector_search_can_be_limited_to_given_incidents(client):
    hits = complaint_index.search("pothole on the road", k=5, incident_codes=["INC-1042"])
    assert {h["incident_code"] for h in hits} == {"INC-1042"}
    assert complaint_index.search("pothole on the road", incident_codes=[]) == []


def test_duplicate_check_scores_incidents_the_radius_query_finds(client):
    """An incident returned by the nearby lookup is scored even if text search would not reach it."""
    calls = []

    def nearby(lat, lon, radius_m, category, exclude):
        calls.append((lat, lon, radius_m, category))
        return ["INC-1047"]  # the Silk Board waterlogging demo incident

    state = build_pipeline(nearby_lookup=nearby).invoke({
        "title": "Water standing on the road", "description": "Rain water is standing on the service road.",
        "location": "Silk Board Junction", "latitude": 12.9178, "longitude": 77.6239,
    })
    assert calls and calls[0][:2] == (12.9178, 77.6239)
    match = next(m for m in state["similar"] if m["incident_code"] == "INC-1047")
    assert match["distance_m"] is not None and match["distance_m"] < 20


def test_postgis_column_follows_the_coordinates(client):
    if engine.dialect.name != "postgresql":
        pytest.skip("PostGIS runs only on PostgreSQL; set TEST_DATABASE_URL to test it")
    with SessionLocal() as db:
        row = db.execute(text(
            "SELECT ST_Y(geog::geometry) AS lat, ST_X(geog::geometry) AS lon FROM incidents "
            "WHERE location = 'Silk Board Junction'")).one()
        assert (round(row.lat, 4), round(row.lon, 4)) == (12.9177, 77.6238)
        assert db.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = 'incidents_geog_idx'")).scalar() == 1
