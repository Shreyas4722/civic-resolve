from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from typing import Generator
from app.config import settings

# For SQLite, check_same_thread=False is needed
connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def add_missing_columns() -> None:
    """Add columns that the models gained after a database was first created.

    create_all() only creates missing tables; it never changes an existing one. Until the
    project uses a migration tool, each new nullable column is listed here and added with
    ALTER TABLE, which works on both SQLite and PostgreSQL.
    """
    from sqlalchemy import inspect, text

    new_columns = {
        "incidents": {"officer_id": "INTEGER REFERENCES users(id)"},
    }
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if not inspector.has_table(table):
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
