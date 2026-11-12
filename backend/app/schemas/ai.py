from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class ChatMessage(BaseModel):
    sender: str  # "user" or "assistant"
    text: str

class ChatRequest(BaseModel):
    message: str
    history: Optional[List[Dict[str, Any]]] = Field(default_factory=list)
    draft: Optional[Dict[str, Any]] = None
    incidents_context: Optional[List[Dict[str, Any]]] = Field(default_factory=list)

class ChatResponse(BaseModel):
    reply: str
    intent: str
    action: Optional[str] = None
    draft: Optional[Dict[str, Any]] = None
    data: Optional[Dict[str, Any]] = None
    quick_replies: Optional[List[str]] = Field(default_factory=list)
    powered_by: Optional[str] = None
    sources: Optional[List[Dict[str, Any]]] = Field(default_factory=list)

class ClassifyRequest(BaseModel):
    text: str

class ClassifyResponse(BaseModel):
    title: str
    category: str
    subcategory: str
    department: str
    severity: str
    sla_hours: int
    location: Optional[str] = None
    confidence: float

class AIStatsResponse(BaseModel):
    dataset_name: str
    version: str
    categories_count: int
    subcategories_count: int
    faqs_count: int
    helplines_count: int
    training_samples_count: int
    engine: str
    status: str
