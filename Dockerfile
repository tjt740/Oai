FROM golang:1.25-alpine AS login-build

WORKDIR /src
ARG TARGETOS=linux
ARG TARGETARCH
COPY login-core/go.mod login-core/go.sum ./
RUN go mod download
COPY login-core ./
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/chatgpt-batch-login .

FROM node:22-alpine AS web-build

WORKDIR /app/web-vue

COPY web-vue/package.json web-vue/package-lock.json ./
RUN npm ci

COPY web-vue ./
RUN npm run build

FROM python:3.13-slim AS app


ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    TZ=Asia/Shanghai \
    CHATGPT2API_THREAD_TOKENS=80

WORKDIR /app

# 安装系统依赖
# - git: Git 存储后端需要
# - libpq-dev: PostgreSQL 客户端库
# - gcc: 编译 psycopg2-binary 需要
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    libpq-dev \
    gcc \
    openssl \
    tzdata \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/oai-browsers
RUN /app/.venv/bin/python -m playwright install --with-deps chromium

COPY main.py ./
COPY VERSION ./
COPY CHANGELOG.md ./
COPY LICENSE GROK2API_LICENSE ./
COPY api ./api
COPY services ./services
COPY utils ./utils
COPY scripts ./scripts
COPY --from=web-build /app/web-vue/dist ./web_dist
COPY --from=login-build /out/chatgpt-batch-login ./bin/chatgpt-batch-login

EXPOSE 80

CMD ["/app/.venv/bin/uvicorn", "main:app", "--host", "0.0.0.0", "--port", "80", "--access-log"]
