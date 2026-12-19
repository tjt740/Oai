FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy TZ=Asia/Shanghai
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git libpq-dev gcc openssl tzdata \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/oai-browsers
RUN /app/.venv/bin/python -m playwright install --with-deps chromium
COPY main.py VERSION CHANGELOG.md LICENSE GROK2API_LICENSE ./
COPY api ./api
COPY services ./services
COPY utils ./utils
COPY scripts ./scripts
COPY web_dist ./web_dist
COPY bin/chatgpt-batch-login ./bin/chatgpt-batch-login
EXPOSE 80
CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "80", "--root-path", "/oai", "--proxy-headers"]
