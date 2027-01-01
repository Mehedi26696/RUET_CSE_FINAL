FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS base
FROM base AS builder
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
FROM base AS runtime
WORKDIR /app
RUN useradd --create-home golden
COPY --from=builder --chown=golden:golden /app/.venv /app/.venv
COPY --chown=golden:golden . .
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER golden
ENTRYPOINT ["sh", "entrypoint.sh"]
