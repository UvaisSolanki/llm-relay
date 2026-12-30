"""How often does the semantic cache hit, and how often is the hit wrong?

Uses Quora question pairs labelled by people as "same question" or not. Picture question 1 as
cached and question 2 as newly asked:
  hit rate       = same-question pairs the cache would serve / all same-question pairs
  wrong-hit rate = different-question pairs it would serve / everything it would serve

The threshold is chosen on one half of the data and reported on the other half. Choosing and
reporting on the same pairs would make the result look better than it is.

Run: uv run python -m evals.semantic_cache
"""

import json
from pathlib import Path

import httpx
from fastembed import TextEmbedding

from app.cache import MODEL

PAIRS = 2000
MAX_WRONG_HIT_RATE = 0.10
DATA = Path(__file__).parent / "data" / "qqp.json"  # git-ignored: not ours to redistribute
URL = "https://datasets-server.huggingface.co/rows"


def load_pairs() -> list[dict]:
    if not DATA.exists():
        rows = []
        with httpx.Client(timeout=30) as client:
            for offset in range(0, PAIRS, 100):
                query = {"dataset": "nyu-mll/glue", "config": "qqp", "split": "validation"}
                response = client.get(URL, params={**query, "offset": offset, "length": 100})
                rows += [r["row"] for r in response.raise_for_status().json()["rows"]]
        DATA.parent.mkdir(exist_ok=True)
        DATA.write_text(json.dumps(rows))
    return json.loads(DATA.read_text())


def rates(scored: list[tuple[float, int]], threshold: float) -> tuple[float, float, int]:
    served = [same for score, same in scored if score >= threshold]
    right = sum(served)
    hit_rate = right / sum(same for _, same in scored)
    return hit_rate, (len(served) - right) / len(served) if served else 0.0, len(served)


def main() -> None:
    pairs = load_pairs()
    texts = [p["question1"] for p in pairs] + [p["question2"] for p in pairs]
    vectors = list(TextEmbedding(MODEL).embed(texts))  # unit length, so dot product = cosine
    firsts, seconds = vectors[: len(pairs)], vectors[len(pairs) :]
    scored = [(float(a @ b), p["label"]) for a, b, p in zip(firsts, seconds, pairs, strict=True)]
    tune, test = scored[::2], scored[1::2]

    print(f"{len(tune)} tuning pairs, {len(test)} test pairs\n")
    print("threshold | tune: hit  wrong | test: hit  wrong  served")
    chosen = None
    for step in range(80, 100):
        t = step / 100
        hit, wrong, _ = rates(tune, t)
        test_hit, test_wrong, served = rates(test, t)
        print(
            f"   {t:.2f}   |  {hit:6.1%} {wrong:6.1%} |  {test_hit:6.1%} {test_wrong:6.1%}  {served}"
        )
        if chosen is None and wrong <= MAX_WRONG_HIT_RATE:
            chosen = t
    print(
        f"\nLowest threshold with at most {MAX_WRONG_HIT_RATE:.0%} wrong hits on tuning: {chosen}"
    )

    print("\nClosest different-question pairs (what a wrong hit looks like):")
    wrong_pairs = sorted(
        ((s, p) for (s, same), p in zip(scored, pairs, strict=True) if not same),
        key=lambda x: -x[0],
    )
    for score, p in wrong_pairs[:5]:
        print(f"  {score:.3f}  {p['question1']}  |  {p['question2']}")


if __name__ == "__main__":
    main()
