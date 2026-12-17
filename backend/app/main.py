from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings, secret_key_problem, MIN_SECRET_KEY_LENGTH
from app.database import engine, Base, add_missing_columns, setup_postgis
from app.routers.auth import router as auth_router
from app.routers.users import router as users_router
from app.routers.ai import router as ai_router
from app.routers.incidents import router as incidents_router
from app.routers.wards import router as wards_router
# Import models so Base.metadata knows about them
from app.models import User, Department, Incident, IncidentReport
from app.ai import rag
from app.database import SessionLocal
from app.services import incidents as incident_service
from app.services import bbmp_seed
from app.services import wards as ward_service

def _sync_complaint_index():
    with SessionLocal() as db:
        incident_service.sync_vector_index(db)

def _check_secret_key():
    """Refuse to start with a missing or guessable SECRET_KEY: anyone who knows it can forge
    a login token for any account, including an authority account."""
    problem = secret_key_problem(settings.SECRET_KEY)
    if problem:
        raise RuntimeError(
            f"{problem} Set SECRET_KEY in backend/.env or the environment to a random value of at "
            f"least {MIN_SECRET_KEY_LENGTH} characters, for example the output of: "
            'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
        )

@asynccontextmanager
async def lifespan(app: FastAPI):
    _check_secret_key()
    # Ensure database tables exist, and add columns introduced after a database was created
    Base.metadata.create_all(bind=engine)
    add_missing_columns()
    setup_postgis()  # PostgreSQL only: PostGIS points and spatial indexes
    with SessionLocal() as db:
        ward_service.load_wards(db)
        incident_service.link_officers_by_name(db)
        incident_service.locate_demo_incidents(db)
        incident_service.rename_legacy_categories(db)
        bbmp_seed.give_zone_to_officer(db)
    # Demo incidents, so a fresh database is not empty
    if settings.SEED_DEMO_INCIDENTS:
        with SessionLocal() as db:
            incident_service.seed_sample_incidents(db)
    with SessionLocal() as db:
        ward_service.fill_missing_wards(db)  # incidents saved before wards existed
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
app.include_router(wards_router, prefix="/api/v1")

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
