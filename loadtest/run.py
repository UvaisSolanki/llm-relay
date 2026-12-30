"""How much time does the relay add, and does failover hold up under load?

Sends the same requests straight to a fake provider and through the relay, then kills alpha
halfway through a third run. Start the stack first (see README), then:

    docker compose --profile loadtest run --rm loadtest
"""

import asyncio
import os
import statistics
import time
from collections import Counter

import httpx

from app.store import Store

RELAY = "http://relay:8000"
ALPHA = "http://alpha:9000"
SECONDS = 12
WORKERS = 20
BODY = {"model": "demo", "messages": [{"role": "user", "content": "load test"}]}


async def run(client: httpx.AsyncClient, url: str, kill_halfway: bool = False) -> None:
    latencies: list[float] = []
    outcomes: Counter[str] = Counter()
    end = time.perf_counter() + SECONDS

    async def worker() -> None:
        while time.perf_counter() < end:
            start = time.perf_counter()
            try:
                response = await client.post(f"{url}/v1/chat/completions", json=BODY)
                served_by = response.headers.get("x-relay-provider", "direct")
                outcomes[f"{response.status_code} {served_by}"] += 1
            except httpx.HTTPError as e:
                outcomes[type(e).__name__] += 1
            latencies.append((time.perf_counter() - start) * 1000)

    async def killer() -> None:
        if kill_halfway:
            await asyncio.sleep(SECONDS / 2)
            await client.post(f"{ALPHA}/control", json={"mode": "down"})

    try:
        await asyncio.gather(killer(), *(worker() for _ in range(WORKERS)))
    finally:
        await client.post(f"{ALPHA}/control", json={"mode": "ok"})
    cuts = statistics.quantiles(latencies, n=100)
    print(
        f"  {len(latencies) / SECONDS:.0f} req/s   p50 {cuts[49]:.0f} ms   p95 {cuts[94]:.0f} ms"
        f"   p99 {cuts[98]:.0f} ms   {dict(outcomes)}",
        flush=True,
    )


async def main() -> None:
    store = await Store.connect(os.environ["DATABASE_URL"])
    name = f"loadtest-{int(time.time())}"
    key = await store.create_key(name, rpm=10_000_000, budget_usd=1000)
    headers = {"authorization": f"Bearer {key}"}
    limits = httpx.Limits(max_connections=WORKERS)
    try:
        async with httpx.AsyncClient(headers=headers, timeout=30, limits=limits) as client:
            print(f"{WORKERS} workers, {SECONDS}s each")
            print("Straight to the provider:")
            await run(client, ALPHA)
            print("Through the relay:")
            await run(client, RELAY)
            print("Through the relay, alpha killed halfway:")
            await run(client, RELAY, kill_halfway=True)
    finally:
        await store.revoke_key(name)
        await store.pool.close()


if __name__ == "__main__":
    asyncio.run(main())
