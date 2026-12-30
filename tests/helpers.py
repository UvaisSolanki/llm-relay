import json

import httpx


def chunk(content=None, finish=None, **extra):
    delta = {"content": content} if content else {}
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}], **extra}


ROLE = {"choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}}]}
USAGE = {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}
COMPLETION = {
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}],
    "usage": {"prompt_tokens": 10, "completion_tokens": 2},
}


class Body(httpx.AsyncByteStream):
    def __init__(self, items, then=None):
        self.items = items
        self.then = then
        self.closed = False

    async def __aiter__(self):
        for item in self.items:
            data = item if isinstance(item, str) else json.dumps(item)
            yield f"data: {data}\n\n".encode()
        if self.then:
            raise self.then

    async def aclose(self):
        self.closed = True


def stream(*items, then=None):
    return httpx.Response(200, stream=Body(items, then))


def good_stream():
    return stream(ROLE, chunk("hel"), chunk("lo"), chunk(finish="stop"), USAGE, "[DONE]")


def client_for(handlers):
    """handlers: provider name -> function(request) that returns a response or raises."""
    calls = []

    def handle(request):
        calls.append(request.url.host)
        return handlers[request.url.host](request)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle)), calls


def raises(error):
    def handler(request):
        raise error

    return handler
