FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Dependencies first, so editing the source does not reinstall them.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
RUN uv sync --frozen --no-dev

ENV AGENT_HOST=0.0.0.0 AGENT_PORT=8000
EXPOSE 8000

CMD ["uv", "run", "--frozen", "--no-dev", "--no-sync", "sim-agent"]
