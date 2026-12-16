"""
Assistant language model (LangChain)
──────────────────────────────────────────────────────────────────
Returns one LangChain chat model for the assistant, whichever provider is
configured:

  - NVIDIA Nemotron Ultra through an FCC (Free Claude Code) proxy server
                  when FCC_BASE_URL is set (settings.FCC_MODEL)
  - OpenAI GPT    when OPENAI_API_KEY is set  (settings.OPENAI_MODEL)
  - Google Gemini when GEMINI_API_KEY is set (settings.GEMINI_MODEL)

settings.LLM_PROVIDER can force one ("fcc", "openai" or "gemini"). With "auto",
FCC is used when its URL is set, then GPT, then Gemini. When none is configured
the function returns None and the assistant runs on the local engine.

FCC serves every model on an OpenAI-compatible /v1/chat/completions endpoint,
so the FCC provider uses LangChain's ChatOpenAI pointed at the FCC server.
"""

from __future__ import annotations

import logging
import os
import re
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


def _fcc_base_url() -> Optional[str]:
    """The FCC server's OpenAI-compatible base URL, ending in /v1, or None when unset."""
    url = (settings.FCC_BASE_URL or os.environ.get("FCC_BASE_URL") or "").strip().rstrip("/")
    if not url:
        return None
    return url if url.endswith("/v1") else url + "/v1"


def choose_provider() -> Optional[str]:
    """Which provider would be used right now, or None when no key is configured."""
    wanted = (settings.LLM_PROVIDER or "auto").lower()
    if wanted == "fcc":
        return "fcc" if _fcc_base_url() else None
    if wanted == "openai":
        return "openai" if _openai_key() else None
    if wanted == "gemini":
        return "gemini" if _gemini_key() else None
    if _fcc_base_url():
        return "fcc"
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
            _init_error = "No assistant model configured (FCC_BASE_URL, OPENAI_API_KEY or GEMINI_API_KEY)"
            return None
        try:
            if provider == "fcc":
                from langchain_openai import ChatOpenAI
                _model = ChatOpenAI(
                    model=settings.FCC_MODEL,
                    base_url=_fcc_base_url(),
                    api_key=settings.FCC_API_KEY or "freecc",
                    temperature=0.6,
                    max_tokens=settings.FCC_MAX_TOKENS,
                    timeout=settings.FCC_TIMEOUT_SECONDS,
                    max_retries=1,
                )
                _model_info = {"provider": "fcc", "model": settings.FCC_MODEL}
            elif provider == "openai":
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


_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_reasoning(text: str) -> str:
    """Remove a reasoning model's <think>...</think> text so only the answer reaches the user.

    Nemotron is a reasoning model. FCC normally returns its reasoning separately, but a
    provider can also put it inline in the reply; an unclosed <think> means the reply was
    cut off before the answer, which leaves nothing to show.
    """
    if not text:
        return ""
    text = _THINK_BLOCK.sub("", text)
    if re.search(r"<think>", text, re.IGNORECASE):
        text = re.split(r"<think>", text, flags=re.IGNORECASE)[0]
    return text.strip()
