from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional
import os

class Settings(BaseSettings):
    SECRET_KEY: str = "change-this-in-development-civicresolve-secret-key-2026"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    DATABASE_URL: str = "sqlite:///./civicresolve.db"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Assistant model. "auto" picks GPT when OPENAI_API_KEY is set, otherwise Gemini.
    LLM_PROVIDER: str = "auto"  # auto | openai | gemini
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"

    # Vector database. A folder path keeps the index on disk; ":memory:" keeps it in RAM only.
    CHROMA_DIR: str = "./chroma_data"

    # Insert the demo incidents into an empty database on startup.
    SEED_DEMO_INCIDENTS: bool = True

    # Duplicate detection: s = a*text + b*exp(-d/d0) + g*exp(-dt/tau), merge when s >= threshold
    DUP_WEIGHT_TEXT: float = 0.6
    DUP_WEIGHT_DISTANCE: float = 0.25
    DUP_WEIGHT_TIME: float = 0.15
    DUP_DISTANCE_SCALE_M: float = 300.0
    DUP_TIME_SCALE_HOURS: float = 72.0
    DUP_THRESHOLD: float = 0.72
    DUP_MIN_TEXT_SIMILARITY: float = 0.5
    DUP_MAX_DISTANCE_M: float = 1500.0  # reports further apart than this are never merged

    # Priority score: P = w1*severity + w2*criticality + w3*reports + w4*equity (scaled to 0-100)
    PRI_WEIGHT_SEVERITY: float = 0.7
    PRI_WEIGHT_CRITICALITY: float = 0.15
    PRI_WEIGHT_REPORTS: float = 0.1
    PRI_WEIGHT_EQUITY: float = 0.05

    @property
    def cors_origins_list(self) -> List[str]:
        origins = [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]
        return [
            origin if origin.startswith(("http://", "https://")) else f"https://{origin}"
            for origin in origins
        ]

    model_config = SettingsConfigDict(
        env_file=os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()
