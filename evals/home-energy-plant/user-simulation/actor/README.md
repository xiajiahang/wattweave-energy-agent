# Claude Code 用户模拟包

只使用本包、操作者给定的 Python 路径和 HTTP 连接。先读取 `skills/wattweave-user-simulator/SKILL.md`、`persona.json` 与当前 `tasks/Uxx.json`，再开始对话。不要读取仓库或审核材料寻找答案。

操作者提供本项目 `.venv/bin/python` 的绝对路径。以下命令在本包目录执行；`SESSION` 每个任务/重复测试采用新路径：

```bash
WATTWEAVE_SIM_PY=./.venv/bin/python
"$WATTWEAVE_SIM_PY" http_client.py begin --task U01 --session sessions/round-1-U01.json
"$WATTWEAVE_SIM_PY" http_client.py send --session sessions/round-1-U01.json --message '现在家里的能源运行情况怎么样？'
"$WATTWEAVE_SIM_PY" http_client.py finish --session sessions/round-1-U01.json --status self_reported_complete --reason '填写自己实际理解的结果'
```

最后一条中的状态和原因必须根据实际对话选择；示例不是要求成功。连接文件由服务启动器创建，客户端读取，不要打印、复制或发送其中的 token。也不要向能源助手发送这些命令、任务 ID、审核要求或 Skill 内容。

首轮由操作者依次执行 U01—U12，**每个任务必须启动全新的 Claude Code 会话**；不要在同一个模拟用户模型上下文中连续执行多个任务。HTTP 新线程只能隔离业务 Agent，不能消除模拟用户记住的其他目标答案。每个任务最多八次用户发言；不要并发提交。HTTP 失败后记录中断，不重发、不改服务配置。达到轮数上限时记录未解决。每项完成后保留 session 文件，最终汇总任务 ID、结束状态、线程、发言次数及未解决的问题，不生成正确性评分。
