# Decisions

| Choice | Alternative | Why |
|---|---|---|
| FastAPI | Express | A relay mostly waits on other servers, which async Python does well. |
| uv with a lockfile | pip + requirements.txt | CI, Docker and laptops install identical versions. |
| Fake providers are separate HTTP servers | Mock objects inside the app | They fail like real ones: refused connections, silence, streams cut halfway. |
| Providers and prices in `relay.toml` | A database table | They change rarely, and changes get reviewed in git. |
| Hold a stream back until its first real output | Forward everything at once | Until the client has seen something, we can still switch provider. |
| No failover after the first word | Restart on the next provider | The user would see two answers joined together. An honest error is better. |
| Don't retry a timeout on the same provider | Retry everything | The user has already waited once. The next provider is a better bet. |
| Don't fail over on HTTP 400, 413 or 422 | Try everyone | The request is wrong, so every provider would reject it. |
| `omit` lists the fields a model rejects | Fail over on 400 | Backups reject some valid options, such as `temperature: 0`. Leaving them out keeps the backup usable, and a request that really is wrong still fails at once. |
| Circuit state in memory | Redis | No network call per request. Each copy learns about an outage by itself, which is fine for one. |
| Token bucket rate limit | Fixed one-minute window | A fixed window allows a double burst around the minute boundary. |
| Redis for rate limits | Postgres | Rewritten on every request and harmless to lose. |
| If Redis is down, allow requests | Refuse them | The budget in Postgres still limits spending. |
| If Postgres is down, refuse requests | Allow them | We can't check keys or budgets, so anyone could spend. |
| Reserve the worst-case cost, then correct it | Check the balance, add the cost later | Parallel requests would all pass the same check. |
| Money as whole nano-dollars | Floats | Floats drift when summed millions of times. |
| SHA-256 for API keys | bcrypt | Keys are long and random, so they can't be guessed. bcrypt would slow every request. |
| Server-sent events for the dashboard | WebSockets | Data only flows one way, and it is plain HTTP. |
| Embedding model on our own CPU | An embeddings API | Free, and questions stay on our server. Costs about 200 MB of memory. |
| Groq, then OpenAI, then Anthropic | Anthropic second | Groq has a free plan. The other two cost the same, but Anthropic's OpenAI-compatible endpoint rejects some valid OpenAI requests, and its docs do not recommend it for production. |
| Chat page inside this project | A separate chatbot app | One thing to run, and the route is visible beside the conversation. |
| Chats saved in the browser | Accounts and a chats table | No sign-up, and conversations never reach our database. They don't follow you to another device. |
| Answer styles are instructions to the model | A different model per style | Works the same on every provider, so a style survives failover. |
| Send the last 20 messages as context | Send the whole chat | Every message is paid for again on each request, so long chats would keep getting dearer. |
| The admin token doubles as the chat page's API key | Paste a second key | One secret to enter. It still has its own rate limit and budget. |
| Pretend outages for real providers | Remove the key to test | Shows failover on demand without breaking anything. |
| Always send `max_completion_tokens` | Pass on whatever the app sent | Groq has deprecated `max_tokens`, and newer OpenAI models reject it. |
| Each demo visitor gets a private relay in memory | A row or API key per visitor | Nothing to clean up in the database. Visitors reset if the relay restarts, which a demo can live with. |
| Demo switches travel with each request | A switch inside the fake provider | The provider is shared, so its own switch would affect everyone. |
| Limit visitors per address as well as in total | A total only | One script could otherwise take every place, or drop its cookie for a new rate limit. |
| No budget for demo visitors | A budget on the shared demo key | One visitor could use it up for everyone. Only pretend money is involved. |
| Terraform needs a profile named `personal` and a matching account ID | The default AWS profile | The default profile may point at a different account. |
| pgvector | A vector database | Postgres is already here. |
| Cache is opt-in, threshold 0.98 | On for everyone | Even at 0.98, 9.1% of hits were wrong on the test set. |
| One EC2 server with Docker Compose | ECS, RDS and ElastiCache | Several times cheaper, and the same setup as on a laptop. No spare copy, which a demo can live with. |
| Session Manager | SSH | No open port 22 and no key file to lose. |
