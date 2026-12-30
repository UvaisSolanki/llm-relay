"""Demo mode with several visitors at once. The provider mock obeys the per-request switch."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main, visitors
from app.visitors import Visitors
from tests.helpers import COMPLETION, ROLE, chunk, client_for, stream

DEMO = {"authorization": "Bearer rk_demo"}
BODY = {"model": "demo", "messages": [{"role": "user", "content": "hi"}]}


def provider(request):
    down = request.headers.get("x-fake-mode") == "down"
    return httpx.Response(503) if down else httpx.Response(200, json=COMPLETION)


@pytest.fixture
def visit(database, monkeypatch):
    """Returns a function that opens the page in a new browser."""
    monkeypatch.setattr(main, "DEMO_MODE", True)
    with TestClient(main.app) as first:
        client, first.provider_calls = client_for({"alpha": provider, "beta": provider})

        def new_visitor(address="1.1.1.1", open_page=True):
            browser = TestClient(main.app, client=(address, 1))
            browser.portal = first.portal  # same event loop, so they really share the app
            if open_page:
                assert browser.get("/admin/overview").status_code == 200
                visitor_of(browser).relay.client = client
            return browser

        new_visitor.provider_calls = first.provider_calls
        yield new_visitor


def visitor_of(browser):
    return main.app.state.visitors.active[browser.cookies["relay_visitor"]]


def ask(browser, **extra):
    return browser.post("/v1/chat/completions", headers=DEMO, json={**BODY, **extra})


def switch(browser, mode):
    assert browser.post("/admin/providers/alpha/mode", json={"mode": mode}).status_code == 200


def settle(browser):
    async def drain():
        import asyncio

        await asyncio.gather(*main.app.state.background)

    browser.portal.call(drain)


def test_switches_circuits_and_requests_are_private(visit):
    a, b = visit(), visit()
    seen_by_b = visitor_of(b).relay.events.subscribe()
    switch(a, "down")
    for _ in range(2):  # 3 failures open the circuit
        assert ask(a).headers["x-relay-provider"] == "beta"
    assert seen_by_b.empty()
    mine = ask(b)
    assert mine.headers["x-relay-provider"] == "alpha"
    settle(a)

    view_a, view_b = (x.get("/admin/overview").json() for x in (a, b))
    assert (view_a["providers"][0]["mode"], view_a["providers"][0]["circuit"]) == ("down", "open")
    assert (view_b["providers"][0]["mode"], view_b["providers"][0]["circuit"]) == ("ok", "closed")
    assert len(view_a["requests"]) == 2
    assert [r["id"] for r in view_b["requests"]] == [mine.headers["x-request-id"]]


def test_rate_limits_are_private(visit):
    a, b = visit(), visit()
    # A bad model is refused after the rate limit, so this is a quick way to use the limit up.
    # The limit refills by 2 a second, so a slow computer needs more than 120 requests.
    assert any(ask(a, model="nope").status_code == 429 for _ in range(500))
    assert ask(b).status_code == 200


def test_one_visitor_cannot_use_up_the_budget(visit):
    a, b = visit(), visit()
    assert ask(a, max_tokens=10**10).status_code == 200
    settle(a)
    assert ask(b).status_code == 200


def test_down_cuts_only_the_visitors_own_running_answer(visit):
    a, b = visit(), visit()

    def answers_then_switches_a_off(_):
        visitor_of(a).relay.modes["alpha"] = "down"
        return stream(ROLE, chunk("hel"), chunk("lo"), chunk(finish="stop"), "[DONE]")

    client, _ = client_for({"alpha": answers_then_switches_a_off})
    visitor_of(a).relay.client = visitor_of(b).relay.client = client
    assert "stream_interrupted" in ask(a, stream=True).text
    assert "[DONE]" in ask(b, stream=True).text


def test_scripts_without_cookies_share_a_visitor_per_address(visit):
    for address in ("2.2.2.2", "2.2.2.2", "3.3.3.3"):
        ask(visit(address, open_page=False), model="nope")
    assert set(main.app.state.visitors.active) == {"address:2.2.2.2", "address:3.3.3.3"}


def test_one_address_cannot_take_every_place(visit, monkeypatch):
    monkeypatch.setattr(visitors, "MAX_PER_ADDRESS", 1)
    first = visit()
    refused = visit(open_page=False).get("/admin/overview")
    assert refused.status_code == 503 and refused.json()["error"]["code"] == "demo_full"
    assert first.get("/admin/overview").status_code == 200  # already inside
    visit("2.2.2.2")


def test_idle_visitors_expire_and_the_total_is_capped(monkeypatch):
    monkeypatch.setattr(visitors, "MAX_VISITORS", 2)
    now = [0]
    all_visitors = Visitors(object, clock=lambda: now[0])
    a, b = all_visitors.get("a", "1"), all_visitors.get("b", "2")
    assert all_visitors.get("c", "3") is None
    now[0] = visitors.IDLE_S - 1
    all_visitors.touch(b)
    now[0] = visitors.IDLE_S
    assert all_visitors.get("c", "3")  # a was idle, so there is room
    assert all_visitors.get("b", "2") is b
    now[0] *= 3
    assert all_visitors.get("a", "1") is not a


def test_real_mode_has_no_visitors(database):
    with TestClient(main.app) as api:
        response = api.get("/admin/overview", headers={"authorization": "Bearer test-admin"})
        assert response.status_code == 200 and "set-cookie" not in response.headers
        assert not main.app.state.visitors.active and not main.app.state.relay.private
