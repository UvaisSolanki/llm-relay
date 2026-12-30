"""Postgres: API keys, budgets and the request log."""

import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg

from app.relay import Call

NANOS_PER_USD = 1_000_000_000


@dataclass(frozen=True)
class ApiKey:
    id: UUID
    name: str
    rpm: int
    budget_nanos: int


def hash_key(key: str) -> str:
    # Plain SHA-256 is fine because keys are long and random. Passwords would need bcrypt/argon2.
    return hashlib.sha256(key.encode()).hexdigest()


class Store:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @classmethod
    async def connect(cls, url: str) -> "Store":
        pool = await asyncpg.create_pool(url, min_size=1, max_size=10, command_timeout=5)
        # ponytail: idempotent schema file. Switch to Alembic at the first change to a live table.
        await pool.execute(Path(__file__).with_name("schema.sql").read_text())
        return cls(pool)

    async def create_key(
        self, name: str, rpm: int, budget_usd: float, key: str | None = None
    ) -> str:
        key = key or f"rk_{secrets.token_urlsafe(32)}"
        await self.pool.execute(
            """INSERT INTO api_keys (name, key_hash, rpm, budget_nanos) VALUES ($1, $2, $3, $4)
               ON CONFLICT (key_hash) DO NOTHING""",
            name, hash_key(key), rpm, round(budget_usd * NANOS_PER_USD),
        )  # fmt: skip
        return key

    async def set_dashboard_key(self, key: str, rpm: int, budget_usd: float) -> None:
        """Keep exactly one dashboard key: changing ADMIN_TOKEN turns the old one off."""
        name = "dashboard"
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """UPDATE api_keys SET revoked_at = now()
                   WHERE name = $1 AND key_hash <> $2 AND revoked_at IS NULL""",
                name, hash_key(key),
            )  # fmt: skip
            await conn.execute(
                """INSERT INTO api_keys (name, key_hash, rpm, budget_nanos)
                   VALUES ($1, $2, $3, $4)
                   ON CONFLICT (key_hash) DO UPDATE SET revoked_at = NULL""",
                name, hash_key(key), rpm, round(budget_usd * NANOS_PER_USD),
            )  # fmt: skip

    async def revoke_key(self, name: str) -> int:
        rows = await self.pool.fetch(
            """UPDATE api_keys SET revoked_at = now()
               WHERE name = $1 AND revoked_at IS NULL RETURNING id""",
            name,
        )
        return len(rows)

    async def find_key(self, key: str) -> ApiKey | None:
        row = await self.pool.fetchrow(
            """SELECT id, name, rpm, budget_nanos FROM api_keys
               WHERE key_hash = $1 AND revoked_at IS NULL""",
            hash_key(key),
        )
        return ApiKey(**row) if row else None

    async def reserve(self, key: ApiKey, nanos: int) -> date | None:
        """Hold money for a request. Returns the month charged, or None if over budget.

        Check and update are one statement, so parallel requests cannot all pass the same check.
        """
        return await self.pool.fetchval(
            """INSERT INTO key_usage (key_id, month, spent_nanos)
               SELECT $1, date_trunc('month', now() AT TIME ZONE 'utc')::date, $2::bigint
               WHERE $2::bigint <= $3::bigint
               ON CONFLICT (key_id, month) DO UPDATE
               SET spent_nanos = key_usage.spent_nanos + $2::bigint
               WHERE key_usage.spent_nanos + $2::bigint <= $3::bigint
               RETURNING month""",
            key.id, nanos, key.budget_nanos,
        )  # fmt: skip

    async def settle(
        self,
        key: ApiKey,
        call: Call,
        month: date | None,
        reserved: int,
        cost: int,
        usage: tuple[int, int],
    ) -> None:
        """Replace the reservation with the real cost and write the log row, together."""
        # ponytail: if the process dies before this runs, the reservation stays spent. That errs
        # towards spending less. Add a sweeper if it matters.
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """UPDATE key_usage SET spent_nanos = spent_nanos + $3
                   WHERE key_id = $1 AND month = $2""",
                key.id, month, cost - reserved,
            )  # fmt: skip
            await conn.execute(
                """INSERT INTO request_log (id, key_id, model, provider, status, stream, attempts,
                       input_tokens, output_tokens, cost_nanos, latency_ms, ttft_ms)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)""",
                UUID(call.id), key.id, call.model,
                call.target.provider.name if call.target else None,
                call.status, call.stream, json.dumps(call.attempts),
                *usage, cost, call.elapsed_ms(), call.ttft_ms,
            )  # fmt: skip

    async def recent(self, limit: int = 50, ids: list[str] | None = None) -> list[dict[str, Any]]:
        """The newest requests, or the newest of `ids` if given."""
        only, args = ("", []) if ids is None else ("WHERE r.id = ANY($2::uuid[])", [ids])
        rows = await self.pool.fetch(
            f"""SELECT r.id::text, r.created_at, k.name AS key, r.model, r.provider, r.status,
                      r.attempts, r.input_tokens, r.output_tokens, r.cost_nanos, r.latency_ms
               FROM request_log r JOIN api_keys k ON k.id = r.key_id {only}
               ORDER BY r.created_at DESC LIMIT $1""",
            limit,
            *args,
        )
        return [{**row, "attempts": json.loads(row["attempts"])} for row in rows]
