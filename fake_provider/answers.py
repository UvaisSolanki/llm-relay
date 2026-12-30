"""Prepared answers, so the demo reads like a chat without calling a real model."""

ANSWERS = {
    ("relay", "gateway"): (
        "An LLM relay sits between your app and the companies that run AI models.\n\n"
        "- **It stays up.** If one provider fails, it asks another.\n"
        "- **It caps spending.** Each app gets its own key, rate limit and budget.\n"
        "- **It keeps a record.** You can see what every request cost and where it went.\n\n"
        "Your app talks to one address and never has to know which provider answered."
    ),
    ("circuit", "breaker"): (
        "Think of the fuse box at home. When something goes wrong, the breaker cuts the power "
        "so one fault can't burn the house down.\n\n"
        "The relay does the same with a failing provider:\n\n"
        "1. **Closed:** all is well, requests flow.\n"
        "2. **Open:** three failures in a row, so it stops asking.\n"
        "3. **Half-open:** after ten seconds it sends one test request. If that works, "
        "the circuit closes again."
    ),
    ("stream", "word by word"): (
        "Models write one small piece at a time. **Streaming** sends you each piece as soon as "
        "it exists, instead of waiting for the whole answer.\n\n"
        "The total time is the same, but you start reading almost at once. It uses a plain "
        "HTTP response that stays open:\n\n"
        '```\ndata: {"delta": "Hello"}\ndata: {"delta": " there"}\ndata: [DONE]\n```'
    ),
    ("poem", "haiku"): (
        "*Signals at midnight*\n\n"
        "One line falls silent.  \nThe points swing, the lamp turns green,  \nand no one wakes up."
    ),
}

FALLBACK = (
    "I'm a practice provider, so I only know a few prepared answers. Ask me about the "
    "**relay**, **circuit breakers** or **streaming**, or ask for a **poem**.\n\n"
    "While I'm typing, try switching me off and sending another message."
)


def answer(question: str) -> str:
    question = question.lower()
    for keywords, text in ANSWERS.items():
        if any(word in question for word in keywords):
            return text
    return FALLBACK
