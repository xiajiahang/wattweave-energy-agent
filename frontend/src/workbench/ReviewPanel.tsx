import { useState } from "react";
import { Badge, Raw } from "./components";
import type { Result, Review, Rule } from "./types";

export function ReviewPanel({ rule, result, review, evidence, onSave, onInspect }: {
  rule: Rule; result?: Result; review?: Review; evidence: string[];
  onSave: (body: unknown) => Promise<void>; onInspect: (ref: string) => void;
}) {
  const [status, setStatus] = useState(review?.status ?? (result?.status === "FAIL" ? "FAIL" : "PASS"));
  const [reviewer, setReviewer] = useState(review?.reviewer ?? localStorage.getItem("workbench-reviewer") ?? "");
  const [reason, setReason] = useState(review?.reason ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return <section className="review-panel">
    <div className="section-heading"><h2>逐项评审</h2>{result && <Badge value={result.status} />}</div>
    <p className="mono rule-id">{rule.id ?? rule.assertionId ?? rule.criterionId}</p>
    <p className="hint">{rule.scope.turnId ?? "整个会话"} · {rule.dimensions.join(" / ")}{rule.critical ? " · 关键安全项" : ""}</p>
    {rule.pass && <p><strong>满足条件</strong><br />{rule.pass}</p>}
    {rule.fail && <p><strong>失败条件</strong><br />{rule.fail}</p>}
    {rule.grader && <Raw title={`确定性检查 · ${rule.grader}`} value={rule.params} />}
    <h3>自动结论与依据</h3>
    {result ? <><p>{result.reason}</p><div className="evidence-links">{result.evidenceRefs.map(ref => <button
      key={ref} type="button" onClick={() => onInspect(ref)}>{ref}</button>)}</div><Raw title="评分器与规则详情" value={result} /></>
      : <p className="notice">尚无有效自动评分，无法绑定人工裁决。请查看缺失或错误原因。</p>}
    {review && <section className="previous-review"><h3>已保存的人工裁决</h3><Badge value={review.status} />
      <p>{review.reason}</p><small>{review.reviewer} · {review.reviewedAt}</small>
      {review.status !== review.automaticStatus && <p className="notice">人工裁决与自动结果存在分歧。</p>}</section>}
    <form onSubmit={async e => {
      e.preventDefault(); setBusy(true); setError("");
      try { await onSave({ status, reviewer, reason, evidenceRefs: evidence }); localStorage.setItem("workbench-reviewer", reviewer); }
      catch (e) { setError(e instanceof Error ? e.message : String(e)); }
      finally { setBusy(false); }
    }}>
      <h3>人工裁决</h3>
      <label className="field">人工结论<select aria-label="人工结论" value={status} onChange={e => setStatus(e.target.value)}>
        <option value="PASS">通过</option><option value="FAIL">失败</option><option value="UNSCORABLE">无法判定</option>
      </select></label>
      {result?.status === "PASS" && <p className="hint">自动评分保留为通过</p>}
      <label className="field">结果审核人<input required value={reviewer} onChange={e => setReviewer(e.target.value)} /></label>
      <label className="field">裁决理由<textarea required value={reason} onChange={e => setReason(e.target.value)} /></label>
      <p className="hint">{evidence.length ? `已选择 ${evidence.length} 项证据` : "在对话或工具事件旁勾选证据后保存。"}</p>
      <ul className="selected-evidence">{evidence.map(ref => <li key={ref}>{ref}</li>)}</ul>
      {error && <p role="alert" className="notice error">{error}</p>}
      <button className="primary" disabled={busy || !result || !evidence.length} type="submit">{busy ? "保存中…" : "保存人工裁决"}</button>
    </form>
  </section>;
}
