import asyncio
import json
import logging
import os
import re
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import asyncpg
import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from redis.asyncio import Redis

from app.cache import SemanticCache, cacheable_answer, load_embedder
from app.config import load_config
from app.events import EventBus
from app.limits import seconds_to_wait
from app.relay import AllProvidersFailed, Call, ProviderError, Relay, RequestRejected
from app.store import ApiKey, Store
from app.visitors import Visitor, Visitors

log = logging.getLogger("relay")

MAX_BODY_BYTES = 1_000_000
DEFAULT_MAX_TOKENS = 1024
DEMO_KEY = "rk_demo"
DEMO_KEY_NAME = "demo"
VISITOR_COOKIE = "relay_visitor"
DASHBOARD_BUDGET_USD = 5
DEMO_MODE = os.environ.get("DEMO_MODE") == "1"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config = load_config(os.environ.get("RELAY_CONFIG", "relay.toml"), DEMO_MODE)
    app.state.store = await Store.connect(os.environ["DATABASE_URL"])
    app.state.redis = Redis.from_url(
        os.environ["REDIS_URL"], socket_timeout=1, socket_connect_timeout=1
    )
    app.state.background = set()
    app.state.cache = None
    if os.environ.get("SEMANTIC_CACHE") == "1":
        app.state.cache = SemanticCache(app.state.store.pool, load_embedder())
    if DEMO_MODE:
        # A public key on purpose: in demo mode only fake providers are loaded.
        await app.state.store.create_key(DEMO_KEY_NAME, 120, 10_000, DEMO_KEY)
    elif token := os.environ.get("ADMIN_TOKEN"):
        # Lets the chat page use the token it already has, with a limit and budget like any app.
        await app.state.store.set_dashboard_key(token, 60, DASHBOARD_BUDGET_USD)
    limits = httpx.Limits(max_connections=500, max_keepalive_connections=100)
    async with httpx.AsyncClient(limits=limits) as client:
        app.state.relay = Relay(config, client, EventBus())
        app.state.visitors = Visitors(lambda: Relay(config, client, EventBus(), private=True))
        yield
        await asyncio.gather(*app.state.background, return_exceptions=True)
    await app.state.redis.aclose()
    await app.state.store.pool.close()


app = FastAPI(title="LLM Relay", lifespan=lifespan)


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str, headers: dict[str, str] | None = None):
        self.status = status
        self.message = message
        self.code = code
        self.headers = headers


def error_body(message: str, code: str, status: int) -> dict[str, Any]:
    kind = "invalid_request_error" if status < 500 and status != 429 else code
    return {"error": {"message": message, "type": kind, "param": None, "code": code}}


@app.exception_handler(ApiError)
async def on_api_error(_: Request, e: ApiError) -> JSONResponse:
    return JSONResponse(error_body(e.message, e.code, e.status), e.status, e.headers)


@app.exception_handler(asyncpg.PostgresError)
@app.exception_handler(asyncpg.InterfaceError)
@app.exception_handler(OSError)
async def on_database_error(_: Request, e: Exception) -> JSONResponse:
    # Refuse rather than serve: without Postgres we can't check keys or budgets.
    log.error("database unavailable: %s", type(e).__name__)
    return JSONResponse(error_body("Storage is unavailable.", "storage_unavailable", 503), 503)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


# --- Demo visitors ---


def get_visitor(request: Request, response: Response | None = None) -> Visitor | None:
    """Who is asking, in demo mode. Pass `response` to give a new browser its cookie."""
    if not DEMO_MODE:
        return None
    address = request.client.host if request.client else "unknown"
    id = request.cookies.get(VISITOR_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{22}", id):
        # Clients without cookies, such as scripts, share one visitor per address.
        id = secrets.token_urlsafe(16) if response else f"address:{address}"
        if response:
            secure = request.url.scheme == "https"
            response.set_cookie(VISITOR_COOKIE, id, httponly=True, samesite="lax", secure=secure)
    visitor = request.app.state.visitors.get(id, address)
    if not visitor:
        message = "The demo is full. Try again in a few minutes."
        raise ApiError(503, message, "demo_full", {"retry-after": "60"})
    return visitor


# --- OpenAI-compatible API ---


class ChatRequest(BaseModel):
    """Checks only what the relay relies on. Other fields go to the provider untouched."""

    model_config = ConfigDict(extra="allow")

    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False
    stream_options: dict[str, Any] | None = None
    # One answer only: the budget reservation assumes it.
    n: Literal[1] | None = None
    max_tokens: int | None = Field(None, gt=0)
    max_completion_tokens: int | None = Field(None, gt=0)


async def read_chat_request(request: Request) -> tuple[ChatRequest, int]:
    raw = b""
    async for part in request.stream():
        raw += part
        if len(raw) > MAX_BODY_BYTES:
            raise ApiError(413, "Request body is over 1 MB.", "request_too_large")
    try:
        chat = ChatRequest.model_validate_json(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(map(str, first["loc"])) or "body"
        raise ApiError(400, f"{where}: {first['msg']}", "invalid_request") from None
    for message in chat.messages:
        parts = message.get("content")
        if isinstance(parts, list) and any(p.get("type") != "text" for p in parts):
            # A short image URL can cost thousands of tokens, which would break the budget.
            raise ApiError(400, "Only text content is supported.", "unsupported_content")
    return chat, len(raw)


async def authenticate(request: Request) -> ApiKey:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    key = None
    if scheme.lower() == "bearer" and token:
        key = await request.app.state.store.find_key(token)
    if not key:
        raise ApiError(401, "Missing or invalid API key.", "invalid_api_key")
    return key


CurrentKey = Annotated[ApiKey, Depends(authenticate)]


@app.get("/v1/models")
async def models(request: Request, _: CurrentKey) -> dict[str, Any]:
    routes = request.app.state.relay.config.routes
    data = [{"id": m, "object": "model", "created": 0, "owned_by": "llm-relay"} for m in routes]
    return {"object": "list", "data": data}


class RelayStreamingResponse(StreamingResponse):
    """Runs `on_close` however the response ends, including when the client hangs up."""

    def __init__(self, *args: Any, on_close: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.on_close = on_close

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.on_close()


def publish_done(events: EventBus, call: Call, cost: int) -> None:
    provider = call.target.provider.name if call.target else None
    events.publish(
        "done", id=call.id, provider=provider, status=call.status, cost_nanos=cost,
        latency_ms=call.elapsed_ms(),
    )  # fmt: skip


async def serve_cached(store: Store, events: EventBus, key: ApiKey, call: Call, answer: str) -> Any:
    call.status = "cached"
    attempt = {"provider": "cache", "outcome": "hit", "at_ms": call.elapsed_ms()}
    call.attempts.append(attempt)
    events.publish("request", id=call.id, key=key.name, model=call.model)
    events.publish("attempt", id=call.id, **attempt)
    await store.settle(key, call, None, 0, 0, (0, 0))
    publish_done(events, call, 0)

    headers = {"x-request-id": call.id, "x-relay-provider": "cache"}
    base = {"id": f"chatcmpl-{call.id}", "created": int(time.time()), "model": call.model}
    message = {"role": "assistant", "content": answer}
    if not call.stream:
        choice = {"index": 0, "message": message, "finish_reason": "stop"}
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        payload = {**base, "object": "chat.completion", "choices": [choice], "usage": usage}
        return JSONResponse(payload, headers=headers)
    choice = {"index": 0, "delta": message, "finish_reason": "stop"}
    chunk = {**base, "object": "chat.completion.chunk", "choices": [choice]}
    text = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
    return Response(text, media_type="text/event-stream", headers=headers)


@app.post("/v1/chat/completions")
async def chat_completions(request: Request, key: CurrentKey) -> Any:
    state = request.app.state
    # Only the public key is split by visitor. Private keys work the same in every mode.
    visitor = get_visitor(request) if key.name == DEMO_KEY_NAME else None
    relay: Relay = visitor.relay if visitor else state.relay
    caller = f"{key.id}:{visitor.id}" if visitor else str(key.id)
    if wait := await seconds_to_wait(state.redis, caller, key.rpm):
        message = f"Rate limit of {key.rpm} requests per minute reached."
        raise ApiError(429, message, "rate_limit_exceeded", {"retry-after": str(wait)})

    chat, body_bytes = await read_chat_request(request)
    if chat.model not in relay.config.routes:
        raise ApiError(404, f"Model {chat.model!r} does not exist.", "model_not_found")
    body = chat.model_dump(exclude_unset=True)
    # Newer OpenAI models reject the older name, `max_tokens`, so always send the current one.
    max_output = chat.max_completion_tokens or chat.max_tokens or DEFAULT_MAX_TOKENS
    body.pop("max_tokens", None)
    body["max_completion_tokens"] = max_output

    call = Call(chat.model, chat.stream)
    if visitor:
        visitor.request_ids.append(call.id)
    question = None
    if state.cache and request.headers.get("x-relay-cache") == "on":
        question = await state.cache.prepare(caller, body)
        if question and (answer := await state.cache.find(question)):
            return await serve_cached(state.store, relay.events, key, call, answer)

    # Worst case: a token is at least one byte, so the body size caps the input tokens.
    reserved = max(t.cost_nanos(body_bytes, max_output) for t in relay.config.routes[chat.model])
    # Visitors share one key, so a shared budget would let one of them use it up for everyone.
    # Their money is pretend anyway: visitors only reach fake providers.
    month = None if visitor else await state.store.reserve(key, reserved)
    if not month and not visitor:
        raise ApiError(429, "Monthly budget reached for this API key.", "insufficient_quota")

    relay.events.publish("request", id=call.id, key=key.name, model=call.model)

    async def finish(stream: Any = None) -> None:
        if stream:
            await stream.close()
        # If the provider never sent usage (a cut stream), estimate from what we saw.
        usage = call.usage or (
            (body_bytes // 4, call.content_chunks) if call.content_chunks else (0, 0)
        )
        cost = call.target.cost_nanos(*usage) if call.target else 0
        try:
            await state.store.settle(key, call, month, reserved, cost, usage)
            payload = stream.as_payload() if stream else result
            if question and call.status == "ok" and (answer := cacheable_answer(payload)):
                await state.cache.save(question, answer)
        except Exception:
            log.exception("could not settle request %s", call.id)
        publish_done(relay.events, call, cost)

    def finish_in_background(stream: Any = None) -> None:
        # A separate task, because this one may already be cancelled by a client hanging up.
        task = asyncio.create_task(finish(stream))
        state.background.add(task)
        task.add_done_callback(state.background.discard)

    result = None
    try:
        result = await relay.send(call, body)
    except RequestRejected as e:
        finish_in_background()
        raise ApiError(e.status, e.message, "provider_rejected_request") from None
    except AllProvidersFailed:
        finish_in_background()
        headers = {"retry-after": "10", "x-request-id": call.id}
        message = "All providers for this model are failing. Try again shortly."
        raise ApiError(503, message, "providers_unavailable", headers) from None
    except BaseException:
        call.status = "error"
        finish_in_background()
        raise

    assert call.target
    headers = {"x-request-id": call.id, "x-relay-provider": call.target.provider.name}
    if isinstance(result, dict):
        finish_in_background()
        return JSONResponse(result, headers=headers)

    wants_usage = (chat.stream_options or {}).get("include_usage", False)

    async def sse() -> AsyncIterator[str]:
        try:
            async for chunk in result:
                if chunk.get("usage") and not chunk.get("choices") and not wants_usage:
                    continue  # we asked for this chunk, the client didn't
                yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"
        except ProviderError:
            message = "The provider failed partway through the answer."
            yield f"data: {json.dumps(error_body(message, 'stream_interrupted', 502))}\n\n"

    headers["cache-control"] = "no-cache"
    return RelayStreamingResponse(
        sse(),
        media_type="text/event-stream",
        headers=headers,
        on_close=lambda: finish_in_background(result),
    )


# --- Dashboard API ---


async def require_admin(request: Request) -> None:
    if DEMO_MODE:
        return
    expected = os.environ.get("ADMIN_TOKEN", "")
    given = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not expected or not secrets.compare_digest(given.encode(), expected.encode()):
        raise ApiError(401, "Missing or invalid admin token.", "invalid_admin_token")


@app.get("/admin/overview", dependencies=[Depends(require_admin)])
async def overview(request: Request, response: Response) -> dict[str, Any]:
    state = request.app.state
    visitor = get_visitor(request, response)
    relay: Relay = visitor.relay if visitor else state.relay
    return {
        "demo": DEMO_MODE,
        "models": {
            model: [t.provider.name for t in targets]
            for model, targets in relay.config.routes.items()
        },
        "providers": relay.provider_states(),
        "requests": await state.store.recent(ids=list(visitor.request_ids) if visitor else None),
    }


@app.get("/admin/events", dependencies=[Depends(require_admin)])
async def events(request: Request) -> StreamingResponse:
    state = request.app.state
    visitor = get_visitor(request)
    relay: Relay = visitor.relay if visitor else state.relay
    bus = relay.events

    async def sse() -> AsyncIterator[str]:
        queue = bus.subscribe()
        try:
            while True:
                if visitor:
                    state.visitors.touch(visitor)  # an open page is not idle
                # Circuits also change with time (open -> half_open), so send them every second.
                payload = {"type": "providers", "providers": relay.provider_states()}
                yield f"data: {json.dumps(payload)}\n\n"
                try:
                    async with asyncio.timeout(1):
                        while True:
                            yield f"data: {json.dumps(await queue.get())}\n\n"
                except TimeoutError:
                    pass
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        sse(), media_type="text/event-stream", headers={"cache-control": "no-cache"}
    )


class Mode(BaseModel):
    mode: Literal["ok", "down", "hang"]


@app.post("/admin/providers/{name}/mode", dependencies=[Depends(require_admin)])
async def set_mode(name: str, mode: Mode, request: Request) -> Mode:
    visitor = get_visitor(request)
    relay: Relay = visitor.relay if visitor else request.app.state.relay
    provider = relay.config.providers.get(name)
    if not provider:
        raise ApiError(404, f"Provider {name!r} does not exist.", "provider_not_found")
    if provider.fake and not relay.private:
        url = f"{provider.base_url.removesuffix('/v1')}/control"
        try:
            (await relay.client.post(url, json=mode.model_dump(), timeout=3)).raise_for_status()
        except httpx.HTTPError:
            raise ApiError(502, f"Could not reach {name}.", "provider_unreachable") from None
    elif not provider.fake and mode.mode == "hang":
        raise ApiError(400, "Real providers can only be set to ok or down.", "invalid_mode")
    relay.modes[name] = mode.mode
    relay.events.publish("providers", providers=relay.provider_states())
    return mode


# The built dashboard. Mounted last so it never hides an API route. Absent in tests.
if os.path.isdir("web/dist"):
    app.mount("/", StaticFiles(directory="web/dist", html=True))
