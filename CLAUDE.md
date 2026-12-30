# LLM Relay

Read `docs/STATUS.md` first.

An OpenAI-compatible server between apps and LLM providers: streaming, failover, API keys,
rate limits, budgets, cost tracking, semantic cache, and a live mission control dashboard.

## Working mode
- Build milestone by milestone and commit each one.
- Stop only for: anything that could cost money, missing credentials, or irreversible actions.

## Rules
- Smallest thing that works. Add a tool only when a milestone needs it, and say why.
- Secrets live in environment variables, never in git or logs.
- The public demo uses fake providers only.
- Check official docs for provider APIs, free tiers and prices.
- New ideas go in `docs/LATER.md`, not in the code.
- Documented commands must work in Windows PowerShell.

## Docs
- `docs/STATUS.md`: done and next. Update every session.
- `docs/DECISIONS.md`: each choice, the alternative, and why.
