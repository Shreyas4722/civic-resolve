"""The chat's location step: button labels are never taken as the location."""
import pytest

from app.ai.engine import ai_engine

DRAFT = {"cat": "Pothole", "dept": "Roads and Infrastructure", "sev": "High", "loc": "", "title": "Pothole"}


@pytest.mark.parametrize("label", ["Add Location", "add location", "Change Location", " Pick location "])
def test_location_button_is_not_a_location(label):
    for draft in (DRAFT, {**DRAFT, "loc": "Silk Board", "lat": 12.91, "lng": 77.62}):
        res = ai_engine.process_chat(message=label, active_draft=draft, incidents_context=[])
        assert res["action"] == "draft_incident"
        assert res["draft"]["loc"] == ""          # asks for a place instead of recording the label
        assert "lat" not in res["draft"]
        assert "Where is the problem" in res["reply"]


def test_typed_location_is_recorded():
    res = ai_engine.process_chat(message="5th Cross Koramangala", active_draft=DRAFT, incidents_context=[])
    assert res["draft"]["loc"]
    assert "location" not in res["draft"]["loc"].lower()


def test_submit_keeps_picked_coordinates():
    draft = {**DRAFT, "loc": "Forum Mall, Koramangala", "lat": 12.9346, "lng": 77.6113}
    res = ai_engine.process_chat(message="Submit Report", active_draft=draft, incidents_context=[])
    assert res["action"] == "submit_incident"
    assert (res["draft"]["lat"], res["draft"]["lng"]) == (12.9346, 77.6113)
