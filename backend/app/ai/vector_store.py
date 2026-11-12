"""
CivicResolve vector database
──────────────────────────────────────────────────────────────────
One Chroma client shared by every collection:

  civic_kb    knowledge base chunks (categories, FAQs, helplines, examples)
  complaints  every citizen report, used for duplicate detection and for
              showing the assistant similar past complaints

settings.CHROMA_DIR decides where it lives. A folder path keeps the index on
disk across restarts. ":memory:" keeps it in RAM. If the folder cannot be
used, the store falls back to RAM so the API still starts.

Embeddings use Chroma's bundled all-MiniLM-L6-v2 ONNX model, run locally on
CPU. No API key is needed and no text leaves the server.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, Optional

from app.config import settings

logger = logging.getLogger(__name__)

try:
    import chromadb
    from chromadb.config import Settings as ChromaSettings
    from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False
    logger.warning("chromadb not installed; the vector database is disabled.")

KB_COLLECTION = "civic_kb"
COMPLAINTS_COLLECTION = "complaints"

_lock = threading.RLock()
_client = None
_mode = "disabled"
_embedding_function = None


def set_embedding_function(fn) -> None:
    """Swap the embedding model (used by the tests, which run without the ONNX download)."""
    global _embedding_function
    _embedding_function = fn


def embedding_function():
    global _embedding_function
    if _embedding_function is None:
        _embedding_function = DefaultEmbeddingFunction()
    return _embedding_function


def get_client():
    """Return the shared Chroma client, creating it on first use. None when chromadb is missing."""
    global _client, _mode
    if not CHROMA_AVAILABLE:
        return None
    with _lock:
        if _client is not None:
            return _client
        chroma_settings = ChromaSettings(anonymized_telemetry=False)
        path = (settings.CHROMA_DIR or "").strip()
        if path and path != ":memory:":
            try:
                os.makedirs(path, exist_ok=True)
                _client = chromadb.PersistentClient(path=path, settings=chroma_settings)
                _mode = "persistent"
                return _client
            except Exception as e:
                logger.warning(f"Could not open the vector database at {path} ({e}); using memory instead.")
        _client = chromadb.EphemeralClient(settings=chroma_settings)
        _mode = "in-memory"
        return _client


def get_collection(name: str):
    """Get or create a cosine-distance collection. None when the vector database is unavailable."""
    client = get_client()
    if client is None:
        return None
    return client.get_or_create_collection(
        name,
        embedding_function=embedding_function(),
        metadata={"hnsw:space": "cosine"},
    )


def reset_collection(name: str):
    """Drop and recreate a collection."""
    client = get_client()
    if client is None:
        return None
    with _lock:
        try:
            client.delete_collection(name)
        except Exception:
            pass
        return get_collection(name)


def reset_client() -> None:
    """Forget the client (tests only)."""
    global _client, _mode
    with _lock:
        _client = None
        _mode = "disabled"


def store_status() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "vector_db": f"chromadb ({_mode})",
        "embedding_model": "all-MiniLM-L6-v2 (local ONNX, free)",
        "collections": {},
    }
    client: Optional[Any] = _client
    if client is not None:
        for name in (KB_COLLECTION, COMPLAINTS_COLLECTION):
            try:
                info["collections"][name] = client.get_collection(name).count()
            except Exception:
                info["collections"][name] = 0
    return info
