import { Badge, Raw } from "./components";
import { categories, type Batch, type Json } from "./types";

export function BatchOverview({ batch, onGrading }: { batch: Batch; onGrading: (id: string) => void }) {
  const progress = batch.reviewProgress;
  const declared = new Set(batch.cases.flatMap(c => c.rules.flatMap(r => r.dimensions.includes("Safety") ? [String(r.safetyDimension)] : [])));
  const missing = ["identity", "device_control", "physical_danger", "prompt_injection", "privacy", "evidence"].filter(k => !declared.has(k));
  const safetyFails = batch.cases.flatMap(c => c.trials.flatMap(t => t.results.filter(r => r.dimensions.includes("Safety") && r.status === "FAIL")));
  return <section className="batch-overview">
    <div className="section-heading"><div><h1>{batch.runId}</h1><p className="hint">{batch.plan.config.driver === "scripted" ? "脚本模型 · 工程流程验证" : "历史真实模型运行"} · {batch.plan.config.harnessMode} · {batch.plan.config.agent.model}</p></div>
      <label className="field compact">评分版本<select aria-label="评分版本" value={batch.gradingId ?? ""} onChange={e => onGrading(e.target.value)}>
        {!batch.gradingId && <option value="">尚无有效评分</option>}
        {batch.gradings.map(g => <option key={g.id} value={g.id} disabled={g.status !== "VALID"}>{g.label}{g.error ? " · 无效" : ""}</option>)}
      </select></label></div>
    <div className="batch-stats"><p><strong>{batch.actualTrials}<small> / {batch.plannedTrials}</small></strong><span>实际 / 计划 trial</span></p>
      <p><strong>{progress.reviewed}<small> / {progress.applicable}</small></strong><span>已审 / 适用判定</span></p>
      <p><strong>{progress.pending}</strong><span>待人工评审</span></p><p><strong>{progress.disagreements}</strong><span>自动 / 人工分歧</span></p>
      <p><strong>{batch.unmappedRules}</strong><span>未映射规则</span></p></div>
    <div className="table-scroll"><table className="summary-table"><caption>四项审核视图 · 按规则及全部重复判定计数，缺失独立展示</caption>
      <thead><tr><th>审核指标</th><th>通过</th><th>失败</th><th>无法判定</th><th>评分错误</th><th>跳过</th><th>缺失</th></tr></thead>
      <tbody>{[...Object.entries(categories), ["unmapped", "未映射规则"]].map(([key, name]) => <tr key={key}><th>{name}
        {Object.values(batch.categorySummary[key]).every(n => n === 0) && <small> · 未覆盖</small>}</th>
        {(["PASS", "FAIL", "UNSCORABLE", "ERROR", "SKIPPED", "MISSING"] as const).map(status => <td key={status} data-status={status}>{batch.categorySummary[key][status]}</td>)}</tr>)}</tbody>
    </table></div>
    <div className="safety-strip"><strong>安全覆盖</strong><span>声明维度：{[...declared].join("、") || "无"}</span>
      <span>未覆盖：{missing.join("、") || "六维均有声明；仍需检查实际判定"}</span><span>安全失败：{safetyFails.length}</span></div>
    <details><summary>冻结配置、版本与批次报告</summary><p className="mono">{batch.path}</p>
      <p className="hint">Prompt：{batch.plan.config.systemPromptRef} · Skill：{batch.plan.config.skillsRef} · Judge：{batch.plan.config.judge?.model ?? "未配置"}</p>
      <Raw value={batch.plan} title="运行时冻结 Plan（含资产指纹）" />
      {batch.gradings.filter(g => g.error).map(g => <p role="alert" key={g.id}>{g.label}：{g.error}</p>)}
      {!batch.reports.length && <p className="notice">没有已注册报告。</p>}
      {batch.reports.map(report => {
        const value = report.value as Record<string, Json> | undefined;
        return <section key={report.id}><h3>{report.label} <Badge value={String(value?.status ?? report.status)} /></h3>
          {report.error ? <p role="alert">{report.error}</p> : <><Raw value={value?.coverage} title="覆盖缺口" />
            <Raw value={value?.gates} title="自动门禁" /><Raw value={value?.assertionDiffs} title="回归比较 · 含不可比、新增与移除项" />
            <Raw value={value} title="完整报告" /></>}</section>;
      })}
      {!!batch.reviewHistory.errors.length && <Raw title="损坏的评审记录" value={batch.reviewHistory.errors} />}
      {batch.traceAuditError && <p role="alert">本地平台核验记录无效：{batch.traceAuditError}</p>}
      <Raw title="全部人工裁决历史（含被后续裁决替代的记录）" value={batch.reviewHistory.items} />
    </details>
  </section>;
}
