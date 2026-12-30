import os

PG = os.environ.setdefault("TEST_PG", "postgresql://relay:relay@127.0.0.1:15432")
os.environ["DATABASE_URL"] = f"{PG}/relay_test"
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS", "redis://127.0.0.1:16379") + "/1"
os.environ["DEMO_MODE"] = "0"
os.environ["SEMANTIC_CACHE"] = "0"
os.environ["ADMIN_TOKEN"] = "test-admin"
for name in ("GROQ_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(name, None)

import asyncpg
import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def database():
    import asyncio

    async def recreate():
        conn = await asyncpg.connect(f"{PG}/postgres")
        await conn.execute("DROP DATABASE IF EXISTS relay_test WITH (FORCE)")
        await conn.execute("CREATE DATABASE relay_test")
        await conn.close()

    asyncio.run(recreate())
