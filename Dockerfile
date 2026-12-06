# Production image for the game server (deployed on Fly.io, see fly.toml).
FROM python:3.12-slim

# uv, pinned to the version used to write uv.lock
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY app ./app
COPY static ./static
COPY data ./data

RUN useradd --create-home --uid 1000 game
USER game

EXPOSE 8000

# One process, one worker: all game state lives in memory in this process.
# --proxy-headers: trust Fly's proxy so join links / QR codes use https.
CMD ["/app/.venv/bin/uvicorn", "app.main:app", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", \
     "--ws-max-size", "65536", \
     "--timeout-graceful-shutdown", "5"]
