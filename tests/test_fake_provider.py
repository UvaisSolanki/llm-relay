import json

from fastapi.testclient import TestClient

from fake_provider import main


def test_streamed_and_complete_answers_match(monkeypatch):
    monkeypatch.setattr(main, "WORD_DELAY_S", 0)
    client = TestClient(main.app)
    body = {"model": "m", "messages": [{"role": "user", "content": "Explain a circuit breaker"}]}
    full = client.post("/v1/chat/completions", json=body).json()
    lines = client.post("/v1/chat/completions", json={**body, "stream": True}).text.splitlines()
    chunks = [json.loads(line[6:]) for line in lines if line and not line.endswith("[DONE]")]
    text = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks if c["choices"])
    assert text == full["choices"][0]["message"]["content"]
    assert "fuse box" in text and "\n\n1. " in text
    assert chunks[-1]["usage"] == full["usage"]
