# Status

- [x] M0: FastAPI app, health check, test, CI
- [x] M1: relay to a provider
- [x] M2: streaming
- [x] M3: retries, circuit breaker, failover
- [x] M4: API keys, rate limits, budgets, request log
- [x] M5: mission control dashboard
- [ ] M6: AWS deploy. Terraform is written and validated, and the production setup was tested
      locally. Not applied: needs working AWS credentials and approval to spend.
- [x] M7: semantic cache, with measured hit and wrong-hit rates
- [x] M8: load test, README, demo GIF
- [x] Answer styles and saved chats
- [x] Chat page, with Groq, OpenAI and Anthropic configured in that order (real failover seen on 2026-12-30: Groq 429, OpenAI 401, Anthropic answered in 2.0 s; with Groq set to Down, OpenAI answered in 2.4 s)

- [x] Public demo isolated: each visitor has their own switches, circuits, request list and rate limit
- [x] Terraform only runs with an AWS profile named `personal` and a matching account ID

## Next
1. Deploy to AWS (README, "Deploy to AWS"), then add the live link to the README.
