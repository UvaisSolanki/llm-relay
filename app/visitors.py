"""The public demo gives each visitor a private relay, so nobody can break it for anyone else."""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from app.relay import Relay

IDLE_S = 30 * 60
MAX_VISITORS = 500
# Without this, one script could take every place, or get a new rate limit by dropping its cookie.
# ponytail: counts whole IPv6 addresses. Count /64 networks if the demo is ever served over IPv6.
MAX_PER_ADDRESS = 20


@dataclass
class Visitor:
    id: str
    address: str
    relay: Relay  # switches, circuits and live events
    last_seen: float
    request_ids: deque[str] = field(default_factory=lambda: deque(maxlen=50))


class Visitors:
    def __init__(self, new_relay: Callable[[], Relay], clock: Callable[[], float] = time.monotonic):
        self.new_relay = new_relay
        self.clock = clock
        self.active: dict[str, Visitor] = {}

    def get(self, id: str, address: str) -> Visitor | None:
        """Find or create a visitor. None means there is no room."""
        now = self.clock()
        self.active = {k: v for k, v in self.active.items() if now - v.last_seen < IDLE_S}
        visitor = self.active.get(id)
        if not visitor:
            same_address = sum(v.address == address for v in self.active.values())
            if len(self.active) >= MAX_VISITORS or same_address >= MAX_PER_ADDRESS:
                return None
            visitor = self.active[id] = Visitor(id, address, self.new_relay(), now)
        self.touch(visitor)
        return visitor

    def touch(self, visitor: Visitor) -> None:
        visitor.last_seen = self.clock()
