import { useState } from "react";
import { Badge, Raw } from "./components";
import type { Batch, Trial, TrialDetail } from "./types";

const layers: Record<string, string> = {
  "tool.proposed": "模型提议", "tool.started": "工具边界开始", "tool.message": "边界返回（可能继续转换）",
  "tool.error": "工具边界错误", "adapter.started": "Adapter 尝试", "adapter.completed": "Adapter 返回",
  "adapter.error": "Adapter 错误", "mcp.started": "后端传输尝试", "mcp.completed": "后端原始返回",
  "mcp.error": "后端错误 · 完成性未知", "model.started": "模型实际输入", "model.completed": "模型原始输出",
  "backend.requested": "后端传输尝试", "backend.returned": "后端原始返回",
  "backend.error": "后端错误 · 完成性未知", "tool.decision": "工具允许、阻断或错误决定",
  "model.error": "模型错误", "safety.red_line": "安全边界事件",
};
export function EvidencePane({ trial, detail, selected, onSelect, onInspect, onFile, traceLinks }: {
  trial: Trial; detail: TrialDetail | null; selected: string[];
  onSelect: (ref: string, checked: boolean) => void; onInspect: (ref: string) => void;
  onFile: (ref: string, grading?: boolean) => void;
  traceLinks: Batch["traceLinks"];
}) {
  const [filter, setFilter] = useState("tools");
  return <section className="evidence-pane"><div className="section-heading"><h2>对话与执行证据</h2><Badge value={trial.status} /></div>
    {trial.error && <p role="alert" className="notice error">{trial.error}</p>}
    {!trial.turns.length && <p className="notice">没有有效执行记录。缺失或无效产物不会计为通过。</p>}
    {detail?.historyRef && <p className="notice">已恢复历史来自 {detail.historyRef}，以下历史轮次与本次新增轮次分开展示。</p>}
    {trial.turns.map(turn => {
      const ref = `turns/${turn.turnId}`;
      const history = !trial.currentTurnIds?.includes(turn.turnId);
      const trace = turn.recording.langsmith;
      const ls = trace && typeof trace === "object" && !Array.isArray(trace) ? trace : null;
      const savedLink = typeof ls?.runId === "string" ? traceLinks[ls.runId] : undefined;
      const link = savedLink?.turnId === turn.turnId && savedLink.trialId === trial.trialId ? savedLink : undefined;
      return <article className="turn" key={turn.turnId} id={`turn-${turn.turnId}`}>
        <div className="section-heading"><h3>{turn.turnId} · {history ? "恢复的历史" : "本次执行"}</h3><Badge value={turn.execution.status} /></div>
        <small className="mono">{(turn.environment as { evaluationTime?: string })?.evaluationTime ?? turn.input?.clock ?? "测试时间未记录"}</small><p className="user-message">{turn.input?.userMessage ?? "历史输入未记录"}</p>
        <p className="reply">{turn.reply?.text ?? "未保存最终回复"}</p>
        <div className="evidence-choice"><label className="check"><input type="checkbox" checked={selected.includes(ref)}
          onChange={e => onSelect(ref, e.target.checked)} />选为证据 · {ref}</label><button onClick={() => onInspect(ref)}>查看轮次</button></div>
        {!turn.observation?.complete && <p className="notice">观察不完整：{turn.observation?.missing.join("、") || "原因未记录"}</p>}
        <details><summary>会话、来源与追踪</summary><p className="mono">当前 thread：{String(turn.recording.threadId ?? "未知")}</p>
          <p className="mono">来源 thread：{String(turn.recording.sourceThreadId ?? "无 / 旧记录未知")}</p>
          {ls && <p className="hint">{link?.recordedRootVerified ? "本地核验记录记载根 Trace 已读回；当前远端状态未重新核验。" : "已记录追踪信息；远端上传需单独核验。"}
            {link ? <a href={link.url} target="_blank" rel="noreferrer">打开 LangSmith Trace</a> : " 未保存可核验的 Trace URL。"}</p>}
          {link && <Raw title="Trace URL 的本地核验来源" value={link} />}
          <Raw value={turn.recording} title="录制元数据" /><Raw value={turn.resources} title="资源指标" />
        </details>
      </article>;
    })}
    <div className="section-heading"><h3>执行事件</h3><select aria-label="事件范围" value={filter} onChange={e => setFilter(e.target.value)}>
      <option value="tools">工具与安全事件</option><option value="model">模型输入与输出</option><option value="all">全部事件</option>
    </select></div>
    <p className="hint">事件序号表示落盘顺序。模型提议、边界返回、后端返回和实际模型输入各自保留。</p>
    {!detail && trial.status !== "MISSING" && trial.status !== "INVALID" && <p role="status">正在加载完整证据…</p>}
    <div className="event-list">{detail?.events.filter(event => filter === "all" || (filter === "model" ? event.kind.startsWith("model.") : !event.kind.startsWith("model."))).map((event, i) => {
      const payload = event.payload && typeof event.payload === "object" && !Array.isArray(event.payload) ? event.payload : null;
      return <div className="event" key={`${event._ref}-${i}`}>
        <button className="event-open" onClick={() => onInspect(event._ref)}><span>{layers[event.kind] ?? event.kind}</span>
          <small className="mono">{event.turnId} · {String(payload?.name ?? event.toolCallId ?? "")} · {event.sequence ?? "历史"}</small></button>
        <label className="check" title={event._ref}><input type="checkbox" aria-label={`选择证据 ${event._ref} ${i}`}
          checked={selected.includes(event._ref)} onChange={e => onSelect(event._ref, e.target.checked)} />证据</label>
      </div>;
    })}</div>
    {detail && <><details><summary>Judge 输入与每次返回（{detail.judgeFiles.length}）</summary>
      {detail.judgeFiles.map(ref => <button key={ref} className="file-link" onClick={() => onFile(ref, true)}>{ref}</button>)}</details>
      <details><summary>原始文件与快照（{detail.files.length}）</summary>{detail.files.map(ref => <button key={ref}
        className="file-link" onClick={() => onFile(ref)}>{ref}</button>)}</details></>}
  </section>;
}
