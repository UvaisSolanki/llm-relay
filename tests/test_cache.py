import httpx
import pytest

from app.cache import SemanticCache, cacheable_answer
from app.main import app
from tests.helpers import chunk, stream
from tests.test_api import api, ask, logged, new_key, providers  # noqa: F401

# Fake embeddings: the first two mean the same thing, the third does not.
VECTORS = {"capital of france?": [1.0, 0.0], "france's capital?": [1.0, 0.1], "hi": [0.0, 1.0]}


def embed(text):
    return VECTORS[text] + [0.0] * 382


@pytest.fixture
def cached_api(api):  # noqa: F811
    app.state.cache = SemanticCache(app.state.store.pool, embed, threshold=0.95)
    return api


def paris(_):
    message = {"role": "assistant", "content": "Paris"}
    choice = {"index": 0, "message": message, "finish_reason": "stop"}
    usage = {"prompt_tokens": 5, "completion_tokens": 1}
    return httpx.Response(200, json={"choices": [choice], "usage": usage})


def question(text, system=None):
    history = [{"role": "system", "content": system}] if system else []
    return {"messages": [*history, {"role": "user", "content": text}]}


def test_similar_question_is_served_from_cache_for_free(cached_api):
    calls = providers(cached_api, paris)
    name, headers = new_key(cached_api)
    headers["x-relay-cache"] = "on"
    ask(cached_api, headers, **question("capital of france?"))
    spent, _ = logged(cached_api, name)  # also waits for the answer to be saved

    hit = ask(cached_api, headers, **question("france's capital?"))
    assert hit.headers["x-relay-provider"] == "cache"
    assert hit.json()["choices"][0]["message"]["content"] == "Paris"
    streamed = ask(cached_api, headers, stream=True, **question("france's capital?"))
    assert "Paris" in streamed.text and streamed.text.endswith("[DONE]\n\n")
    assert len(calls) == 1

    after, rows = logged(cached_api, name)
    assert after == spent and [r["status"] for r in rows] == ["cached", "cached", "ok"]


def test_what_must_not_hit(cached_api):
    calls = providers(cached_api, paris)
    name, headers = new_key(cached_api)
    on = {**headers, "x-relay-cache": "on"}
    ask(cached_api, on, **question("capital of france?"))
    logged(cached_api, name)

    other_key = {**new_key(cached_api)[1], "x-relay-cache": "on"}
    ask(cached_api, other_key, **question("capital of france?"))
    ask(cached_api, headers, **question("capital of france?"))  # didn't opt in
    ask(cached_api, on, **question("hi"))  # different meaning
    ask(cached_api, on, **question("capital of france?", system="Answer in French"))
    ask(cached_api, on, temperature=2, **question("capital of france?"))
    assert len(calls) == 6


def test_streamed_answers_are_cached_only_when_complete(cached_api):
    name, headers = new_key(cached_api)
    headers["x-relay-cache"] = "on"
    calls = providers(cached_api, lambda _: stream(chunk("Par")))  # cut off
    ask(cached_api, headers, stream=True, **question("capital of france?"))
    logged(cached_api, name)
    done = [chunk("Par"), chunk("is"), chunk(finish="stop"), "[DONE]"]
    calls = providers(cached_api, lambda _: stream(*done))
    ask(cached_api, headers, stream=True, **question("capital of france?"))
    logged(cached_api, name)
    assert len(calls) == 1
    hit = ask(cached_api, headers, **question("capital of france?"))
    assert hit.json()["choices"][0]["message"]["content"] == "Paris"


def test_truncated_and_tool_answers_are_not_cacheable():
    message = {"content": "half an ans"}
    assert not cacheable_answer({"choices": [{"message": message, "finish_reason": "length"}]})
    tool = {"content": "x", "tool_calls": [{}]}
    assert not cacheable_answer({"choices": [{"message": tool, "finish_reason": "stop"}]})
