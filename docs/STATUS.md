# Status

- [x] M0: FastAPI app, health check, test, CI
- [x] M1: relay to a fake provider, then a real one (Groq is configured but not tried: needs a key)
- [x] M2: streaming
- [x] M3: retries, circuit breaker, failover
- [x] M4: API keys, rate limits, budgets, request log
- [x] M5: mission control dashboard
- [ ] M6: AWS deploy. Terraform is written and validated, and the production setup was tested
      locally. Not applied: needs working AWS credentials and approval to spend.
- [x] M7: semantic cache, with measured hit and wrong-hit rates
- [x] M8: load test, README, demo GIF

## Next
1. Try Groq with a free key (README, "Use a real provider").
2. Deploy to AWS (README, "Deploy to AWS"), then add the live link to the README.
