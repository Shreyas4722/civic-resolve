"""
CivicResolve RAG (Retrieval-Augmented Generation) layer
──────────────────────────────────────────────────────────────────
Indexes the civic knowledge base (categories, subcategories, FAQs,
helplines, training examples) into the shared Chroma vector DB
(app.ai.vector_store) and retrieves the most relevant chunks for a
user message.

100% free:
  - Chroma runs in-process (no server, no account).
  - Embeddings use Chroma's bundled all-MiniLM-L6-v2 ONNX model, run
    locally on CPU — no API key, no quota, no data leaves the server.
  - The knowledge collection is rebuilt on startup (the dataset is
    small), so it always matches the dataset file.

If chromadb is missing or the embedding model can't load, retrieval
returns [] and the assistant behaves exactly as before.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict, Iterator, List, Tuple

from app import taxonomy
from app.ai.engine import ai_engine
from app.ai import vector_store
from app.ai.vector_store import CHROMA_AVAILABLE as _CHROMA_AVAILABLE

logger = logging.getLogger(__name__)

COLLECTION_NAME = vector_store.KB_COLLECTION
# Cosine distance cut-off; chunks further away than this are not relevant enough to inject.
MAX_DISTANCE = 0.65
EMBED_BATCH_SIZE = 8

_lock = threading.Lock()
_collection = None
_status: Dict[str, Any] = {"ready": False, "chunks": 0, "reason": "Not indexed yet"}

# ── Chunking ──────────────────────────────────────────────────────────────────

BBMP_KNOWLEDGE = taxonomy.DATA_DIR / "bbmp_knowledge.md"
MAX_CHUNK_CHARS = 1200


def _bbmp_chunks() -> Iterator[Tuple[str, str, Dict[str, str]]]:
    """BBMP grievance statistics (app/data/bbmp/bbmp_knowledge.md), one chunk per section.

    A long section is split between its lines, and each part repeats the section heading
    so a retrieved part still says what its figures are about.
    """
    if not BBMP_KNOWLEDGE.exists():
        return
    text = BBMP_KNOWLEDGE.read_text(encoding="utf-8")
    intro, *sections = text.split("\n## ")
    source = next((l for l in intro.splitlines() if l.startswith("Source:")), "")
    for n, section in enumerate(sections):
        heading, _, body = section.partition("\n")
        parts, current = [], ""
        for line in body.strip().splitlines():
            if current and len(current) + len(line) > MAX_CHUNK_CHARS:
                parts.append(current)
                current = ""
            current += line + "\n"
        if current.strip():
            parts.append(current)
        for k, part in enumerate(parts):
            yield (
                f"bbmp:{n}:{k}",
                f"BBMP grievance statistics, {heading.strip()}:\n{part.strip()}\n{source}",
                {"type": "bbmp_stats", "section": heading.strip()},
            )


def _peak_months(c: Dict[str, Any]) -> str:
    """For example: 'Reports peak in Jul (2.3x an average month), Aug (2.5x).'"""
    cat = taxonomy.category(c.get("name", ""))
    pct = cat.get("seasonality_pct") if cat else None
    if not pct:
        return ""
    peaks = [(m, p / (100 / 12)) for m, p in zip(taxonomy.MONTHS, pct) if p / (100 / 12) >= 1.5]
    if not peaks:
        return ""
    listed = ", ".join(f"{m} ({f:.1f}x an average month)" for m, f in peaks)
    return f" In BBMP's history, reports peak in {listed}."


def _iter_chunks() -> Iterator[Tuple[str, str, Dict[str, str]]]:
    """Yield (id, text, metadata) for every knowledge item currently loaded in the engine."""
    yield from _bbmp_chunks()
    for c in ai_engine.categories:
        yield (
            f"cat:{c.get('id', c.get('name'))}",
            f"Category {c.get('name')}: handled by the {c.get('department')} department. "
            f"Default priority {c.get('default_priority')}, SLA {c.get('sla_hours')} hours. "
            f"{c.get('sla_description', '')}{_peak_months(c)}",
            {"type": "category", "category": str(c.get("name"))},
        )
        for s in c.get("subcategories", []):
            yield (
                f"sub:{c.get('id', c.get('name'))}:{s.get('name')}",
                f"{c.get('name')} > {s.get('name')}: severity {s.get('severity')}, "
                f"SLA {s.get('sla_hours')} hours, {c.get('department')} department. "
                f"Also described as: {', '.join(s.get('keywords', []))}.",
                {"type": "subcategory", "category": str(c.get("name"))},
            )

    for i, f in enumerate(ai_engine.faqs):
        yield (
            f"faq:{i}",
            f"Q: {f.get('question')}\nA: {f.get('answer')}",
            {"type": "faq"},
        )

    for i, h in enumerate(ai_engine.helplines):
        yield (
            f"helpline:{i}",
            f"Helpline {h.get('name')}: call {h.get('number')} "
            f"({'toll-free, ' if h.get('toll_free') else ''}{h.get('hours')}). Covers: {h.get('scope')}",
            {"type": "helpline"},
        )

    for i, t in enumerate(ai_engine.training_intents):
        if t.get("category"):
            yield (
                f"example:{i}",
                f"Example complaint \"{t.get('text')}\" is filed as {t.get('category')} "
                f"({t.get('department')} dept, {t.get('severity')} severity).",
                {"type": "example", "category": str(t.get("category"))},
            )

# ── Indexing ──────────────────────────────────────────────────────────────────

def reindex() -> Dict[str, Any]:
    """(Re)build the vector index from the engine's in-memory knowledge base."""
    global _collection
    if not _CHROMA_AVAILABLE:
        _status.update(ready=False, chunks=0, reason="chromadb not installed")
        return dict(_status)

    with _lock:
        try:
            collection = vector_store.reset_collection(COLLECTION_NAME)

            # De-duplicate ids (uploaded datasets may repeat names)
            chunks = {cid: (text, meta) for cid, text, meta in _iter_chunks()}
            ids = list(chunks)
            # Small batches keep peak RAM ~340MB so it fits Render's free 512MB instance
            for start in range(0, len(ids), EMBED_BATCH_SIZE):
                batch = ids[start:start + EMBED_BATCH_SIZE]
                collection.add(
                    ids=batch,
                    documents=[chunks[i][0] for i in batch],
                    metadatas=[chunks[i][1] for i in batch],
                )

            _collection = collection
            _status.update(ready=True, chunks=len(ids), reason="Ready")
            logger.info(f"✅ RAG index built with {len(ids)} chunks.")
        except Exception as e:
            _collection = None
            _status.update(ready=False, chunks=0, reason=f"Index build failed: {e}")
            logger.warning(f"RAG index build failed ({type(e).__name__}: {e}); retrieval disabled.")

    return dict(_status)

def reindex_in_background(then=None) -> None:
    """Build the index without blocking server startup (first run downloads the ~80MB model).

    `then` is an optional callable run in the same thread once the index is built.
    """
    def _run():
        reindex()
        if then is not None:
            try:
                then()
            except Exception as e:
                logger.warning(f"Post-index task failed ({type(e).__name__}: {e}).")

    threading.Thread(target=_run, name="rag-reindex", daemon=True).start()

# ── Retrieval ─────────────────────────────────────────────────────────────────

def retrieve(query: str, k: int = 5) -> List[Dict[str, Any]]:
    """Return up to k relevant chunks: [{"text", "type", "score"}], best first."""
    if _collection is None or not query.strip():
        return []
    try:
        res = _collection.query(query_texts=[query], n_results=min(k, _status["chunks"]))
    except Exception as e:
        logger.warning(f"RAG query failed: {e}")
        return []

    return [
        {"text": doc, "type": meta.get("type"), "score": round(1 - dist, 3)}
        for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0])
        if dist <= MAX_DISTANCE
    ]

def rag_status() -> Dict[str, Any]:
    return {**_status, **vector_store.store_status()}
