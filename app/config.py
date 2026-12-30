import os
import tomllib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    timeout_s: float
    fake: bool = False
    api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Target:
    """One provider that can serve a model, and what it charges (USD per 1M tokens)."""

    provider: Provider
    model: str
    input_price: float
    output_price: float
    # Request fields this model rejects, left out before sending.
    omit: tuple[str, ...] = ()

    def cost_nanos(self, input_tokens: int, output_tokens: int) -> int:
        # $1 per 1M tokens is 1000 nano-dollars per token. Integers avoid float drift in totals.
        return round((input_tokens * self.input_price + output_tokens * self.output_price) * 1000)


@dataclass(frozen=True)
class Config:
    providers: dict[str, Provider]
    routes: dict[str, list[Target]]


def load_config(path: str, demo_mode: bool) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    providers = {}
    for name, p in raw["providers"].items():
        key_env = p.get("api_key_env")
        api_key = os.environ.get(key_env) if key_env else None
        fake = p.get("fake", False)
        if (key_env and not api_key) or (demo_mode and not fake):
            continue
        providers[name] = Provider(name, p["base_url"], p["timeout_s"], fake, api_key)

    routes = {}
    for model, targets in raw["models"].items():
        unknown = {t["provider"] for t in targets} - raw["providers"].keys()
        if unknown:
            raise ValueError(f"model {model!r} uses unknown providers: {sorted(unknown)}")
        usable = [
            Target(
                providers[t["provider"]],
                t["model"],
                t["input_price"],
                t["output_price"],
                tuple(t.get("omit", ())),
            )
            for t in targets
            if t["provider"] in providers
        ]
        if usable:
            routes[model] = usable
    return Config(providers, routes)
