FROM ghcr.io/astral-sh/uv:0.12.23 AS uv

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

COPY --from=uv /uv /uvx /bin/

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY . .
RUN uv sync --locked --no-dev

RUN groupadd --system escence \
    && useradd --system --gid escence --home-dir /app --shell /usr/sbin/nologin escence \
    && chown -R escence:escence /app

USER escence

EXPOSE 8000

CMD ["sh", "-c", "uvicorn escence.api.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
