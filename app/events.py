import asyncio
from typing import Any


class EventBus:
    """Copies each event to every open dashboard."""

    # ponytail: in-process, so a dashboard sees only its own replica. Redis pub/sub if we scale out.
    def __init__(self) -> None:
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=500)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self.subscribers.discard(queue)

    def publish(self, type: str, **data: Any) -> None:
        for queue in self.subscribers:
            if not queue.full():  # a stuck dashboard loses events, never slows down requests
                queue.put_nowait({"type": type, **data})
