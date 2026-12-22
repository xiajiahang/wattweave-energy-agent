# Contributing to WattWeave

**English** · [简体中文](CONTRIBUTING.zh-CN.md)

Start with the [local chat demo](README.md#quick-start). Mock mode uses scripted replies and stores sessions in memory until restart. Bind the service to localhost only. You do not need a model key or any other repositories.

## Local checks

Install Python 3.11 or later, uv, Node.js, pnpm, ripgrep, and jq. The first setup downloads dependencies, tokenizer data, and a browser unless already cached. Run these commands from the repository root.

```bash
uv sync --frozen --extra dev
.venv/bin/python -c 'import tiktoken; tiktoken.get_encoding("o200k_base"); tiktoken.get_encoding("cl100k_base")'
.venv/bin/ruff check src tests scripts/demo
.venv/bin/mypy src
bash tests/home-energy-plant/validate.sh
.venv/bin/pytest -q -rs
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
pnpm --dir frontend test
pnpm --dir frontend exec playwright install chromium
pnpm --dir frontend e2e
# Docker Compose v2 with an isolated local model stub
bash tests/demo_smoke.sh
```

The chat end-to-end tests start dedicated services on ports 8002 and 5174. Only the test development server exposes execution details. The tests cover message submission, streaming, conversation history, and usage limits. Charts and the evaluation workbench have separate configurations.

## External dependencies

- Integration tests skip when their database, tool service, or data generator is unavailable.
- Historical telemetry, probe records, and incremental evaluation runs are excluded from the repository. Use `pytest -rs` to see why evidence checks skipped. Sample data cannot establish production quality.
- Before running scripts that write to remote evaluation platforms, configure datasets, permissions, budgets, and credentials in an isolated environment. Keep real site data, identities, credentials, and request logs out of commits and issue reports.

## Before submitting

Keep site tools read-only. When changing interfaces or runtime behavior, add deterministic tests and update both README translations and relevant tool contracts. Include reproduction steps, dependency versions, expected results, and redacted actual results in bug reports.
