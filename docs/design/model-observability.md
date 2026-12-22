# 模型调用观测

**Status:** Current — 确定性工程验证；真实网关验收另行进行

**Updated:** 2026-10-05

本规格拥有 HTTP 聊天链路的推理摘要、客户端首输出延迟、输入 token 组成和调试读取语义。
原提案（未随本版提供）保留设计与审核过程。
观测不进入模型上下文，不影响 Plant Tool 选择或 Usage Guard 结算。

## 配置

在 `.env` 中设置，重新装配/重启后生效。默认关闭：

```dotenv
WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=false
MODEL_REASONING_SUMMARY=off
WATTWEAVE_AGENT_MODEL_OBSERVATION_INPUT_SNAPSHOT_ENABLED=false
```

总开关关闭时不创建采集器、不编码输入、不请求摘要、不写观测记录，读取接口不返回历史数据。
`MODEL_REASONING_SUMMARY` 接受 `off / auto / detailed`；非法值由 Settings 拒绝。
总开关开启且 summary 非 off 时，主 Agent 显式使用 Responses API 和 `responses/v1` 内容块，
历史压缩使用独立、不请求 summary 的模型实例；标题保持原有非流式配置。
网关必须支持 Responses 和所选摘要模式；失败沿用模型不可用错误，不静默改回不支持摘要的路径。
推理摘要是模型提供的概要，不能用于查看原始内部思维 token。

开启观测的配置示例：

```dotenv
WATTWEAVE_AGENT_MODEL_OBSERVATION_ENABLED=true
MODEL_REASONING_SUMMARY=auto
```

输入全文快照另行开启；只保存输入字段，不保存消息 artifact、内部身份或来源标签，
`encrypted_content` 始终脱敏并在快照中声明。关闭快照仍保存模型返回的摘要。[追踪平台](tracing-observability.md)与成本保护各自独立；本地快照开关不控制远端 callback 的输入输出记录。
实际启用状态由部署环境决定，不在规格中记录本机开关。

## Tokenizer 准备

组成统计只读取本地资源，不在请求中下载 tokenizer。
部署准备时使用项目虚拟环境预缓存：

```bash
.venv/bin/python -c 'import tiktoken; tiktoken.get_encoding("o200k_base"); tiktoken.get_encoding("cl100k_base")'
```

默认资源目录是 Python 临时目录下的 `data-gym-cache`。可通过 `TIKTOKEN_CACHE_DIR` 指定持久目录，
准备命令和服务须使用同一目录。目录缺失、资源损坏或编码不可用时，组成显示 unavailable，
时间与 provider usage 继续采集。资源校验和、分词表达式与 tiktoken 0.x 的公开编码描述保持一致；
升级依赖时须复核。内存中按编码和目录缓存编码器。

## 指标

每轮创建独立 `ModelObservationCollector`，按 callback run ID 隔离调用。
调用标记为 `agent / conversation_summary / title`；SDK 内部重试并非独立可见调用。
耗时用单调时钟，事件时间为 UTC ISO。

| 字段 | 定义 |
|---|---|
| `first_token_time` | 客户端收到首个有效模型 chunk 的时间点 |
| `model_ttft_ms` | callback 模型开始到首个有效 chunk；包含网络、网关和可能的内部重试等待 |
| `first_output_kind` | `reasoning_summary / answer_text / tool_call_arguments` |
| `first_reasoning_ms / first_answer_ms` | 单次调用首次非空摘要 / 正文的等待 |
| `model_duration_ms` | 模型开始至完成、失败或取消 |
| `turn_first_answer_ms` | HTTP 身份与消息校验完成到主 Agent 首次正文；包含工具前说明 |
| `turn_duration_ms` | 同上到 Agent 执行结束；不包含独立后台标题 |

空 chunk、仅工具名和结构事件不触发 TTFT。非流式调用的首输出保持 null。
历史摘要和标题不触发整轮正文等待。chunk 可以含多个 token，此指标不等于 provider 内部首 token 生成时间。
取消时保留部分摘要与已观察字段；未报告 usage 保持 null，真实 0 保留 0。

摘要流式增量按内容块与 summary index 合并，最终内容校准全文；完成为 returned，
收到部分后失败/取消为 partial，请求后未返回为 empty，未请求为 not_requested。
公开 messages/values 排除推理块，图状态保留协议回放项，摘要只出现在调试读取中。

## 输入组成

采集 callback 可见的最终 adapter messages、绑定工具 schema 和旧式 functions；
不是原始会话状态，也不声称是最终网络序列化 payload。

| 分组 | 来源 |
|---|---|
| `base_prompt / knowledge_index / plant_time` | 由各运行时装配者提供的精确片段，在最终 SystemMessage 中仍完整存在时计入 |
| `framework_instructions` | 主 Agent SystemMessage 的其余框架上下文 |
| `tool_definitions` | callback 中实际绑定的 tools / functions |
| `user_messages` | 最终用户消息；另记录 current/history 估算子项 |
| `assistant_history` | 历史 Assistant 内容与工具参数 |
| `skill_references` | tool-call ID 可追溯至 `read_file`，路径属于实际 Skill 或 `/shared/` 挂载 |
| `plant_tool_results` | tool-call ID 可追溯至注册 Plant Tool 的最终内联结果 |
| `conversation_summary` | 框架明确标记 `lc_source=summarization` 的替代历史消息 |
| `other` | 无法追溯的结果、卸载后引用、辅助模型系统输入和估算的角色封装 |

来源是旁路信息，不增加模型可见文字。卸载 middleware 给替代消息附内部来源标签，
仅统计最终引用，不重新读取卸载前全文。Tool call 历史已丢失或片段被改变时不会用关键词猜测。
未识别模型采用 `o200k_base` 并显示 fallback；已识别编码不在本地支持集合时显示 unavailable。

provider 的 input/output/total/cache/reasoning 是已报告事实；cache 是 input 子集，reasoning 是 output 子集。
组 token 是文本/schema 分词估算，角色封装也是近似；不等同 provider 精确 payload 编码。
份额分母为组估算之和，保留实际 input 减估算的差值，不按比例分摊差值。
各调用重复的常驻输入重复计入；整轮按用途累计 usage，每个字段标明完整或部分。

## 存储与读取

PostgreSQL App 表 `agent_observation_turns` 和 `agent_model_observations` 分别保存轮次与调用。
主 Agent 调用终止时 upsert，轮次结束保存汇总。后台标题使用独立采集器，以任务标识创建用途为 `title` 的独立观测轮次，任务结束后保存标题调用和汇总；不并发补写主聊天轮次。标题观测写入移至工作线程并限制等待，失败不阻止标题生成或聊天。删除会话通过外键级联清理。
假服务采用独立的内存存储，不能代替数据库验收。checkpoint 表仍由 LangGraph 拥有。

`GET /threads/{thread_id}/model-observations` 沿用鉴权和所有权检查，支持 `turn_id`、
`limit`（1–100，默认 20）和 `offset`，返回 `next_offset`。关闭时返回 enabled=false/空数组。
读取失败返回 unavailable，保存失败日志不含输入全文；轮次记录以 incomplete 标记已知保存缺口。
数据库故障或进程崩溃可能丢失尚未保存的数据，观测失败不会使回答失败。

开发构建显式设置 `VITE_AGENT_DEBUG=true` 时，聊天底部有折叠的“模型调用观测”，按轮次与调用展示计时、实际 usage、估算组成、摘要和可选快照。
本轮结束后读取，约 31.5 秒后再读取后台标题观测；可加载更早记录。没有专用实时摘要 SSE。

## 验证边界

确定性测试覆盖配置门控、TTFT/正文/工具参数、摘要校准、缺失 usage、来源与卸载、
离线 tokenizer、真实 adapter callback 输入、会话接口和 PostgreSQL 重开/幂等更新/级联删除。
前端验证隐藏、null/0 与份额展示。真实模型未调用，部署网关的 Responses 兼容性、
真实摘要内容和对延迟的影响仍须另行验收。
