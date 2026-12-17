"""The assistant's LangChain RAG chain, run with a stand-in chat model."""

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.ai import llm


def test_chat_grounds_the_model_in_retrieved_data(client, citizen, monkeypatch):
    client.post("/api/v1/incidents", headers=citizen, json={
        "title": "No water supply since Monday",
        "description": "Our whole lane in Malleshwaram has had no water supply since Monday morning.",
        "category": "Water",
        "location": "8th Cross, Malleshwaram",
    })

    seen = {}

    def fake_model(prompt_value):
        seen["messages"] = prompt_value.to_messages()
        return AIMessage(content="Your lane's water outage is already on record.")

    monkeypatch.setattr(llm, "get_chat_model", lambda: RunnableLambda(fake_model))
    monkeypatch.setattr(llm, "model_info", lambda: {"provider": "test", "model": "fake-model"})

    res = client.post("/api/v1/ai/chat", headers=citizen, json={
        "message": "Our whole lane in Malleshwaram has had no water supply since Monday. Who handles water supply?",
        "history": [{"sender": "user", "text": "hello"}, {"sender": "assistant", "text": "Hi, how can I help?"}],
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reply"] == "Your lane's water outage is already on record."
    assert body["powered_by"] == "fake-model+rag"
    assert any(s["type"] == "complaint" for s in body["sources"]), body["sources"]
    assert any(s["type"] != "complaint" for s in body["sources"])

    messages = seen["messages"]
    assert messages[0].type == "system" and "CivicAI" in messages[0].content
    assert [m.type for m in messages[1:3]] == ["human", "ai"]          # history is passed through
    prompt = messages[-1].content
    assert "Retrieved civic knowledge" in prompt and "Water" in prompt
    assert "Malleshwaram" in prompt and "INC-" in prompt               # the stored complaint


def test_chat_falls_back_to_local_engine_without_a_key(client, citizen):
    res = client.post("/api/v1/ai/chat", headers=citizen, json={"message": "What is the SLA for a pothole?"})
    assert res.status_code == 200
    assert res.json()["reply"]
    status = client.get("/api/v1/ai/status").json()
    assert status["gemini_bridge"]["available"] is False
    assert status["active_model"] == "local-nlp-only"


def test_provider_choice(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "g" * 30)
    assert llm.choose_provider() == "gemini"
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-" + "o" * 30)
    assert llm.choose_provider() == "openai"
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    assert llm.choose_provider() == "gemini"

    # Both real model classes can be constructed from a key (no network call is made).
    for provider, expected in (("openai", "ChatOpenAI"), ("gemini", "ChatGoogleGenerativeAI")):
        monkeypatch.setattr(settings, "LLM_PROVIDER", provider)
        llm.reset_chat_model()
        assert type(llm.get_chat_model()).__name__ == expected
        assert llm.model_info()["provider"] == provider
    llm.reset_chat_model()
