"""End-to-end checks of the incident API, the vector database and the LangChain pipeline."""

from app.ai import complaint_index, rag
from app.ai.pipeline import build_pipeline, duplicate_score, priority_score

API = "/api/v1/incidents"

POTHOLE = {
    "title": "Deep pothole near Forum Mall",
    "description": "There is a deep pothole on Hosur Road near Forum Mall. Two bikes skidded today.",
    "category": "Pothole",
    "severity": "High",
    "location": "Hosur Road, Koramangala",
    "latitude": 12.9346,
    "longitude": 77.6113,
}


def test_demo_incidents_are_seeded_and_indexed(client, citizen):
    res = client.get(API, headers=citizen)
    assert res.status_code == 200
    ids = {i["id"] for i in res.json()}
    assert {"INC-1042", "INC-1049"} <= ids
    assert complaint_index.count() >= 8


def test_requires_login(client):
    assert client.get(API).status_code == 401
    assert client.post(API, json=POTHOLE).status_code == 401


def test_new_report_opens_an_incident(client, citizen):
    res = client.post(API, json=POTHOLE, headers=citizen)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["merged"] is False
    inc = body["incident"]
    assert inc["category"] == "Pothole"
    assert inc["department"] == "Roads and Infrastructure"
    assert inc["status"] == "Pending"
    assert inc["report_count"] == 1
    assert inc["mine"] is True
    assert [s["step"] for s in body["analysis"]["steps"]] == [
        "classify", "check_duplicates", "prioritize", "route",
    ]
    POTHOLE["_id"] = inc["id"]
    POTHOLE["_score"] = inc["priority_score"]


def test_repeat_report_is_merged(client, citizen):
    repeat = {
        "title": "Pothole on Hosur Road near Forum Mall",
        "description": "Deep pothole on Hosur Road near Forum Mall, bikes are skidding.",
        "category": "Pothole",
        "location": "Hosur Road, Koramangala",
        "latitude": 12.9347,
        "longitude": 77.6114,
    }
    before = len(client.get(API, headers=citizen).json())
    res = client.post(API, json=repeat, headers=citizen)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["merged"] is True
    assert body["analysis"]["duplicate_of"] == POTHOLE["_id"]
    assert body["incident"]["id"] == POTHOLE["_id"]
    assert body["incident"]["report_count"] == 2
    assert body["incident"]["priority_score"] >= POTHOLE["_score"]
    assert len(client.get(API, headers=citizen).json()) == before  # no second ticket


def test_same_words_far_away_is_not_merged(client, citizen):
    far = {**{k: v for k, v in POTHOLE.items() if not k.startswith("_")},
           "location": "Hosur Road, Electronic City", "latitude": 12.8452, "longitude": 77.6602}
    body = client.post(API, json=far, headers=citizen).json()
    assert body["merged"] is False
    assert body["incident"]["id"] != POTHOLE["_id"]


def test_different_problem_is_not_merged(client, citizen):
    other = {
        "title": "Streetlight not working",
        "description": "The streetlight outside the park gate has been dark for a week.",
        "location": "Hosur Road, Koramangala",
        "latitude": 12.9346,
        "longitude": 77.6113,
    }
    body = client.post(API, json=other, headers=citizen).json()
    assert body["merged"] is False
    assert body["incident"]["category"] == "Streetlight not working"
    assert body["incident"]["department"] == "Electrical"


def test_analyse_saves_nothing(client, citizen):
    before = len(client.get(API, headers=citizen).json())
    res = client.post(f"{API}/analyse", json={"description": "Garbage dump overflowing near the market"}, headers=citizen)
    assert res.status_code == 200
    assert res.json()["department"] == "Solid Waste Management"
    assert len(client.get(API, headers=citizen).json()) == before


def test_closed_incident_is_not_a_merge_target(client, citizen, authority):
    code = POTHOLE["_id"]
    assert client.patch(f"{API}/{code}", json={"status": "Resolved"}, headers=citizen).status_code == 403
    res = client.patch(f"{API}/{code}", json={"status": "Resolved", "message": "Status changed to Resolved"}, headers=authority)
    assert res.status_code == 200
    assert res.json()["status"] == "Resolved"
    assert res.json()["history"][-1][1] == "Status changed to Resolved"

    again = {k: v for k, v in POTHOLE.items() if not k.startswith("_")}
    body = client.post(API, json=again, headers=citizen).json()
    assert body["merged"] is False
    assert body["incident"]["id"] != code


def test_similar_endpoint_uses_the_vector_database(client, citizen):
    res = client.get(f"{API}/{POTHOLE['_id']}/similar", headers=citizen)
    assert res.status_code == 200
    assert res.json(), "expected at least one similar incident"
    assert all(m["incident_code"] != POTHOLE["_id"] for m in res.json())


def test_knowledge_retrieval(client):
    hits = rag.retrieve("pothole on the main road")
    assert hits and any("Pothole" in h["text"] for h in hits)
    status = client.get("/api/v1/ai/status").json()
    assert status["rag"]["vector_db"] == "chromadb (persistent)"
    assert status["rag"]["collections"]["complaints"] >= 8


def test_pipeline_is_a_langchain_chain():
    from langchain_core.runnables import Runnable
    chain = build_pipeline()
    assert isinstance(chain, Runnable)
    out = chain.invoke({"title": "", "description": "Live wire hanging from the pole near the school"})
    assert out["severity"] == "Critical"
    assert out["department"] == "Electrical"
    assert out["criticality"] == 1.0


def test_score_formulas():
    assert duplicate_score(1.0, 0.0, 0.0) == 1.0
    assert duplicate_score(0.9, 20.0, 1.0) > duplicate_score(0.9, 5000.0, 1.0)
    assert duplicate_score(0.9, 20.0, 1.0) > duplicate_score(0.9, 20.0, 500.0)
    assert priority_score("Critical", 0, 1) > priority_score("High", 0, 1) > priority_score("Low", 0, 1)
    assert priority_score("High", 0, 5) > priority_score("High", 0, 1)
    assert priority_score("Critical", 1, 50, 1) == 100
