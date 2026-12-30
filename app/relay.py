"""Send a chat request to the first provider that works."""

import asyncio
import json
import random
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.breaker import CircuitBreaker
from app.config import Config, Target
from app.events import EventBus

ATTEMPTS_PER_PROVIDER = 2
REQUEST_ERRORS = {400, 413, 422}  # the request itself is bad: another provider won't help


class ProviderError(Exception):
    """This provider failed, but another might work."""

    def __init__(self, reason: str, retry_same: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.retry_same = retry_same


class RequestRejected(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class AllProvidersFailed(Exception):
    pass


@dataclass
class Call:
    """Everything we learn about one request while serving it."""

    model: str
    stream: bool
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    started: float = field(default_factory=time.perf_counter)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    target: Target | None = None
    usage: tuple[int, int] | None = None
    content_chunks: int = 0
    ttft_ms: int | None = None
    status: str = "pending"

    def elapsed_ms(self) -> int:
        return round((time.perf_counter() - self.started) * 1000)

    def read_usage(self, payload: dict[str, Any]) -> None:
        if usage := payload.get("usage"):
            self.usage = (usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))


def _check_status(status: int, body: bytes) -> None:
    if status < 400:
        return
    if status in REQUEST_ERRORS:
        try:
            message = json.loads(body)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = "The provider rejected this request."
        raise RequestRejected(status, message)
    raise ProviderError(f"http_{status}", retry_same=status >= 500)


def _has_output(chunk: dict[str, Any]) -> bool:
    for choice in chunk.get("choices") or []:
        delta = choice.get("delta") or {}
        if choice.get("finish_reason") or any(v for k, v in delta.items() if k != "role"):
            return True
    return False


async def _read_chunks(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    finished = False
    try:
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            chunk = json.loads(data)
            if "error" in chunk:
                raise ProviderError("error_in_stream")
            finished = finished or any(c.get("finish_reason") for c in chunk.get("choices") or [])
            yield chunk
    except httpx.TimeoutException as e:
        raise ProviderError("timeout") from e
    except httpx.HTTPError as e:
        raise ProviderError("connection_lost", retry_same=True) from e
    except ValueError as e:
        raise ProviderError("invalid_response") from e
    if not finished:
        raise ProviderError("stream_cut_short", retry_same=True)


class UpstreamStream:
    """A provider stream that has already produced its first real output."""

    def __init__(self, relay: "Relay", call: Call, response: httpx.Response):
        self.relay = relay
        self.call = call
        self.response = response
        self.chunks = _read_chunks(response)
        self.buffer: list[dict[str, Any]] = []
        self.settled = False
        self.text = ""
        self.used_tools = False
        self.finish_reason: str | None = None

    def as_payload(self) -> dict[str, Any]:
        """The streamed answer in the shape of a normal response."""
        message = {"content": self.text, "tool_calls": self.used_tools}
        return {"choices": [{"message": message, "finish_reason": self.finish_reason}]}

    async def wait_for_output(self) -> None:
        # A role-only first chunk is not an answer yet, so hold it back: until real output
        # arrives we can still switch provider without the client noticing.
        async for chunk in self.chunks:
            self.buffer.append(chunk)
            if _has_output(chunk):
                self.call.ttft_ms = self.call.elapsed_ms()
                return
        raise ProviderError("empty_stream")

    async def __aiter__(self) -> AsyncIterator[dict[str, Any]]:
        try:
            for chunk in self.buffer:
                yield self._track(chunk)
            async for chunk in self.chunks:
                if self.relay.private and self.relay.modes[self._target.provider.name] == "down":
                    raise ProviderError("stream_cut_short")
                yield self._track(chunk)
        except ProviderError as e:
            self.settled = True
            self.relay.record(self.call, self._target, e.reason, ok=False)
            self.call.status = "interrupted"
            raise
        self.settled = True
        self.relay.record(self.call, self._target, "ok", ok=True)
        self.call.status = "ok"

    @property
    def _target(self) -> Target:
        assert self.call.target
        return self.call.target

    def _track(self, chunk: dict[str, Any]) -> dict[str, Any]:
        self.call.read_usage(chunk)
        self.call.content_chunks += _has_output(chunk)
        for choice in chunk.get("choices") or []:
            delta = choice.get("delta") or {}
            self.text += delta.get("content") or ""
            self.used_tools = self.used_tools or bool(delta.get("tool_calls"))
            self.finish_reason = choice.get("finish_reason") or self.finish_reason
        return chunk

    async def close(self) -> None:
        if not self.settled:
            self.settled = True
            self.relay.breakers[self._target.provider.name].release()
            self.call.status = "client_disconnected"
        await self.response.aclose()


class Relay:
    def __init__(
        self, config: Config, client: httpx.AsyncClient, events: EventBus, private: bool = False
    ):
        self.config = config
        self.private = private  # belongs to one demo visitor, so its switches affect only them
        self.client = client
        self.events = events
        self.breakers = {name: CircuitBreaker() for name in config.providers}
        self.modes = dict.fromkeys(config.providers, "ok")

    def provider_states(self) -> list[dict[str, Any]]:
        return [
            {
                "name": p.name,
                "fake": p.fake,
                "mode": self.modes[p.name],
                "circuit": self.breakers[p.name].state,
            }
            for p in self.config.providers.values()
        ]

    def record(self, call: Call, target: Target, outcome: str, ok: bool) -> None:
        name = target.provider.name
        breaker = self.breakers[name]
        if ok:
            breaker.success()
        else:
            breaker.failure()
        self._note(call, name, outcome)

    def _note(self, call: Call, provider: str, outcome: str) -> None:
        attempt = {"provider": provider, "outcome": outcome, "at_ms": call.elapsed_ms()}
        call.attempts.append(attempt)
        circuit = self.breakers[provider].state
        self.events.publish("attempt", id=call.id, circuit=circuit, **attempt)

    async def send(self, call: Call, body: dict[str, Any]) -> dict[str, Any] | UpstreamStream:
        """Return a complete response, or a stream whose first output has already arrived."""
        for target in self.config.routes[call.model]:
            breaker = self.breakers[target.provider.name]
            for attempt in range(ATTEMPTS_PER_PROVIDER):
                if attempt:
                    # Random delay, so clients that failed together don't all retry together.
                    await asyncio.sleep(random.uniform(0.05, 0.25))
                if not breaker.allow():
                    self._note(call, target.provider.name, "skipped_circuit_open")
                    break
                call.target = target
                self.events.publish("try", id=call.id, provider=target.provider.name)
                try:
                    if not target.provider.fake and self.modes[target.provider.name] == "down":
                        # We can't break a real provider, so act as if it just failed.
                        raise ProviderError("simulated_outage")
                    async with asyncio.timeout(target.provider.timeout_s):
                        if call.stream:
                            return await self._open_stream(call, target, body)
                        result = await self._complete(call, target, body)
                except (ProviderError, httpx.HTTPError, TimeoutError) as e:
                    error = _as_provider_error(e)
                    self.record(call, target, error.reason, ok=False)
                    if not error.retry_same:
                        break
                except RequestRejected:
                    breaker.success()  # it answered, so it is healthy
                    call.status = "rejected"
                    raise
                except BaseException:
                    breaker.release()
                    raise
                else:
                    self.record(call, target, "ok", ok=True)
                    call.status = "ok"
                    return result
        call.target = None
        call.status = "failed"
        raise AllProvidersFailed

    def _request(self, target: Target, body: dict[str, Any]) -> httpx.Request:
        provider = target.provider
        kept = {k: v for k, v in body.items() if k not in target.omit}
        headers = {"authorization": f"Bearer {provider.api_key}"} if provider.api_key else {}
        if self.private and self.modes[provider.name] != "ok":
            headers["x-fake-mode"] = self.modes[provider.name]
        return self.client.build_request(
            "POST",
            f"{provider.base_url}/chat/completions",
            json={**kept, "model": target.model},
            headers=headers,
            timeout=httpx.Timeout(provider.timeout_s, connect=min(2, provider.timeout_s)),
        )

    async def _complete(self, call: Call, target: Target, body: dict[str, Any]) -> dict[str, Any]:
        response = await self.client.send(self._request(target, body))
        _check_status(response.status_code, response.content)
        try:
            payload = response.json()
            payload["choices"][0]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise ProviderError("invalid_response") from e
        call.read_usage(payload)
        return payload

    async def _open_stream(
        self, call: Call, target: Target, body: dict[str, Any]
    ) -> UpstreamStream:
        # Always ask for token counts. Without this a streamed response has no usage to bill.
        body = {**body, "stream_options": {"include_usage": True}}
        response = await self.client.send(self._request(target, body), stream=True)
        try:
            if response.status_code >= 400:
                _check_status(response.status_code, await response.aread())
            stream = UpstreamStream(self, call, response)
            await stream.wait_for_output()
            return stream
        except BaseException:
            await response.aclose()
            raise


def _as_provider_error(e: Exception) -> ProviderError:
    if isinstance(e, ProviderError):
        return e
    if isinstance(e, TimeoutError | httpx.TimeoutException):
        return ProviderError("timeout")  # don't make the user wait through a second one
    return ProviderError("unreachable", retry_same=True)
