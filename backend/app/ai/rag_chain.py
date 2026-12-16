"""
CivicResolve RAG chain (LangChain)
──────────────────────────────────────────────────────────────────
The assistant's retrieval-augmented generation, written as one LangChain
chain:

    retrieve  →  build prompt  →  chat model  →  text

Retrieval reads two collections of the vector database:

  - civic_kb     SLAs, departments, helplines and citizen charter answers
  - complaints   earlier citizen reports similar to the message

The retrieved text is placed in the prompt with the instruction to prefer it,
so answers about timelines and departments come from stored data and the
assistant can point to an existing report instead of inviting a repeat.
"""

from __future__ import annotations

from typing import Any, Dict, List

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import Runnable, RunnableLambda, RunnablePassthrough

from app.ai import complaint_index, llm, rag

# A stored complaint is only shown to the model when it is at least this similar.
MIN_COMPLAINT_SIMILARITY = 0.45

PROMPT = ChatPromptTemplate.from_messages([
    ("system", "{system_prompt}"),
    MessagesPlaceholder("history"),
    (
        "human",
        "{question}{draft_note}\n\n"
        "[Retrieved civic knowledge most relevant to this message. Prefer these facts for SLAs, "
        "departments and helplines:\n{knowledge}]\n\n"
        "[Similar complaints already on record. If one matches, tell the citizen it is already "
        "reported and give its ID instead of asking them to file again:\n{similar_complaints}]\n\n"
        "[Current incident registry snapshot for tracking queries:\n{incidents}]",
    ),
])


def retrieve_step(inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Fetch knowledge chunks and similar complaints for the question."""
    question = inputs["question"]
    return {
        "knowledge": rag.retrieve(question),
        "complaints": [
            c for c in complaint_index.search(question, k=3)
            if c["similarity"] >= MIN_COMPLAINT_SIMILARITY
        ],
    }


def _format_knowledge(inputs: Dict[str, Any]) -> str:
    chunks = inputs["retrieved"]["knowledge"]
    return "\n---\n".join(c["text"] for c in chunks) or "No specific match in the knowledge base."


def _format_complaints(inputs: Dict[str, Any]) -> str:
    complaints = inputs["retrieved"]["complaints"]
    if not complaints:
        return "None found."
    return "\n".join(
        f"• {c['incident_code']} ({c.get('category')}, {c.get('status')}): {c['text']}"
        for c in complaints
    )


def to_messages(history: List[Dict[str, Any]], limit: int = 8) -> List[BaseMessage]:
    """Convert the chat history sent by the frontend into LangChain messages."""
    messages: List[BaseMessage] = []
    for turn in history[-limit:]:
        text = turn.get("text") or ""
        if not text:
            continue
        messages.append(HumanMessage(text) if turn.get("sender") == "user" else AIMessage(text))
    return messages


def build_rag_chain(chat_model) -> Runnable:
    """Return a chain that maps the inputs below to {"answer", "retrieved"}.

    Inputs: question, system_prompt, history (LangChain messages), draft_note, incidents.
    """
    generate = PROMPT | chat_model | StrOutputParser() | RunnableLambda(llm.strip_reasoning)
    return (
        RunnablePassthrough.assign(retrieved=RunnableLambda(retrieve_step).with_config(run_name="retrieve"))
        | RunnablePassthrough.assign(
            knowledge=RunnableLambda(_format_knowledge),
            similar_complaints=RunnableLambda(_format_complaints),
        )
        | RunnablePassthrough.assign(answer=generate.with_config(run_name="generate"))
        | RunnableLambda(lambda x: {"answer": x["answer"], "retrieved": x["retrieved"]})
    ).with_config(run_name="rag_chain")


def sources_of(retrieved: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A short list of what the answer was grounded on, for the API response."""
    sources = [
        {"type": c.get("type") or "knowledge", "score": c.get("score"), "text": c["text"][:160]}
        for c in retrieved.get("knowledge", [])
    ]
    sources += [
        {"type": "complaint", "incident": c["incident_code"], "score": c["similarity"], "text": c["text"][:160]}
        for c in retrieved.get("complaints", [])
    ]
    return sources
