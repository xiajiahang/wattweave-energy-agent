FROM node:22-alpine AS web
WORKDIR /web
RUN npm install -g pnpm@10.15.1
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv==0.7.21
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --extra demo --no-install-project --no-cache
COPY LICENSE ./
COPY src/ src/
COPY scripts/ scripts/
COPY agents/ agents/
COPY skills/ skills/
COPY shared/ shared/
COPY --from=web /web/dist/ frontend/dist/
ENV PYTHONPATH=/app/src
USER 10001:10001
EXPOSE 8080
CMD [".venv/bin/python", "-m", "uvicorn", "scripts.demo.app:create", "--factory", "--host", "0.0.0.0", "--port", "8080"]
