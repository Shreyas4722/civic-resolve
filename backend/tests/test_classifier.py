"""The trained complaint classifier (app/ai/classifier.py)."""

import csv
import json

import pytest

from app import taxonomy
from app.ai import classifier
from app.ai.engine import ai_engine

DATA = classifier.MODEL_PATH.parent


def test_model_is_present_and_loads():
    assert classifier.available()


@pytest.mark.parametrize("text, category, department", [
    ("Huge pothole on 80 feet road Koramangala, bikes are falling", "Pothole", "Roads and Infrastructure"),
    ("street light not working near the bus stop since a week", "Streetlight not working", "Electrical"),
    ("A street dog bit my son near the park this morning", "Dog bite", "Animal Husbandry"),
    ("People keep dumping garbage at the roadside corner, it has become a black spot", "Garbage dump", "Solid Waste Management"),
])
def test_clear_complaints(text, category, department):
    out = ai_engine.classify_grievance(text)
    assert out["category"] == category
    assert out["department"] == department
    assert 0 < out["confidence"] <= 1


def test_danger_words_raise_severity_to_critical():
    out = ai_engine.classify_grievance("Live wire hanging from the pole near the school gate")
    assert out["department"] == "Electrical"
    assert out["severity"] == "Critical"


def test_accuracy_on_held_out_texts():
    # Recomputed here from the saved model, so a bad retrain fails the tests.
    with open(DATA / "classifier_test.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    right = sum(classifier.predict(r["text"])["category"] == r["label"] for r in rows)
    accuracy = right / len(rows)
    assert accuracy >= 0.67, accuracy  # the data pack's baseline
    saved = json.loads((DATA / "classifier_metrics.json").read_text())
    assert abs(saved["category_accuracy"] - accuracy) < 0.002


def test_every_predicted_label_is_a_known_category():
    model = classifier._models()["category"]
    assert {taxonomy.category(c)["key"] for c in model.classes} == {c["key"] for c in taxonomy.categories()}


def test_status_endpoint_reports_the_classifier(client):
    status = client.get("/api/v1/ai/status").json()["classifier"]
    assert status["loaded"] is True
    assert status["test_metrics"]["category_accuracy"] >= 0.67
