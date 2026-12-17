"""
The complaint classifier: which of BBMP's 40 categories a complaint is, and its priority.

The model is trained by scripts/train_classifier.py (linear SVMs over TF-IDF character
and word n-grams) and saved to app/data/bbmp/classifier_model.npz. This module runs it
with numpy alone, reproducing scikit-learn's feature extraction, so the server does not
need scikit-learn. Accuracy on held-out texts is in app/data/bbmp/classifier_metrics.json.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

logger = logging.getLogger(__name__)

MODEL_PATH = Path(__file__).resolve().parents[1] / "data" / "bbmp" / "classifier_model.npz"
METRICS_PATH = MODEL_PATH.with_name("classifier_metrics.json")

# The same text splitting scikit-learn's TfidfVectorizer uses by default.
_WHITESPACE = re.compile(r"\s\s+")
_TOKEN = re.compile(r"(?u)\b\w\w+\b")


def _char_ngrams(text: str, low: int = 2, high: int = 5) -> List[str]:
    """Character n-grams inside each word, padded with a space (analyzer="char_wb")."""
    grams: List[str] = []
    for word in _WHITESPACE.sub(" ", text.lower()).split():
        word = f" {word} "
        for n in range(low, high + 1):
            grams.extend(word[i:i + n] for i in range(max(1, len(word) - n + 1)))
            if len(word) <= n:
                break  # the whole word is one gram; longer grams would repeat it
    return grams


def _word_ngrams(text: str) -> List[str]:
    """Words of two or more letters, and pairs of neighbouring words."""
    words = _TOKEN.findall(text.lower())
    return words + [f"{a} {b}" for a, b in zip(words, words[1:])]


def _strings(array: np.ndarray) -> List[str]:
    return bytes(array).decode("utf-8").split("\n")


class _Model:
    """One saved linear model: two TF-IDF vocabularies, weights and class names."""

    def __init__(self, data, prefix: str):
        self.parts = []
        for name, grams in (("chars", _char_ngrams), ("words", _word_ngrams)):
            vocab = {g: i for i, g in enumerate(_strings(data[f"{prefix}_{name}_vocab"]))}
            self.parts.append((grams, vocab, data[f"{prefix}_{name}_idf"]))
        self.coef = data[f"{prefix}_coef"]
        self.intercept = data[f"{prefix}_intercept"]
        self.classes = _strings(data[f"{prefix}_classes"])
        self.temperature = float(data[f"{prefix}_temperature"][0])
        self.width = sum(len(v) for _, v, _ in self.parts)

    def scores(self, text: str) -> np.ndarray:
        # TF-IDF with sublinear term frequency, each part scaled to unit length, side by side.
        x = np.zeros(self.width, dtype=np.float32)
        offset = 0
        for grams, vocab, idf in self.parts:
            counts = Counter(vocab[g] for g in grams(text) if g in vocab)
            if counts:
                idx = np.fromiter(counts, dtype=np.int64)
                val = np.array([1.0 + math.log(c) for c in counts.values()], dtype=np.float32) * idf[idx]
                x[offset + idx] = val / np.linalg.norm(val)
            offset += len(vocab)
        return self.coef @ x + self.intercept

    def predict(self, text: str) -> Dict[str, Any]:
        s = self.scores(text)
        z = s / self.temperature
        p = np.exp(z - z.max())
        p /= p.sum()
        order = np.argsort(-p)
        return {
            "label": self.classes[order[0]],
            "confidence": float(p[order[0]]),
            "alternatives": [(self.classes[i], round(float(p[i]), 3)) for i in order[1:3]],
        }


@lru_cache(maxsize=1)
def _models() -> Optional[Dict[str, _Model]]:
    if not MODEL_PATH.exists():
        logger.warning(f"No classifier model at {MODEL_PATH}; run scripts/train_classifier.py.")
        return None
    with np.load(MODEL_PATH, allow_pickle=False) as data:
        return {"category": _Model(data, "category"), "priority": _Model(data, "priority")}


def reload() -> None:
    """Forget the loaded model, so the next prediction reads the file again."""
    _models.cache_clear()


def available() -> bool:
    return _models() is not None


def status() -> Dict[str, Any]:
    """Whether the model is loaded, and its accuracy on the held-out test texts."""
    metrics = json.loads(METRICS_PATH.read_text()) if METRICS_PATH.exists() else None
    return {
        "loaded": available(),
        "model": "linear SVM over TF-IDF character and word n-grams" if available() else "keyword matching",
        "test_metrics": metrics,
    }


def predict(text: str) -> Optional[Dict[str, Any]]:
    """Category key, priority (low/medium/high) and their confidence (0-1), or None
    when no model has been trained."""
    models = _models()
    if models is None or not text.strip():
        return None
    cat, pri = models["category"].predict(text), models["priority"].predict(text)
    return {
        "category": cat["label"],
        "confidence": cat["confidence"],
        "alternatives": cat["alternatives"],
        "priority": pri["label"],
        "priority_confidence": pri["confidence"],
    }
