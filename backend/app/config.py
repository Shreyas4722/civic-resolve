from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional
import os

class Settings(BaseSettings):
    # Signs every login token. Must be set to a long random value; the server refuses to start
    # without one (see secret_key_problem below).
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    DATABASE_URL: str = "sqlite:///./civicresolve.db"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Assistant model. "auto" picks FCC (Nemotron) when FCC_BASE_URL is set, then GPT when
    # OPENAI_API_KEY is set, then Gemini.
    LLM_PROVIDER: str = "auto"  # auto | fcc | openai | gemini
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"

    # NVIDIA Nemotron Ultra through a Free Claude Code (FCC) proxy server (fcc-server).
    # FCC_BASE_URL is the FCC server, e.g. http://127.0.0.1:8082 ("/v1" is added when missing).
    # FCC_API_KEY is FCC's proxy token (ANTHROPIC_AUTH_TOKEN in FCC, "freecc" by default);
    # FCC ignores it unless Proxy Authentication is enabled there.
    FCC_BASE_URL: Optional[str] = None
    FCC_API_KEY: str = "freecc"
    FCC_MODEL: str = "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
    FCC_MAX_TOKENS: int = 1024
    FCC_TIMEOUT_SECONDS: float = 120.0

    # Vector database. A folder path keeps the index on disk; ":memory:" keeps it in RAM only.
    CHROMA_DIR: str = "./chroma_data"

    # Fill an empty database with sample incidents on startup.
    SEED_DEMO_INCIDENTS: bool = True
    # Which sample incidents: "bbmp" (552 incidents from the BBMP sample data, spread over
    # Bengaluru's wards) or "demo" (the original 8).
    SEED_DATASET: str = "bbmp"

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
    # Raise severity one level (never to Critical) when a complaint arrives in a month where
    # its category is reported at least this many times more than in an average month
    # (BBMP history: dengue in July-August, fallen trees in May, potholes in August).
    SEASONAL_RAISE_FACTOR: float = 1.5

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

# Values that have been published in this repository, so anyone could sign tokens with them.
_PUBLIC_SECRET_KEYS = {"change-this-in-development-civicresolve-secret-key-2026"}
MIN_SECRET_KEY_LENGTH = 32


def secret_key_problem(key: Optional[str]) -> Optional[str]:
    """Why this SECRET_KEY is unsafe, or None when it is fine."""
    if not key:
        return "SECRET_KEY is not set."
    if key in _PUBLIC_SECRET_KEYS:
        return "SECRET_KEY is the example value published in this repository."
    if len(key) < MIN_SECRET_KEY_LENGTH:
        return f"SECRET_KEY is shorter than {MIN_SECRET_KEY_LENGTH} characters."
    return None


settings = Settings()
