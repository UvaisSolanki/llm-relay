"""Semantic cache: reuse an answer when a new question means the same as an old one."""

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import asyncpg

MODEL = "BAAI/bge-small-en-v1.5"  # runs on the CPU, so embeddings cost nothing
THRESHOLD = 0.98  # chosen by evals/semantic_cache.py: 14% hits, 9% of them wrong
TTL = timedelta(days=1)

Embed = Callable[[str], list[float]]


def load_embedder() -> Embed:
    from fastembed import TextEmbedding  # slow import, only needed when the cache is on

    model = TextEmbedding(MODEL)
    return lambda text: next(iter(model.embed([text]))).tolist()


@dataclass(frozen=True)
class Question:
    context_hash: str
    embedding: str


class SemanticCache:
    def __init__(self, pool: asyncpg.Pool, embed: Embed, threshold: float = THRESHOLD):
        self.pool = pool
        self.embed = embed
        self.threshold = threshold

    async def prepare(self, key_id: str, body: dict[str, Any]) -> Question | None:
        """Only the last user message is compared by meaning. The rest must match exactly."""
        *history, last = body["messages"]
        content = last.get("content")
        if last.get("role") != "user" or not isinstance(content, str) or body.get("tools"):
            return None
        rest = {k: v for k, v in body.items() if k not in ("messages", "stream", "stream_options")}
        # The key id is part of the hash, so one customer never sees another's answers.
        context = json.dumps([key_id, history, rest], sort_keys=True)
        vector = await asyncio.to_thread(self.embed, content)
        return Question(hashlib.sha256(context.encode()).hexdigest(), json.dumps(vector))

    async def find(self, question: Question) -> str | None:
        # ponytail: exact scan over one context's rows. Add an HNSW index if a single context
        # grows past roughly 100k answers.
        row = await self.pool.fetchrow(
            """SELECT answer, 1 - (embedding <=> $2::text::vector) AS similarity
               FROM response_cache WHERE context_hash = $1 AND created_at > now() - $3::interval
               ORDER BY embedding <=> $2::text::vector LIMIT 1""",
            question.context_hash, question.embedding, TTL,
        )  # fmt: skip
        return row["answer"] if row and row["similarity"] >= self.threshold else None

    async def save(self, question: Question, answer: str) -> None:
        await self.pool.execute(
            "DELETE FROM response_cache WHERE created_at < now() - $1::interval", TTL
        )
        await self.pool.execute(
            """INSERT INTO response_cache (context_hash, embedding, answer)
               VALUES ($1, $2::text::vector, $3)""",
            question.context_hash, question.embedding, answer,
        )  # fmt: skip


def cacheable_answer(payload: dict[str, Any]) -> str | None:
    choice = payload["choices"][0]
    message = choice.get("message") or {}
    if choice.get("finish_reason") != "stop" or message.get("tool_calls"):
        return None  # cut off by max_tokens, or asking to run a tool
    return message.get("content") or None
