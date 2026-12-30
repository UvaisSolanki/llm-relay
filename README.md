# LLM Relay

[![CI](https://github.com/UvaisSolanki/llm-relay/actions/workflows/ci.yml/badge.svg)](https://github.com/UvaisSolanki/llm-relay/actions/workflows/ci.yml)

A server that sits between your apps and LLM providers. Apps speak the OpenAI API to it. When a
provider fails, it moves requests to another one, and the app never notices.

![Requests moving to a second provider after the first is switched off](docs/demo.gif)

## Try it

You need Docker. No API keys: the demo uses two fake providers.

```
git clone https://github.com/UvaisSolanki/llm-relay.git
cd llm-relay
docker compose up -d --build --wait
```

Open <http://127.0.0.1:8000>, tick **Keep sending requests**, then switch **alpha** to **Down**.

It works with OpenAI client libraries, because it speaks the same API:

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="rk_demo")
reply = client.chat.completions.create(
    model="demo", messages=[{"role": "user", "content": "Hello"}]
)
```

## What it does

- **Failover.** Retries temporary errors once, then tries the next provider. This covers streams too,
  up to the first word of the answer.
- **Circuit breaker.** After 3 failures in a row it stops calling a provider, then tests it with one
  request every 10 seconds until it recovers.
- **API keys** with a request rate limit and a monthly budget each.
- **Budgets that hold under load.** The worst-case cost is reserved before each request and
  corrected afterwards, so parallel requests can't overspend together.
- **Request log** with tokens, cost, latency and every provider tried. Prompts are not logged.
- **Semantic cache.** Optionally reuses an answer when a new question means the same thing.
- **Mission control.** A live view of requests, with switches to break the fake providers.

## How it works

```mermaid
flowchart LR
    app[Your app] -->|OpenAI API| relay[LLM Relay]
    relay -->|1st choice| a[Provider A]
    relay -->|if A fails| b[Provider B]
    relay --- redis[(Redis<br>rate limits)]
    relay --- pg[(Postgres<br>keys, budgets,<br>log, cache)]
    relay -->|live events| ui[Mission control]
```

| Path | Contents |
|---|---|
| `app/relay.py` | Failover, retries and streaming |
| `app/breaker.py` | Circuit breaker |
| `app/main.py` | HTTP API |
| `app/store.py`, `app/limits.py` | Keys, budgets and log in Postgres; rate limits in Redis |
| `app/cache.py` | Semantic cache |
| `fake_provider/` | A pretend provider with an off switch |
| `web/` | Dashboard |

The reasons behind the main choices are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Measurements

**Load test.** 20 parallel clients, 12 seconds per run, everything on one Windows laptop in Docker,
non-streaming requests, and fake providers that take about 120 ms to answer.

| | Requests/s | p50 | p95 | Failed |
|---|---|---|---|---|
| Straight to the provider | 160 | 124 ms | 135 ms | 0 of 1,920 |
| Through the relay | 146 | 134 ms | 158 ms | 0 of 1,756 |
| Through the relay, provider killed halfway | 146 | 134 ms | 159 ms | 0 of 1,750 |

So the relay adds about 10 ms at the median. This measures overhead at a fixed load, not the
maximum throughput. Rerun it with `docker compose --profile loadtest run --rm loadtest`.

**Semantic cache.** Measured on 2,000 Quora question pairs that people labelled as the same question
or not. The threshold was chosen on half of them. These results are from the other half:

| Similarity threshold | Same questions served from cache | Served answers that were wrong |
|---|---|---|
| 0.90 | 59.6% | 21.6% |
| 0.95 | 31.1% | 17.3% |
| **0.98 (used)** | **14.1%** | **9.1%** |

Similar wording is not the same as the same meaning. One pair scored 0.997: "Do dominant *vendors*
ever force *customers* to sign non-competes?" and the same question with the two swapped. Quora
pairs are deliberately tricky, so ordinary traffic may do better, but this is why the cache is off
unless a request asks for it with the header `x-relay-cache: on`. The 9.1% comes from only 55
served answers, so treat it as rough. Rerun it with `uv run python -m evals.semantic_cache`.

## Use a real provider

Copy `.env.example` to `.env`, then set `DEMO_MODE=0`, an `ADMIN_TOKEN` you make up, and a
`GROQ_API_KEY`. Restart, and create a key:

```
docker compose up -d --wait
docker compose exec relay python -m app.keys create --name my-app --rpm 60 --budget-usd 5
```

That enables the `gpt-oss-20b` model. To add any other OpenAI-compatible provider, edit
[relay.toml](relay.toml) and pass its key to the `relay` service in `compose.yaml`.

## Deploy to AWS

This costs money while it runs: about $17.50 a month in `us-east-1` for the server ($12.26), public
IP address ($3.65) and disk ($1.60). AWS advertises a free trial covering `t4g.small` until the end
of 2027, which would leave about $5.25. Prices checked in December 2026.

```
cd infra
terraform init
terraform apply -var alert_email=you@example.com
```

It creates the budget alert before the server. The demo loads fake providers only, so visitors can't
spend your credits. Remove everything with:

```
terraform destroy -var alert_email=you@example.com
```

## Develop

Needs [uv](https://docs.astral.sh/uv/), Node 24 and Docker.

```
docker compose up -d --wait postgres redis
uv sync
uv run pytest
```

For the dashboard, start the whole stack, then run `npm install` and `npm run dev` in `web`.

## Limits

- Text only: images and audio are rejected, because their cost can't be capped from the request size.
- A stream that breaks after its first word ends with an error. Switching then would join two
  different answers together.
- Circuit state and dashboard events live in one process, so run one copy of the relay for now.
