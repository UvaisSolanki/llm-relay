# Decisions

| Choice | Alternative | Why |
|---|---|---|
| FastAPI | Express | Async Python suits a server that mostly waits on other servers. |
| uv with a lockfile | pip + requirements.txt | CI and laptops install identical versions, and it is fast. |
