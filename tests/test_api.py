"""The whole app with real Postgres and Redis. Only the providers are mocked."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import COMPLETION, ROLE, chunk, client_for, good_stream, stream

ADMIN = {"authorization": "Bearer test-admin"}


@pytest.fixture
def api(database):
    with TestClient(app) as client:
        yield client


def providers(api, alpha, beta=lambda _: httpx.Response(503)):
    app.state.relay.client, calls = client_for({"alpha": alpha, "beta": beta})
    return calls


def new_key(api, rpm=1000, budget_usd=1.0):
    name = uuid.uuid4().hex
    key = api.portal.call(app.state.store.create_key, name, rpm, budget_usd)
    return name, {"authorization": f"Bearer {key}"}


def ask(api, headers, **extra):
    body = {"model": "demo", "messages": [{"role": "user", "content": "hi"}], **extra}
    return api.post("/v1/chat/completions", headers=headers, json=body)


def logged(api, name):
    async def drain_and_read():
        import asyncio

        await asyncio.gather(*app.state.background)
        spent = await app.state.store.pool.fetchval(
            """SELECT u.spent_nanos FROM key_usage u JOIN api_keys k ON k.id = u.key_id
               WHERE k.name = $1""",
            name,
        )
        return spent, [r for r in await app.state.store.recent(500) if r["key"] == name]

    return api.portal.call(drain_and_read)


def ok(_):
    return httpx.Response(200, json=COMPLETION)


def test_health(api):
    assert api.get("/health").json() == {"status": "ok"}


def test_request_is_charged_and_logged(api):
    providers(api, ok)
    name, headers = new_key(api)
    response = ask(api, headers)
    assert response.json() == COMPLETION
    assert response.headers["x-relay-provider"] == "alpha"
    spent, rows = logged(api, name)
    # 10 input tokens at $0.50/1M + 2 output tokens at $1.50/1M, in nano-dollars
    assert spent == rows[0]["cost_nanos"] == 10 * 500 + 2 * 1500
    assert rows[0]["status"] == "ok"


def test_streaming_response(api):
    providers(api, lambda _: good_stream())
    name, headers = new_key(api)
    response = ask(api, headers, stream=True)
    lines = [line[6:] for line in response.text.splitlines() if line]
    assert lines[-1] == "[DONE]"
    assert all("usage" not in json.loads(line) for line in lines[:-1])  # client didn't ask
    assert logged(api, name)[0] == 8000

    text = ask(api, headers, stream=True, stream_options={"include_usage": True}).text
    assert '"usage"' in text


def test_cut_stream_ends_with_an_error_and_is_still_charged(api):
    providers(api, lambda _: stream(ROLE, chunk("hel")))
    name, headers = new_key(api)
    text = ask(api, headers, stream=True).text
    assert "stream_interrupted" in text and "[DONE]" not in text
    spent, rows = logged(api, name)
    assert rows[0]["status"] == "interrupted" and spent > 0


def test_bad_and_revoked_keys(api):
    assert ask(api, {}).status_code == 401
    assert ask(api, {"authorization": "Bearer nope"}).json()["error"]["code"] == "invalid_api_key"
    name, headers = new_key(api)
    assert api.get("/v1/models", headers=headers).json()["data"][0]["id"] == "demo"
    api.portal.call(app.state.store.revoke_key, name)
    assert api.get("/v1/models", headers=headers).status_code == 401


@pytest.mark.parametrize(
    ("extra", "status"),
    [
        ({"model": "nope"}, 404),
        ({"messages": []}, 400),
        ({"n": 5}, 400),
        ({"max_tokens": -1}, 400),
        ({"messages": [{"role": "user", "content": [{"type": "image_url"}]}]}, 400),
        ({"messages": [{"role": "user", "content": "x" * 1_000_001}]}, 413),
    ],
)
def test_invalid_requests_never_reach_a_provider(api, extra, status):
    calls = providers(api, ok)
    response = ask(api, new_key(api)[1], **extra)
    assert response.status_code == status and response.json()["error"]["message"]
    assert calls == []


def test_rate_limit(api):
    providers(api, ok)
    headers = new_key(api, rpm=3)[1]
    responses = [ask(api, headers) for _ in range(4)]
    assert [r.status_code for r in responses] == [200, 200, 200, 429]
    assert 1 <= int(responses[-1].headers["retry-after"]) <= 20


def test_all_providers_down_refunds_the_reservation(api):
    providers(api, lambda _: httpx.Response(503))
    name, headers = new_key(api)
    assert ask(api, headers).status_code == 503
    spent, rows = logged(api, name)
    assert spent == 0 and rows[0]["status"] == "failed"


def test_parallel_requests_cannot_break_the_budget(api):
    name, _ = new_key(api, budget_usd=0.00001)  # 10,000 nanos: room for three holds of 3,000
    key = api.portal.call(
        app.state.store.pool.fetchrow,
        "SELECT id, name, rpm, budget_nanos FROM api_keys WHERE name = $1",
        name,
    )
    from app.store import ApiKey

    api_key = ApiKey(**key)
    with ThreadPoolExecutor(20) as threads:
        futures = [
            threads.submit(api.portal.call, app.state.store.reserve, api_key, 3000)
            for _ in range(20)
        ]
    assert sum(f.result() is not None for f in futures) == 3


def test_over_budget(api):
    calls = providers(api, ok)
    response = ask(api, new_key(api, budget_usd=0)[1])
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "insufficient_quota"
    assert calls == []


@pytest.mark.parametrize("extra", [{"max_tokens": 5}, {"max_completion_tokens": 5}])
def test_providers_always_get_the_current_token_limit_field(api, extra):
    sent = []
    providers(api, lambda request: sent.append(json.loads(request.content)) or ok(request))
    ask(api, new_key(api)[1], **extra)
    assert sent[0]["max_completion_tokens"] == 5 and "max_tokens" not in sent[0]


def test_dashboard_token_works_for_chat_until_it_changes(api):
    providers(api, ok)
    assert ask(api, ADMIN).status_code == 200
    api.portal.call(app.state.store.set_dashboard_key, "new-token", 60, 5)
    assert ask(api, ADMIN).status_code == 401
    assert ask(api, {"authorization": "Bearer new-token"}).status_code == 200
    api.portal.call(app.state.store.set_dashboard_key, "test-admin", 60, 5)
    assert ask(api, ADMIN).status_code == 200


def test_admin_needs_a_token(api):
    assert api.get("/admin/overview").status_code == 401
    assert api.get("/admin/events").status_code == 401
    assert api.post("/admin/providers/alpha/mode", json={"mode": "down"}).status_code == 401
    overview = api.get("/admin/overview", headers=ADMIN).json()
    assert [p["name"] for p in overview["providers"]] == ["alpha", "beta"]
