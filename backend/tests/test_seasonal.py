"""Seasonal priority and the BBMP statistics in the assistant's knowledge base."""

import pytest

from app import taxonomy
from app.ai import rag
from app.ai.pipeline import run_pipeline, seasonal_severity
from app.config import settings


@pytest.fixture()
def seasons_on(monkeypatch):
    monkeypatch.setattr(settings, "SEASONAL_RAISE_FACTOR", 1.5)


def test_seasonal_factor_from_bbmp_history():
    assert taxonomy.seasonal_factor("Dengue case reported", 8) == pytest.approx(21.2 / (100 / 12))
    assert taxonomy.seasonal_factor("Garbage dump", 8) is None  # no monthly figures


def test_peak_month_raises_one_level(seasons_on):
    assert seasonal_severity("Pothole", "Medium", 8)[0] == "High"       # 1.6x in August
    assert seasonal_severity("Pothole", "Low", 8)[0] == "Medium"
    assert seasonal_severity("Fallen tree", "Medium", 5)[0] == "High"   # 2.8x in May


def test_no_raise_outside_the_peak_or_to_critical(seasons_on):
    assert seasonal_severity("Pothole", "Medium", 4) == ("Medium", "")   # April is quiet
    assert seasonal_severity("Dengue case reported", "High", 8) == ("High", "")  # never to Critical
    assert seasonal_severity("Garbage dump", "Low", 8) == ("Low", "")


def test_pipeline_records_why(client, seasons_on):
    report = {"title": "Pothole", "description": "Big pothole in the middle of the lane",
              "category": "Pothole", "severity": "Medium"}
    august = run_pipeline({**report, "month": 8})
    april = run_pipeline({**report, "month": 4})
    assert august["severity"] == "High" and april["severity"] == "Medium"
    assert "1.6x as common in Aug" in august["seasonal_note"]
    assert august["priority_score"] > april["priority_score"]
    assert any("raised from Medium to High" in s["summary"] for s in august["steps"])


def test_bbmp_statistics_are_in_the_knowledge_index(client):
    # The tests replace the embedding model with word matching, which cannot judge how well
    # a reworded question is answered, so this checks what is stored, not ranking.
    rag.reindex()
    stored = rag._collection.get(where={"type": "bbmp_stats"})["documents"]
    assert len(stored) >= 10
    assert any("Street Light Not Working" in d for d in stored)
    dengue = rag._collection.get(ids=["cat:dengue_case_reported"])["documents"][0]
    assert "peak in Jul" in dengue
