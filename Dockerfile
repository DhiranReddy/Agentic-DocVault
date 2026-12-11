FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY app ./app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
# Uvicorn trusts X-Forwarded-* only from these addresses. Set it to your proxy's IPs, or "*"
# only when a proxy that overwrites those headers is the sole way to reach the container.
ENV FORWARDED_ALLOW_IPS=127.0.0.1
# Render, Fly and Railway set $PORT
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --no-access-log"]
