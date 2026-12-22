# 领域工具交互指南维护

[打开单文件 HTML](../plant-tools.html)。可离线打开，不连接 MCP，不包含凭据，不进入 Agent 上下文。

## 来源与生成

- `shared/home-energy/assets/tool-schemas.json`：七个工具的规范输入、输出及错误结构。
- `shared/home-energy/assets/canonical-plant-schema.json`：Snapshot 外部引用。
- `docs/design/plant-tool-capability-architecture.md`：各工具核心设计说明。
- 本目录 `content.json`：中文字段导读、导航与人工构造示例；不是第二份机器契约。
- 本目录 `template.html`：原生 CSS/JavaScript 交互模板，无远程依赖。

```bash
.venv/bin/python scripts/build_plant_tool_guide.py
.venv/bin/python scripts/build_plant_tool_guide.py --check
.venv/bin/pytest -q tests/test_plant_tool_guide.py
```

只修改来源后重新生成，不直接改输出 HTML。生成器展开各工具实际引用的结构，保留条件约束；原始规范和来源 SHA-256 同时嵌入页面。测试校验每个示例的模型请求 / 响应、Snapshot 引用展开与生成结果一致性。示例通过 Schema 不代表平台真实执行、业务物理验证或评测 Gold。

## 交互与边界

全局搜索检索工具、字段、中文说明；工具详情可切换设计、模型输入、响应、示例、内部请求和错误。结构支持展开 / 收起和字段高亮，JSON 支持复制。浏览器不允许剪贴板时会选中文本并提示手动复制。可打印当前视图，不代表打印全部折叠内容。

必填标记相对于父对象；oneOf / allOf 与条件规则另行显示，不把条件必填误写成无条件必填。时间跨度、点数预算等语义约束还需结合设计说明，不能仅靠 Schema 校验。

视觉采用浅色技术手册、能源绿和低装饰布局；中文使用系统字体，代码使用本地等宽字体。避免字体/CDN 下载，确保单文件可移交。窄屏导航横向滚动，JSON 自动换行。
