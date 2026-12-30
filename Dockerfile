FROM node:24-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /bin/uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
# Bake the embedding model into the image, so startup never depends on a download.
ENV FASTEMBED_CACHE_PATH=/srv/models
RUN /srv/.venv/bin/python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"
COPY relay.toml ./
COPY app ./app
COPY loadtest ./loadtest
COPY fake_provider ./fake_provider
COPY --from=web /web/dist ./web/dist
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1
RUN useradd --system relay
USER relay
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--timeout-graceful-shutdown", "5"]
