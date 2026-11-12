"""
Assistant language model (LangChain)
──────────────────────────────────────────────────────────────────
Returns one LangChain chat model for the assistant, whichever provider is
configured:

  - OpenAI GPT   when OPENAI_API_KEY is set  (settings.OPENAI_MODEL)
  - Google Gemini when GEMINI_API_KEY is set (settings.GEMINI_MODEL)

settings.LLM_PROVIDER can force one ("openai" or "gemini"). With "auto",
GPT is used when its key is present, otherwise Gemini. When no key is set
the function returns None and the assistant runs on the local engine.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, Optional

from app.config import settings

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_model = None
_model_info: Dict[str, Any] = {}
_init_error: Optional[str] = None


def _openai_key() -> Optional[str]:
    return settings.OPENAI_API_KEY or os.environ.get("OPENAI_API_KEY") or None


def _gemini_key() -> Optional[str]:
    return settings.GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY") or None


def choose_provider() -> Optional[str]:
    """Which provider would be used right now, or None when no key is configured."""
    wanted = (settings.LLM_PROVIDER or "auto").lower()
    if wanted == "openai":
        return "openai" if _openai_key() else None
    if wanted == "gemini":
        return "gemini" if _gemini_key() else None
    if _openai_key():
        return "openai"
    if _gemini_key():
        return "gemini"
    return None


def get_chat_model():
    """Return the cached LangChain chat model, or None when none can be created."""
    global _model, _model_info, _init_error
    with _lock:
        if _model is not None:
            return _model
        provider = choose_provider()
        if provider is None:
            _init_error = "No API key set (OPENAI_API_KEY or GEMINI_API_KEY)"
            return None
        try:
            if provider == "openai":
                from langchain_openai import ChatOpenAI
                _model = ChatOpenAI(
                    model=settings.OPENAI_MODEL,
                    api_key=_openai_key(),
                    temperature=0.7,
                    max_tokens=512,
                    timeout=30,
                    max_retries=1,
                )
                _model_info = {"provider": "openai", "model": settings.OPENAI_MODEL}
            else:
                from langchain_google_genai import ChatGoogleGenerativeAI
                _model = ChatGoogleGenerativeAI(
                    model=settings.GEMINI_MODEL,
                    google_api_key=_gemini_key(),
                    temperature=0.7,
                    top_p=0.9,
                    max_output_tokens=512,
                    timeout=30,
                    max_retries=1,
                )
                _model_info = {"provider": "gemini", "model": settings.GEMINI_MODEL}
            _init_error = None
            logger.info(f"✅ Assistant model ready ({_model_info['provider']}: {_model_info['model']}).")
        except Exception as e:
            _model = None
            _model_info = {}
            _init_error = f"{type(e).__name__}: {e}"
            logger.error(f"Assistant model init failed: {_init_error}")
        return _model


def reset_chat_model() -> None:
    """Forget the cached model (after a key or the dataset changes)."""
    global _model, _model_info, _init_error
    with _lock:
        _model = None
        _model_info = {}
        _init_error = None


def model_info() -> Dict[str, Any]:
    """{"provider", "model"} for the active model, or {} when there is none."""
    return dict(_model_info)


def init_error() -> Optional[str]:
    return _init_error
