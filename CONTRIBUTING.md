# 参与 WattWeave 开发

从 [README](README.md) 的本地模拟聊天开始。模拟服务使用内存数据和固定回答，重启后会话清空。请仅绑定本机回环地址。无需填写模型密钥，也无需启动其他仓库。

## 本地检查

准备 Python 3.11 或更高版本、uv、Node.js、pnpm、ripgrep 和 jq。首次安装依赖、分词资源和浏览器需要联网或已有缓存。以下命令在仓库根目录执行。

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
# Docker Compose v2，使用隔离的本地测试模型
bash tests/demo_smoke.sh
```

聊天端到端测试会在 8002 和 5174 端口启动独立测试服务，并仅在该开发服务器开启执行详情。它覆盖发送、流式回复、历史会话和用量限制。图表与评测工作台使用独立配置。

## 外部依赖

- 未配置外部数据库、工具服务或数据生成器时，对应集成测试会跳过。运行前检查 [项目上下文索引](docs/design/project-context-index.md) 中的路径和兼容版本。
- 历史遥测、探针记录与增量评测运行目录未随源码分发。缺失时相关证据检查会跳过，测试报告中可用 `-rs` 查看原因。示例数据不能证明线上质量。
- 请勿直接运行会写入远程评测平台的脚本。先在自己的隔离环境配置数据集、权限、预算和凭据。不要将真实电站数据、身份信息、密钥或调用记录放入提交或问题报告。

## 提交前

保持电站工具只读。修改接口或运行时行为时，补充确定性测试，并同步 [文档导航](docs/README.md) 指向的规范。报告问题时请附复现步骤、依赖版本、预期结果和脱敏后的实际结果。
