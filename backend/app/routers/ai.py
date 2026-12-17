import json
import csv
import io
import os
import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from pydantic import BaseModel

from app.ai.engine import ai_engine
from app.ai.gemini_bridge import hybrid_chat, gemini_status, reset_gemini_client
from app.ai import classifier, rag
from app.config import settings
from app.core.deps import get_current_user
from app.core.rbac import require_authority
from app.schemas.ai import (
    ChatRequest,
    ChatResponse,
    ClassifyRequest,
    ClassifyResponse,
    AIStatsResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["AI Engine & Chatbot"])


# ── Schemas ─────────────────────────────────────────────────────────────────

class SetApiKeyRequest(BaseModel):
    api_key: str

class SetApiKeyResponse(BaseModel):
    success: bool
    message: str
    gemini_status: dict


# ── Chat (Hybrid: Gemini + Local) ────────────────────────────────────────────

@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Conversational civic assistant — powered by Gemini Flash + RAG + local NLP fallback",
    # Signed-in users only: each message can call a paid or rate-limited model.
    dependencies=[Depends(get_current_user)],
)
async def chat_endpoint(req: ChatRequest):
    """
    Hybrid chat pipeline:
    1. Local NLP handles structured intents (tracking, drafting, helplines, SLA).
    2. Gemini Flash (grounded with RAG-retrieved knowledge) handles everything else for natural, empathetic conversation.
    Falls back to local engine if Gemini is unavailable or rate-limited.
    """
    if not req.message or not req.message.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message cannot be empty.",
        )

    result = await hybrid_chat(
        message=req.message,
        history=req.history or [],
        draft=req.draft,
        incidents_context=req.incidents_context or [],
    )

    return ChatResponse(
        reply=result.get("reply", ""),
        intent=result.get("intent", "general"),
        action=result.get("action"),
        draft=result.get("draft"),
        data=result.get("data"),
        quick_replies=result.get("quick_replies", []),
        powered_by=result.get("powered_by"),
        sources=result.get("sources", []),
    )


# ── Classify ─────────────────────────────────────────────────────────────────

@router.post(
    "/classify",
    response_model=ClassifyResponse,
    summary="Zero-shot classify a grievance into category, department, severity, and SLA",
)
def classify_endpoint(req: ClassifyRequest):
    if not req.text or not req.text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Text cannot be empty.",
        )
    res = ai_engine.classify_grievance(req.text)
    return ClassifyResponse(
        title=res["title"],
        category=res["category"],
        subcategory=res["subcategory"],
        department=res["department"],
        severity=res["severity"],
        sla_hours=res["sla_hours"],
        location=res.get("location"),
        confidence=res["confidence"],
    )


# ── Stats ─────────────────────────────────────────────────────────────────────

@router.get(
    "/stats",
    response_model=AIStatsResponse,
    summary="Local NLP engine statistics and knowledge base size",
)
def stats_endpoint():
    return ai_engine.get_stats()


# ── Full status (local + Gemini) ──────────────────────────────────────────────

@router.get(
    "/status",
    summary="Full AI stack status: local engine + Gemini bridge health check",
)
def full_status_endpoint():
    local = ai_engine.get_stats()
    gem   = gemini_status()
    return {
        "local_engine": {
            "status":              local["status"],
            "engine":              local["engine"],
            "categories":          local["categories_count"],
            "subcategories":       local["subcategories_count"],
            "faqs":                local["faqs_count"],
            "helplines":           local["helplines_count"],
            "training_samples":    local["training_samples_count"],
        },
        "classifier": classifier.status(),
        "gemini_bridge": gem,
        "rag": rag.rag_status(),
        "active_model": gem.get("model") if gem["available"] else "local-nlp-only",
        "hybrid_mode":  gem["available"],
    }


# ── Set / update Gemini API key at runtime ────────────────────────────────────

@router.post(
    "/key",
    response_model=SetApiKeyResponse,
    summary="Set or update the Gemini API key at runtime (also persists to .env). Authority only",
    dependencies=[Depends(require_authority)],
)
def set_api_key_endpoint(req: SetApiKeyRequest):
    """
    Accepts the Gemini API key, writes it to the backend .env file,
    updates the in-process settings, and reinitialises the Gemini client.
    """
    key = req.api_key.strip()
    if not key or len(key) < 20:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid API key. It should be at least 20 characters.",
        )

    # Update in-process setting immediately
    settings.GEMINI_API_KEY = key
    os.environ["GEMINI_API_KEY"] = key

    # Persist to .env file
    env_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))), ".env"
    )
    try:
        if os.path.exists(env_path):
            with open(env_path, "r") as f:
                lines = f.readlines()
            updated = False
            new_lines = []
            for line in lines:
                if line.startswith("GEMINI_API_KEY="):
                    new_lines.append(f"GEMINI_API_KEY={key}\n")
                    updated = True
                else:
                    new_lines.append(line)
            if not updated:
                new_lines.append(f"\nGEMINI_API_KEY={key}\n")
            with open(env_path, "w") as f:
                f.writelines(new_lines)
        else:
            with open(env_path, "w") as f:
                f.write(f"GEMINI_API_KEY={key}\n")
    except Exception as e:
        logger.warning(f"Could not persist API key to .env: {e}")

    # Force re-initialise the Gemini model with the new key
    reset_gemini_client()

    gem = gemini_status()
    return SetApiKeyResponse(
        success=gem["available"],
        message="Gemini connected ✅" if gem["available"] else f"Key saved but model init failed: {gem.get('reason')}",
        gemini_status=gem,
    )


# ── Knowledge base ────────────────────────────────────────────────────────────

@router.get(
    "/knowledge",
    summary="Browse the civic knowledge base (categories, helplines, FAQs)",
)
def knowledge_endpoint(query: str = ""):
    if query:
        faq          = ai_engine.search_faqs(query)
        helpline     = ai_engine.search_helpline(query)
        classification = ai_engine.classify_grievance(query)
        return {
            "query":            query,
            "faq_match":        faq,
            "helpline_match":   helpline,
            "classification":   classification,
            "semantic_matches": rag.retrieve(query),
        }
    return {
        "metadata":  ai_engine.data.get("metadata", {}),
        "categories": ai_engine.categories,
        "helplines":  ai_engine.helplines,
        "faqs":       ai_engine.faqs,
    }


# ── Custom dataset upload ─────────────────────────────────────────────────────

def _refresh_knowledge():
    """Re-embed the knowledge base and rebuild Gemini's system prompt after new data arrives."""
    rag.reindex_in_background()
    reset_gemini_client()


@router.post(
    "/dataset/upload",
    summary="Hot-ingest a custom JSON or CSV dataset into the local AI knowledge base. Authority only",
    # Uploaded text becomes what the assistant tells citizens, so only authorities may add it.
    dependencies=[Depends(require_authority)],
)
async def upload_dataset_endpoint(file: UploadFile = File(...)):
    content  = await file.read()
    filename = file.filename or ""

    if filename.endswith(".json"):
        try:
            custom_data = json.loads(content.decode("utf-8"))
            stats = ai_engine.load_custom_dataset(custom_data)
            _refresh_knowledge()
            return {
                "status":        "success",
                "message":       f"Ingested '{filename}' into AI knowledge base.",
                "updated_stats": stats,
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"JSON parse error: {e}")

    elif filename.endswith(".csv"):
        try:
            reader = csv.DictReader(io.StringIO(content.decode("utf-8", errors="ignore")))
            faqs = []
            for row in reader:
                q = row.get("question") or row.get("query") or row.get("issue")
                a = row.get("answer") or row.get("resolution") or row.get("sla")
                if q and a:
                    faqs.append({
                        "question": q,
                        "answer":   a,
                        "keywords": [w.strip() for w in q.split() if len(w) > 3],
                    })
            stats = ai_engine.load_custom_dataset({"citizen_charter_faqs": faqs})
            _refresh_knowledge()
            return {
                "status":        "success",
                "message":       f"Parsed {len(faqs)} entries from '{filename}'.",
                "updated_stats": stats,
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"CSV parse error: {e}")

    else:
        raise HTTPException(status_code=400, detail="Only .json or .csv files are supported.")
