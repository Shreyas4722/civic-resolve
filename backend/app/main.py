from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import engine, Base
from app.routers.auth import router as auth_router
from app.routers.users import router as users_router
from app.routers.ai import router as ai_router
from app.routers.incidents import router as incidents_router
# Import models so Base.metadata knows about them
from app.models import User, Department, Incident, IncidentReport
from app.ai import rag
from app.database import SessionLocal
from app.services import incidents as incident_service

def _sync_complaint_index():
    with SessionLocal() as db:
        incident_service.sync_vector_index(db)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure database tables exist
    Base.metadata.create_all(bind=engine)
    # Demo incidents, so a fresh database is not empty
    if settings.SEED_DEMO_INCIDENTS:
        with SessionLocal() as db:
            incident_service.seed_demo_incidents(db)
    # Build the knowledge index, then embed any stored reports that are missing from the
    # vector database. Runs in the background so startup is not blocked.
    rag.reindex_in_background(then=_sync_complaint_index)
    yield

app = FastAPI(
    title="CivicResolve Platform API",
    description="Distributed Municipal Incident Management Platform — auth, incidents, RAG assistant and the LangChain incident pipeline",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API Routers
app.include_router(auth_router, prefix="/api/v1")
app.include_router(users_router, prefix="/api/v1")
app.include_router(ai_router, prefix="/api/v1")
app.include_router(incidents_router, prefix="/api/v1")

@app.get("/", tags=["Health"])
def root():
    return {
        "platform": "CivicResolve",
        "status": "online",
        "version": "1.0.0",
        "docs": "/docs",
    }

@app.get("/api/health", tags=["Health"])
def health():
    return {"status": "healthy"}
