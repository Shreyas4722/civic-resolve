"""
Test setup. The tests use a temporary SQLite file and a temporary vector database, and
replace the ONNX embedding model with a small word-hashing one so they run offline.
"""

import hashlib
import math
import os
import re
import sys
import tempfile

_tmp = tempfile.mkdtemp(prefix="civicresolve-tests-")
# Set TEST_DATABASE_URL to run the suite against PostgreSQL + PostGIS instead, e.g.
#   TEST_DATABASE_URL=postgresql+psycopg://civic:civic@127.0.0.1:5432/civic_test
# The tests empty that database first, so never point it at one whose data you need.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db"
os.environ["CHROMA_DIR"] = f"{_tmp}/chroma"
os.environ["GEMINI_API_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""
os.environ["FCC_BASE_URL"] = ""
os.environ["SECRET_KEY"] = "test-only-secret-key-0123456789abcdefghijklmnop"
# The tests are written around the eight small demo incidents; the BBMP sample data has
# its own tests (test_bbmp_seed.py) in a separate database.
os.environ["SEED_DATASET"] = "demo"
# Seasonal priority depends on today's date; test_seasonal.py turns it on with a fixed month.
os.environ["SEASONAL_RAISE_FACTOR"] = "1000"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from chromadb import Documents, EmbeddingFunction, Embeddings  # noqa: E402

from app.ai import vector_store  # noqa: E402

_STOP = {"the", "a", "an", "is", "on", "in", "at", "of", "and", "to", "near", "there", "it", "has", "for", "my"}


class HashEmbedding(EmbeddingFunction):
    """Bag-of-words vectors: texts that share words get a high cosine similarity."""

    DIM = 512

    def __init__(self):
        pass

    def __call__(self, input: Documents) -> Embeddings:
        vectors = []
        for text in input:
            vec = [0.0] * self.DIM
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                if word in _STOP:
                    continue
                vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.DIM] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors

    @staticmethod
    def name() -> str:
        return "hash-test"

    def get_config(self):
        return {}

    @staticmethod
    def build_from_config(config):
        return HashEmbedding()


vector_store.set_embedding_function(HashEmbedding())


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.ai import rag
    from app.database import SessionLocal
    from app.main import app
    from app.seed import seed_database
    from app.services import incidents as incident_service

    from app.database import Base, engine

    if engine.dialect.name == "postgresql":
        Base.metadata.drop_all(bind=engine)  # start from empty tables, as the SQLite file does
    with TestClient(app) as c:
        seed_database()
        # Startup indexes in a background thread; do it again here so the tests don't race it.
        rag.reindex()
        with SessionLocal() as db:
            incident_service.sync_vector_index(db)
        yield c


def _login(client, email, password):
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture(scope="session")
def citizen(client):
    return _login(client, "citizen@civicresolve.in", "Citizen@123")


@pytest.fixture(scope="session")
def authority(client):
    return _login(client, "authority@civicresolve.in", "Authority@123")


@pytest.fixture(scope="session")
def officer(client):
    return _login(client, "officer@civicresolve.in", "Officer@123")
