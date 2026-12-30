import time
from collections.abc import Callable


class CircuitBreaker:
    """Stops calling a provider that keeps failing, then tests it with one request.

    closed (normal) -> open (skip it) -> half_open (one probe) -> closed or open again
    """

    # ponytail: state is per process. Replicas each learn about an outage on their own, which
    # costs a few extra failed calls. Move to Redis if there are many replicas.
    def __init__(
        self,
        threshold: int = 3,
        cooldown_s: float = 10,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None
        self.probing = False

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if self.clock() - self.opened_at < self.cooldown_s:
            return "open"
        return "half_open"

    def allow(self) -> bool:
        state = self.state
        if state == "half_open" and not self.probing:
            self.probing = True
            return True
        return state == "closed"

    def success(self) -> None:
        if self.state != "closed" and not self.probing:
            return  # a request from before the outage finished late; it proves nothing
        self.failures = 0
        self.opened_at = None
        self.probing = False

    def failure(self) -> None:
        if self.state != "closed" and not self.probing:
            return  # an old request failed late; it must not restart the cooldown
        self.failures += 1
        if self.probing or self.failures >= self.threshold:
            self.opened_at = self.clock()
        self.probing = False

    def release(self) -> None:
        """The request ended without telling us anything, e.g. the client hung up."""
        self.probing = False
