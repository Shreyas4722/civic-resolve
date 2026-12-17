import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker
from typing import Generator
from app.config import settings

logger = logging.getLogger(__name__)


def normalise_database_url(url: str) -> str:
    """Use the psycopg 3 driver for PostgreSQL URLs written without one.

    Hosts such as Render and Heroku hand out postgres:// or postgresql:// URLs; SQLAlchemy
    would pick psycopg2 for those, which is not installed.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


DATABASE_URL = normalise_database_url(settings.DATABASE_URL)

# For SQLite, check_same_thread=False is needed
connect_args = {}
if DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=not DATABASE_URL.startswith("sqlite"),
    echo=False,
)


def uses_postgis() -> bool:
    """True when the database is PostgreSQL, where locations are stored and searched with PostGIS."""
    return engine.dialect.name == "postgresql"

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def add_missing_columns() -> None:
    """Add columns that the models gained after a database was first created.

    create_all() only creates missing tables; it never changes an existing one. Until the
    project uses a migration tool, each new nullable column is listed here and added with
    ALTER TABLE, which works on both SQLite and PostgreSQL.
    """
    import warnings

    from sqlalchemy import exc, inspect, text

    new_columns = {
        "incidents": {
            "officer_id": "INTEGER REFERENCES users(id)",
            "ward_no": "INTEGER",
            "ward": "VARCHAR(100)",
            "zone": "VARCHAR(60)",
            "source": "VARCHAR(30)",
        },
    }
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if not inspector.has_table(table):
                continue
            with warnings.catch_warnings():
                # SQLAlchemy does not know PostGIS's geography type and warns about the
                # `geog` column; only the column names are needed here.
                warnings.filterwarnings("ignore", "Did not recognize type", exc.SAWarning)
                existing = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        # Indexes for columns added above (create_all names them the same way).
        for table, column in (("incidents", "ward_no"), ("incidents", "zone")):
            if inspector.has_table(table):
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})"))


# Tables whose rows carry latitude/longitude, and so get a PostGIS point.
GEO_TABLES = ("incidents", "incident_reports", "wards")


def setup_postgis() -> None:
    """On PostgreSQL: enable PostGIS and give each geotagged table a `geog` point with a GIST index.

    `geog` is a generated column computed from latitude and longitude, so the application
    keeps writing plain numbers and the database keeps the point in step. It is
    geography(Point, 4326): WGS 84, the system GPS and Google Maps use, with distances in
    metres. SQLite has no PostGIS; there the app measures distance in Python instead.
    """
    if not uses_postgis():
        return
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        for table in GEO_TABLES:
            conn.execute(text(
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS geog geography(Point, 4326) "
                "GENERATED ALWAYS AS (CASE WHEN latitude IS NULL OR longitude IS NULL THEN NULL "
                "ELSE ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)::geography END) STORED"
            ))
            conn.execute(text(f"CREATE INDEX IF NOT EXISTS {table}_geog_idx ON {table} USING GIST (geog)"))
    logger.info("PostGIS ready: geography points and GIST indexes on %s.", ", ".join(GEO_TABLES))


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
