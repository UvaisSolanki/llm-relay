# Later

- Share circuit state and dashboard events through Redis, to run several copies of the relay.
- Return fake providers to "Running" after a few minutes, so a visitor can't leave the demo broken.
- Database migrations (Alembic) at the first change to a live table.
- Return reservations left behind if the process crashes mid-request.
- Compare numbers and names before accepting a cache hit, and measure whether wrong hits drop.
- Route by price or speed instead of a fixed order.
