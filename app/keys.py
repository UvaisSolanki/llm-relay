"""Manage API keys: python -m app.keys create --name my-app --rpm 60 --budget-usd 5"""

import argparse
import asyncio
import os

from app.store import Store


async def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--name", required=True)
    create.add_argument("--rpm", type=int, default=60)
    create.add_argument("--budget-usd", type=float, default=5)
    revoke = sub.add_parser("revoke")
    revoke.add_argument("--name", required=True)
    args = parser.parse_args()

    store = await Store.connect(os.environ["DATABASE_URL"])
    if args.command == "create":
        key = await store.create_key(args.name, args.rpm, args.budget_usd)
        print(f"{key}\nSave it now: only a hash is stored, so it can't be shown again.")
    else:
        print(f"revoked {await store.revoke_key(args.name)} key(s)")
    await store.pool.close()


if __name__ == "__main__":
    asyncio.run(main())
