# Later

- Share circuit state and dashboard events through Redis, to run several copies of the relay.
- Return fake providers to "Running" after a few minutes, so a visitor can't leave the demo broken.
- Database migrations (Alembic) at the first change to a live table.
- Return reservations left behind if the process crashes mid-request.
- Compare numbers and names before accepting a cache hit, and measure whether wrong hits drop.
- Remember facts about a person across chats, with a way to see and delete them.
- Route by price or speed instead of a fixed order.

## Known limitations

- Circuit breaker: if a request from before an outage succeeds while a probe is running, the breaker
  takes it for the probe and closes the circuit too early. Fixing it means giving each request an
  identity, so the breaker knows which one finished.
