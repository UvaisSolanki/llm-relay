import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from app.config import Config, Provider, Target, load_config
from app.events import EventBus
from app.relay import AllProvidersFailed, Call, ProviderError, Relay, RequestRejected
from tests.helpers import COMPLETION, ROLE, Body, chunk, client_for, good_stream, raises, stream

pytestmark = pytest.mark.anyio
BODY = {"messages": [{"role": "user", "content": "hi"}]}


def make(alpha, beta):
    providers = {n: Provider(n, f"http://{n}/v1", timeout_s=0.3) for n in ("alpha", "beta")}
    routes = {"demo": [Target(p, f"fake-{p.name}", 1, 2) for p in providers.values()]}
    client, calls = client_for({"alpha": alpha, "beta": beta})
    return Relay(Config(providers, routes), client, EventBus()), calls


def ok(_):
    return httpx.Response(200, json=COMPLETION)


def status(code):
    return lambda _: httpx.Response(code, json={"error": {"message": f"got {code}"}})


async def collect(result):
    text = ""
    async for c in result:
        if c["choices"]:
            text += c["choices"][0]["delta"].get("content", "")
    return text


@pytest.mark.parametrize(
    ("alpha", "expected_calls"),
    [
        (ok, ["alpha"]),
        (status(503), ["alpha", "alpha", "beta"]),
        (raises(httpx.ConnectError("refused")), ["alpha", "alpha", "beta"]),
        (raises(httpx.ReadTimeout("slow")), ["alpha", "beta"]),
        (status(429), ["alpha", "beta"]),
        (status(401), ["alpha", "beta"]),
        (lambda _: httpx.Response(200, text="<html>"), ["alpha", "beta"]),
    ],
)
async def test_failover(alpha, expected_calls):
    relay, calls = make(alpha, ok)
    call = Call("demo", stream=False)
    assert await relay.send(call, BODY) == COMPLETION
    assert calls == expected_calls
    assert call.target.provider.name == expected_calls[-1]
    assert call.usage == (10, 2)


async def test_fields_a_model_rejects_are_left_out_for_that_model_only():
    sent = {}

    def record(response):
        def handler(request):
            sent[request.url.host] = json.loads(request.content)
            return response(request)

        return handler

    relay, _ = make(record(status(429)), record(ok))
    alpha, beta = relay.config.routes["demo"]
    relay.config.routes["demo"] = [alpha, replace(beta, omit=("temperature",))]
    body = {**BODY, "temperature": 0}
    await relay.send(Call("demo", stream=False), body)
    assert sent["alpha"]["temperature"] == 0
    assert "temperature" not in sent["beta"]
    assert sent["beta"]["messages"] == BODY["messages"]
    assert body["temperature"] == 0


async def test_bad_request_is_not_sent_to_another_provider():
    relay, calls = make(status(400), ok)
    with pytest.raises(RequestRejected, match="got 400"):
        await relay.send(Call("demo", stream=False), BODY)
    assert calls == ["alpha"]
    assert relay.breakers["alpha"].failures == 0


async def test_open_circuit_skips_the_provider():
    relay, calls = make(status(503), ok)
    for _ in range(3):
        await relay.send(Call("demo", stream=False), BODY)
    assert calls == ["alpha", "alpha", "beta", "alpha", "beta", "beta"]


async def test_simulated_outage_of_a_real_provider_fails_over_without_calling_it():
    relay, calls = make(ok, ok)
    relay.modes["alpha"] = "down"
    call = Call("demo", stream=False)
    await relay.send(call, BODY)
    assert calls == ["beta"]
    assert call.attempts[0]["outcome"] == "simulated_outage"


async def test_everything_down():
    relay, _ = make(status(503), status(503))
    call = Call("demo", stream=False)
    with pytest.raises(AllProvidersFailed):
        await relay.send(call, BODY)
    assert call.status == "failed" and call.target is None


async def test_stream_passes_through():
    relay, _ = make(lambda _: good_stream(), ok)
    call = Call("demo", stream=True)
    assert await collect(await relay.send(call, BODY)) == "hello"
    assert call.usage == (10, 2) and call.status == "ok" and call.ttft_ms is not None


@pytest.mark.parametrize(
    "bad",
    [
        lambda _: stream(ROLE),  # dies after the role chunk, before any words
        lambda _: stream(ROLE, then=httpx.ReadError("reset")),
        lambda _: stream({"error": {"message": "overloaded"}}),
        lambda _: stream("not json"),
    ],
)
async def test_stream_fails_over_before_the_first_word(bad):
    relay, _ = make(bad, lambda _: good_stream())
    call = Call("demo", stream=True)
    assert await collect(await relay.send(call, BODY)) == "hello"
    assert call.target.provider.name == "beta"


async def test_silent_stream_times_out_and_fails_over():
    class Silent(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(30)
            yield b""

    relay, calls = make(lambda _: httpx.Response(200, stream=Silent()), lambda _: good_stream())
    assert await collect(await relay.send(Call("demo", stream=True), BODY)) == "hello"
    assert calls == ["alpha", "beta"]


async def test_stream_cut_after_first_word_raises_and_counts_as_failure():
    relay, calls = make(lambda _: stream(ROLE, chunk("hel")), ok)
    call = Call("demo", stream=True)
    result = await relay.send(call, BODY)
    with pytest.raises(ProviderError, match="stream_cut_short"):
        await collect(result)
    assert calls == ["alpha"]
    assert call.status == "interrupted" and relay.breakers["alpha"].failures == 1


async def test_client_hanging_up_releases_the_connection_and_the_probe():
    body = Body([ROLE, chunk("hel"), chunk("lo")])
    relay, _ = make(lambda _: httpx.Response(200, stream=body), ok)
    breaker = relay.breakers["alpha"]
    breaker.opened_at = breaker.clock() - 100
    call = Call("demo", stream=True)
    result = await relay.send(call, BODY)
    assert breaker.probing
    await result.close()
    assert body.closed and not breaker.probing
    assert call.status == "client_disconnected"


def test_demo_mode_never_loads_real_providers(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secret-value")
    assert set(load_config("relay.toml", demo_mode=True).providers) == {"alpha", "beta"}
    config = load_config("relay.toml", demo_mode=False)
    assert [t.provider.name for t in config.routes["chat"]] == ["groq"]  # the only key we have
    assert "secret-value" not in repr(config)
