from fastapi import FastAPI

app = FastAPI(title="LLM Relay")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
