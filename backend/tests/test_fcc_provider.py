"""Nemotron Ultra through an FCC (Free Claude Code) proxy, tested against a stand-in FCC server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.ai import llm
from app.config import settings


class _FakeFCC(BaseHTTPRequestHandler):
    """Answers POST /v1/chat/completions the way FCC does, and records each request."""

    requests = []
    reply = "<think>The user asks about water.</think>Your lane's outage is already reported as INC-1050."

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        payload = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": type(self).reply},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def fcc_server(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _FakeFCC)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _FakeFCC.requests = []
    monkeypatch.setattr(settings, "FCC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(settings, "FCC_API_KEY", "test-proxy-token")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    llm.reset_chat_model()
    yield _FakeFCC
    server.shutdown()
    llm.reset_chat_model()


def test_auto_picks_fcc_when_its_url_is_set(monkeypatch):
    monkeypatch.setattr(settings, "FCC_BASE_URL", "http://fcc.local:8082/")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "auto")
    assert llm.choose_provider() == "fcc"
    assert llm._fcc_base_url() == "http://fcc.local:8082/v1"

    monkeypatch.setattr(settings, "FCC_BASE_URL", "http://fcc.local:8082/v1")
    assert llm._fcc_base_url() == "http://fcc.local:8082/v1"

    monkeypatch.setattr(settings, "FCC_BASE_URL", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "fcc")
    assert llm.choose_provider() is None


def test_chat_is_answered_by_nemotron_through_fcc(client, citizen, fcc_server):
    res = client.post("/api/v1/ai/chat", headers=citizen, json={
        "message": "Why has the whole lane in Malleshwaram had no water supply since Monday?",
        "history": [],
    })
    assert res.status_code == 200, res.text
    body = res.json()

    # The reasoning text is removed; only the answer reaches the citizen.
    assert body["reply"] == "Your lane's outage is already reported as INC-1050."
    assert body["powered_by"].startswith(settings.FCC_MODEL)

    assert len(fcc_server.requests) == 1
    sent = fcc_server.requests[0]
    assert sent["path"] == "/v1/chat/completions"
    assert sent["auth"] == "Bearer test-proxy-token"
    assert sent["body"]["model"] == "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"
    assert sent["body"]["messages"][0]["role"] == "system"
    assert "Malleshwaram" in sent["body"]["messages"][-1]["content"]


def test_status_reports_the_fcc_model(client, citizen, fcc_server):
    status = client.get("/api/v1/ai/status").json()
    bridge = status["gemini_bridge"]
    assert bridge["available"] is True
    assert bridge["provider"] == "fcc"
    assert bridge["model"] == settings.FCC_MODEL


def test_falls_back_to_local_engine_when_fcc_is_down(client, citizen, monkeypatch):
    monkeypatch.setattr(settings, "FCC_BASE_URL", "http://127.0.0.1:9")  # nothing listens here
    monkeypatch.setattr(settings, "FCC_TIMEOUT_SECONDS", 3.0)
    llm.reset_chat_model()
    try:
        res = client.post("/api/v1/ai/chat", headers=citizen, json={
            "message": "Why has the whole lane in Malleshwaram had no water supply since Monday?",
        })
        assert res.status_code == 200
        assert res.json()["powered_by"] == "local-fallback"
    finally:
        llm.reset_chat_model()


@pytest.mark.parametrize("raw, clean", [
    ("<think>plan</think>\nAnswer.", "Answer."),
    ("Answer.", "Answer."),
    ("<THINK>a</THINK>B<think>c</think>", "B"),
    ("<think>cut off before the answer", ""),
    ("", ""),
])
def test_strip_reasoning(raw, clean):
    assert llm.strip_reasoning(raw) == clean
