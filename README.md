# LLM Relay

[![CI](https://github.com/UvaisSolanki/llm-relay/actions/workflows/ci.yml/badge.svg)](https://github.com/UvaisSolanki/llm-relay/actions/workflows/ci.yml)

A server that sits between your apps and LLM providers. Apps speak the OpenAI API to it. When a
provider fails, it moves requests to another one, and the app never notices.

![A chat that keeps answering after its provider is switched off](docs/demo.gif)

## Try it

You need Docker. No API keys: the demo uses two fake providers.

```
git clone https://github.com/UvaisSolanki/llm-relay.git
cd llm-relay
docker compose up -d --build --wait
```

Open <http://127.0.0.1:8000>, ask something, switch **alpha** to **Down**, and ask again. The second
answer comes from beta. **Mission control** shows the route, time and cost of every request.

In the demo each browser is a separate visitor with its own switches, request list and rate limit, reset
after 30 minutes away. Calls from scripts, like the one below, count as another visitor and don't show
on your page.

The fake providers only know a few prepared answers. For real ones, see
[Use real providers](#use-real-providers).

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
- **Chat.** Talk to a model through the relay, and see which provider wrote each answer. Pick an answer
  style (short, detailed, step by step, or visual with diagrams). Chats are saved in your browser.
- **Mission control.** A live view of every request, with switches to take providers down.

## How it works

```mermaid
flowchart LR
    app[Your app] -->|OpenAI API| relay[LLM Relay]
    relay -->|1st choice| a[Provider A]
    relay -->|if A fails| b[Provider B]
    relay --- redis[(Redis<br>rate limits)]
    relay --- pg[(Postgres<br>keys, budgets,<br>log, cache)]
    relay <-->|chat, live events| ui[Web page]
```

| Path | Contents |
|---|---|
| `app/relay.py` | Failover, retries and streaming |
| `app/breaker.py` | Circuit breaker |
| `app/main.py` | HTTP API |
| `app/visitors.py` | A private relay for each demo visitor |
| `app/store.py`, `app/limits.py` | Keys, budgets and log in Postgres; rate limits in Redis |
| `app/cache.py` | Semantic cache |
| `fake_provider/` | A pretend provider with an off switch |
| `web/` | Chat and mission control |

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

## Use real providers

Copy `.env.example` to `.env`, set `DEMO_MODE=0`, make up an `ADMIN_TOKEN`, and add one or more keys.
The `chat` model tries them in this order:

| Order | Provider | Model | Cost |
|---|---|---|---|
| 1 | Groq | `openai/gpt-oss-20b` | Free plan with daily limits |
| 2 | OpenAI | `gpt-6-luna` | Paid: $0.10 in, $0.50 out per 1M tokens |
| 3 | Anthropic | `claude-haiku-5-5` | Paid: $0.10 in, $0.50 out per 1M tokens |

Restart with `docker compose up -d --wait`, open the page and enter your admin token. Chat then has
its own limit of 60 requests a minute and a $5 monthly budget. Switching a real provider to **Down**
only pretends: the relay acts as if it failed, so you can watch the next one take over.

To let another app use the relay, give it its own key:

```
docker compose exec relay python -m app.keys create --name my-app --rpm 60 --budget-usd 5
```

The `sql` model has the same providers in another order, and `gpt-oss-20b`, `gpt-6-luna` and
`claude-haiku-5-5` each use one provider only. If a model rejects an option such as `temperature`, list it
under `omit` in `relay.toml` and the relay leaves it out for that model.

To change models or add another OpenAI-compatible provider, edit [relay.toml](relay.toml). A new
provider's key also needs a line in `compose.yaml`.

## Deploy to AWS

This costs money while it runs: about $17.50 a month in `us-east-1` for the server ($12.26), public
IP address ($3.65) and disk ($1.60). AWS advertises a free trial covering `t4g.small` until the end
of 2027, which would leave about $5.25. Prices checked in December 2026.

Terraform only uses an AWS profile named `personal`, never the default one, and stops unless that
profile belongs to the account ID you give it. Create the profile with
`aws configure --profile personal`.

```
cd infra
terraform init
terraform apply -var aws_account_id=123456789012 -var alert_email=you@example.com
```

It creates the budget alert before the server. The demo loads fake providers only, so visitors can't
spend your credits. Remove everything with:

```
terraform destroy -var aws_account_id=123456789012 -var alert_email=you@example.com
```

## Develop

Needs [uv](https://docs.astral.sh/uv/), Node 24 and Docker.

```
docker compose up -d --wait postgres redis
uv sync
uv run pytest
```

For the dashboard, start the whole stack, then run `npm install` and `npm run dev` in `web`.
`npm test` there needs Google Chrome.

## Limits

- Text only: images and audio are rejected, because their cost can't be capped from the request size.
- A stream that breaks after its first word ends with an error. Switching then would join two
  different answers together.
- Circuit state and dashboard events live in one process, so run one copy of the relay for now.
