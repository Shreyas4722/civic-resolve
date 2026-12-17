"""
Train the complaint classifier and save it for the app.

    pip install -r backend/requirements-train.txt
    python backend/scripts/train_classifier.py

Trains two text classifiers on app/data/bbmp/classifier_train.csv:

  category   which of BBMP's 40 complaint categories a complaint is
  priority   low / medium / high

Each is a linear SVM over TF-IDF features: character 2-5-grams (which cope with typos
and mixed Kannada/Hindi spelling) plus words and word pairs. scikit-learn is only needed
here: the trained weights are written to app/data/bbmp/classifier_model.npz and
app/ai/classifier.py runs them with numpy alone, so the server does not load
scikit-learn (about 160 MB of memory).

The confidence shown in the app comes from the SVM scores through a softmax whose
temperature is tuned on classifier_val.csv. classifier_test.csv is used only for the
accuracy figures written to app/data/bbmp/classifier_metrics.json.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import accuracy_score, f1_score
from sklearn.pipeline import make_pipeline, make_union
from sklearn.svm import LinearSVC

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.ai import classifier as runtime  # noqa: E402  (the numpy predictor, to check it)

DATA = BACKEND / "app" / "data" / "bbmp"


def read(split: str):
    with open(DATA / f"classifier_{split}.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return [r["text"] for r in rows], [r["label"] for r in rows], [r["priority"] for r in rows]


def make_model():
    # Must match the feature extraction in app/ai/classifier.py.
    chars = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=2)
    words = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True)
    return make_pipeline(make_union(chars, words), LinearSVC(C=0.5))


def best_temperature(scores: np.ndarray, classes, labels) -> float:
    """The softmax temperature that gives the lowest log loss on the validation set."""
    index = {c: i for i, c in enumerate(classes)}
    target = np.array([index[l] for l in labels])
    best = (float("inf"), 1.0)
    for t in np.linspace(0.05, 2.0, 40):
        z = scores / t
        z = z - z.max(axis=1, keepdims=True)
        logp = z - np.log(np.exp(z).sum(axis=1, keepdims=True))
        loss = -logp[np.arange(len(target)), target].mean()
        best = min(best, (loss, float(t)))
    return best[1]


def export(prefix: str, model, val_texts, val_labels, out: dict) -> None:
    union, svm = model.steps[0][1], model.steps[1][1]
    for name, vec in zip(("chars", "words"), (v for _, v in union.transformer_list)):
        vocab = sorted(vec.vocabulary_, key=vec.vocabulary_.get)
        out[f"{prefix}_{name}_vocab"] = np.frombuffer("\n".join(vocab).encode("utf-8"), dtype=np.uint8)
        out[f"{prefix}_{name}_idf"] = vec.idf_.astype(np.float32)
    out[f"{prefix}_coef"] = svm.coef_.astype(np.float32)
    out[f"{prefix}_intercept"] = svm.intercept_.astype(np.float32)
    out[f"{prefix}_classes"] = np.frombuffer("\n".join(svm.classes_).encode("utf-8"), dtype=np.uint8)
    temp = best_temperature(model.decision_function(val_texts), list(svm.classes_), val_labels)
    out[f"{prefix}_temperature"] = np.array([temp], dtype=np.float32)


def weakest(truth, predicted, n: int = 6):
    """The categories the model gets right least often on the test texts, and what it
    files them as instead."""
    by_label: dict = {}
    for t, p in zip(truth, predicted):
        by_label.setdefault(t, []).append(p)
    rows = []
    for label, preds in by_label.items():
        wrong = [p for p in preds if p != label]
        rows.append({
            "category": label,
            "accuracy": round(1 - len(wrong) / len(preds), 2),
            "test_texts": len(preds),
            "usually_mistaken_for": max(set(wrong), key=wrong.count) if wrong else None,
        })
    return sorted(rows, key=lambda r: r["accuracy"])[:n]


def main() -> None:
    train_x, train_cat, train_pri = read("train")
    val_x, val_cat, val_pri = read("val")
    test_x, test_cat, test_pri = read("test")

    cat_model = make_model().fit(train_x, train_cat)
    pri_model = make_model().fit(train_x, train_pri)

    arrays: dict = {}
    export("category", cat_model, val_x, val_cat, arrays)
    export("priority", pri_model, val_x, val_pri, arrays)
    np.savez_compressed(DATA / "classifier_model.npz", **arrays)

    # Measure the saved model exactly as the app runs it.
    runtime.reload()
    predictions = [runtime.predict(t) for t in test_x]
    taxonomy = json.loads((DATA / "taxonomy.json").read_text(encoding="utf-8"))
    dept = {c["key"]: c["department"] for c in taxonomy["categories"]}
    sk_cat = cat_model.predict(test_x)
    agree = sum(p["category"] == s for p, s in zip(predictions, sk_cat)) / len(test_x)

    pred_cat = [p["category"] for p in predictions]
    pred_pri = [p["priority"] for p in predictions]
    metrics = {
        "test_examples": len(test_x),
        "category_accuracy": round(accuracy_score(test_cat, pred_cat), 3),
        "category_macro_f1": round(f1_score(test_cat, pred_cat, average="macro"), 3),
        "department_accuracy": round(accuracy_score([dept[c] for c in test_cat], [dept[c] for c in pred_cat]), 3),
        "priority_accuracy": round(accuracy_score(test_pri, pred_pri), 3),
        "data_pack_baseline": {"category_accuracy": 0.67, "department_accuracy": 0.69, "priority_accuracy": 0.71},
        "weakest_categories": weakest(test_cat, pred_cat),
    }
    (DATA / "classifier_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps(metrics, indent=2))
    print(f"numpy predictor matches scikit-learn on {agree:.1%} of test texts")
    if agree < 0.999:
        sys.exit("The numpy predictor does not reproduce scikit-learn: check app/ai/classifier.py")


if __name__ == "__main__":
    main()
