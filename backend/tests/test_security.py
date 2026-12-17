"""Access rules: who may call the AI admin endpoints, the chat, and update incidents."""

import pytest

from app.config import secret_key_problem
from app.main import _check_secret_key
from app.config import settings

API = "/api/v1/incidents"


# ── SECRET_KEY ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("key, ok", [
    ("", False),
    (None, False),
    ("change-this-in-development-civicresolve-secret-key-2026", False),  # published in the repo
    ("too-short", False),
    ("x" * 31, False),
    ("x" * 32, True),
    ("a-long-random-value-generated-for-this-server-only-123", True),
])
def test_secret_key_rules(key, ok):
    assert (secret_key_problem(key) is None) is ok


def test_server_refuses_to_start_without_a_safe_secret_key(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "")
    with pytest.raises(RuntimeError, match="SECRET_KEY is not set"):
        _check_secret_key()
    monkeypatch.setattr(settings, "SECRET_KEY", "change-this-in-development-civicresolve-secret-key-2026")
    with pytest.raises(RuntimeError, match="published"):
        _check_secret_key()


# ── AI endpoints ──────────────────────────────────────────────────────────────

def test_chat_needs_a_login(client, citizen):
    body = {"message": "How do I report a pothole?"}
    assert client.post("/api/v1/ai/chat", json=body).status_code == 401
    assert client.post("/api/v1/ai/chat", json=body, headers=citizen).status_code == 200


@pytest.mark.parametrize("who, expected", [(None, 401), ("citizen", 403), ("officer", 403)])
def test_only_authorities_can_set_the_model_key(client, citizen, officer, who, expected):
    headers = {"citizen": citizen, "officer": officer}.get(who)
    res = client.post("/api/v1/ai/key", json={"api_key": "x" * 39}, headers=headers)
    assert res.status_code == expected


@pytest.mark.parametrize("who, expected", [(None, 401), ("citizen", 403), ("officer", 403)])
def test_only_authorities_can_upload_knowledge(client, citizen, officer, who, expected):
    headers = {"citizen": citizen, "officer": officer}.get(who)
    files = {"file": ("faq.csv", b"question,answer\nWho fixes potholes?,Nobody ever\n", "text/csv")}
    res = client.post("/api/v1/ai/dataset/upload", files=files, headers=headers)
    assert res.status_code == expected


def test_authority_can_upload_knowledge(client, authority):
    files = {"file": ("faq.csv", b"question,answer\nWhere do I report a broken bench?,Use the Report Issue page\n", "text/csv")}
    res = client.post("/api/v1/ai/dataset/upload", files=files, headers=authority)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "success"


# ── Field officers ────────────────────────────────────────────────────────────

# Distinct problems in distinct places, so none of them is merged into another as a duplicate.
_PLACES = iter([
    ("Broken bench in the park", "The wooden bench slats are broken and nails stick out", "Cubbon Park east gate", 12.9763, 77.5929),
    ("Fallen signboard", "A shop signboard fell on the footpath and blocks walkers", "Commercial Street", 12.9822, 77.6083),
    ("Leaking public tap", "Public tap leaks all day and the lane is muddy", "Malleshwaram 8th Cross", 13.0035, 77.5709),
    ("Dead tree trunk", "A dry trunk leans over the parked cars", "Basavanagudi Bull Temple Road", 12.9426, 77.5683),
    ("Broken drain grate", "The iron drain grate is broken and a wheel got stuck", "Whitefield main road", 12.9698, 77.7500),
    ("Overflowing sewer", "Sewer water flows over the road near the bus stop", "Hebbal flyover service road", 13.0358, 77.5970),
    ("Damaged speed breaker", "Speed breaker paint is gone and bikes skid at night", "Banashankari 2nd Stage", 12.9255, 77.5468),
    ("Exposed cable pit", "Telephone cable pit is open with no cover", "Yelahanka New Town", 13.1007, 77.5963),
    ("Fallen streetlight pole", "A streetlight pole fell across the footpath", "Rajajinagar 4th Block", 12.9915, 77.5520),
    ("Burst water pipe", "A water pipe burst and water is gushing onto the road", "Koramangala 5th Block", 12.9352, 77.6245),
])


def _new_incident(client, citizen, _label=None):
    title, description, location, lat, lon = next(_PLACES)
    body = {"title": title, "description": description, "location": location, "latitude": lat, "longitude": lon}
    res = client.post(API, json=body, headers=citizen)
    assert res.status_code == 201, res.text
    assert res.json()["merged"] is False, "test incidents must not merge into each other"
    return res.json()["incident"]["id"]


def test_officer_cannot_update_an_incident_not_assigned_to_them(client, citizen, officer):
    code = _new_incident(client, citizen, "Open manhole near the bakery")
    res = client.patch(f"{API}/{code}", json={"status": "In Progress"}, headers=officer)
    assert res.status_code == 403
    assert "not assigned to you" in res.json()["detail"]


def test_officer_can_update_status_once_assigned_by_name(client, citizen, authority, officer):
    code = _new_incident(client, citizen, "Open manhole near the temple")
    # The authority UI assigns officers by name; it links to the account named "Officer".
    res = client.patch(f"{API}/{code}", json={"officer": "Officer", "status": "Assigned"}, headers=authority)
    assert res.status_code == 200, res.text
    assert res.json()["officer_id"] is not None

    res = client.patch(f"{API}/{code}", json={"status": "In Progress", "message": "Work started"}, headers=officer)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "In Progress"


@pytest.mark.parametrize("change", [
    {"officer": "Someone Else"},
    {"department": "Roads and Infrastructure"},
    {"severity": "Low"},
    {"status": "Resolved", "severity": "Low"},
])
def test_officer_cannot_reassign_or_reprioritise(client, citizen, authority, officer, change):
    code = _new_incident(client, citizen, "Open manhole near the school gate")
    assert client.patch(f"{API}/{code}", json={"officer": "Officer"}, headers=authority).status_code == 200
    res = client.patch(f"{API}/{code}", json=change, headers=officer)
    assert res.status_code == 403
    assert "only change the status" in res.json()["detail"]


def test_unmatched_officer_name_links_no_account(client, citizen, authority, officer):
    code = _new_incident(client, citizen, "Open manhole near the park")
    res = client.patch(f"{API}/{code}", json={"officer": "Rahul Verma"}, headers=authority)
    assert res.status_code == 200
    assert res.json()["officer"] == "Rahul Verma" and res.json()["officer_id"] is None
    assert client.patch(f"{API}/{code}", json={"status": "Resolved"}, headers=officer).status_code == 403


def test_assigning_an_unknown_officer_id_is_rejected(client, citizen, authority):
    code = _new_incident(client, citizen, "Open manhole near the bus depot")
    res = client.patch(f"{API}/{code}", json={"officer_id": 999999}, headers=authority)
    assert res.status_code == 400


def test_citizens_still_cannot_update_incidents(client, citizen):
    code = _new_incident(client, citizen, "Open manhole near the market")
    assert client.patch(f"{API}/{code}", json={"status": "Resolved"}, headers=citizen).status_code == 403
