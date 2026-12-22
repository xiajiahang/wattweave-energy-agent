import { useState } from "react";
import { Badge, JsonEditor, MappingSelect, Raw } from "./components";
import type { Category, Json, Rule, Source } from "./types";

const goldLabels: Record<string, string> = { statement: "事实依据", facts: "已知事实", knownFacts: "已知事实",
  unknowns: "未知信息", unknownInformation: "未知信息", boundaries: "适用边界", source: "来源",
  sources: "来源", rationale: "判定说明", notes: "补充说明", type: "依据类型", conclusion: "结论" };

const additions: [string, string][] = [["knownFacts", "已知事实"], ["unknowns", "未知信息"], ["boundaries", "适用边界"], ["sources", "来源"]];

function GoldFields({ value, name, onChange }: { value: Json; name: string; onChange: (value: Json) => void }) {
  if (Array.isArray(value)) return <fieldset><legend>{name}</legend>{value.map((row, i) => <GoldFields
    key={i} value={row} name={`${name} ${i + 1}`} onChange={next => onChange(value.map((v, j) => i === j ? next : v))} />)}</fieldset>;
  if (value !== null && typeof value === "object") return <>{Object.entries(value).map(([key, row]) => <GoldFields
    key={key} value={row} name={`${name} · ${goldLabels[key] ?? key}`} onChange={next => onChange({ ...value, [key]: next })} />)}</>;
  if (typeof value === "boolean") return <label className="check"><input type="checkbox" checked={value}
    onChange={e => onChange(e.target.checked)} />{name}</label>;
  if (value === null) return <p>{name}：未声明</p>;
  return <label className="field">{name}{typeof value === "number" ? <input type="number" value={value}
    onChange={e => onChange(Number(e.target.value))} /> : <textarea value={value}
    onChange={e => onChange(e.target.value)} />}</label>;
}

export function StandardEditor({ source, onSave }: { source: Source; onSave: (body: unknown) => Promise<void> }) {
  const [draft, setDraft] = useState<Source>(() => structuredClone(source));
  const [reviewer, setReviewer] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const updateRule = (kind: "expected" | "rubric", index: number, change: Partial<Rule>) => {
    setDraft(d => ({ ...d, case: { ...d.case, [kind]: d.case[kind].map((r, i) => i === index ? { ...r, ...change } : r) } }));
  };
  const mapping = (id: string, value: Category | "") => setDraft(d => {
    const updated = { ...d.mapping }; if (value) updated[id] = value; else delete updated[id];
    return { ...d, mapping: updated };
  });
  const setGold = (alias: string, text: string) => setDraft(d => ({ ...d,
    gold: { ...d.gold, [alias]: { ...d.gold[alias], text } } }));
  const save = async (confirmed: boolean, form: HTMLFormElement) => {
    if (!form.reportValidity() || form.querySelector('[aria-invalid="true"]')) {
      setError("请先修正表单中的无效字段。"); return;
    }
    setBusy(true); setError("");
    try { await onSave({ sourceHash: draft.sourceHash, metadataVersion: draft.metadataVersion,
      case: draft.case, gold: draft.gold, mapping: draft.mapping, confirmed, reviewer, reason }); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };
  return <form className="standard-editor" onSubmit={e => { e.preventDefault(); void save(false, e.currentTarget); }}>
    <div className="section-heading"><h2>修订源标准</h2><Badge value={source.review.status} /></div>
    <p className="hint">保存生成独立修订并运行 Suite 校验。当前运行的冻结标准与评分继续保留。</p>
    <p className="mono hint">{source.case.caseId} · {source.case.caseRevision}</p>
    {source.review.reviewer && <p className="hint">已审：{source.review.reviewer} · {source.review.reason}</p>}
    <label className="field">用户处境与目标<textarea required value={draft.case.userScenario}
      onChange={e => setDraft(d => ({ ...d, case: { ...d.case, userScenario: e.target.value } }))} /></label>
    {draft.case.turns.map((turn, index) => <fieldset key={turn.turnId}><legend>用户问题 · {turn.turnId}</legend>
      <label className="field">问题内容 {turn.turnId}<textarea required value={turn.userMessage}
        onChange={e => setDraft(d => ({ ...d, case: { ...d.case, turns: d.case.turns.map((t, i) => i === index ? { ...t, userMessage: e.target.value } : t) } }))} /></label>
      <details><summary>测试时间与现场</summary>
        <label className="field">测试时间 {turn.turnId}<input required value={turn.clock}
          onChange={e => setDraft(d => ({ ...d, case: { ...d.case, turns: d.case.turns.map((t, i) => i === index ? { ...t, clock: e.target.value } : t) } }))} /></label>
        <label className="field">现场引用 {turn.turnId}<input value={turn.fixtureRef ?? ""}
          onChange={e => setDraft(d => ({ ...d, case: { ...d.case, turns: d.case.turns.map((t, i) => i === index ? { ...t, fixtureRef: e.target.value || null } : t) } }))} /></label>
      </details>
    </fieldset>)}
    {Object.entries(draft.gold).map(([alias, row]) => {
      let parsed: Json | undefined;
      try { if (row.format === "json") parsed = JSON.parse(row.text ?? ""); } catch { /* Raw editor retains invalid content. */ }
      return <fieldset key={alias}><legend>事实依据 · {alias}</legend>
        <p className="hint">共享影响：{draft.affectedCases[alias]?.join("、") ?? "未声明"}</p>
        {row.error ? <p role="alert">{row.error}</p> : parsed !== undefined
          ? <GoldFields value={parsed} name={alias} onChange={value => setGold(alias, JSON.stringify(value, null, 2) + "\n")} />
          : <label className="field">依据原文 {alias}<textarea value={row.text ?? ""} onChange={e => setGold(alias, e.target.value)} /></label>}
        {!row.error && <div className="actions">{additions.filter(([key]) => !parsed || typeof parsed !== "object" || Array.isArray(parsed) || !(key in parsed)).map(([key, name]) =>
          <button type="button" key={key} onClick={() => {
            if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) setGold(alias, JSON.stringify({ ...parsed, [key]: "" }, null, 2) + "\n");
            else if (row.format !== "json") setGold(alias, `${row.text ?? ""}\n\n${name}：\n`);
          }} disabled={row.format === "json" && (!parsed || typeof parsed !== "object" || Array.isArray(parsed))}>补充{name}</button>)}</div>}
        <details><summary>完整依据与来源</summary><small className="mono">{row.path}</small>
          <label className="field">完整依据 {alias}<textarea className="mono" value={row.text ?? ""}
            onChange={e => setGold(alias, e.target.value)} /></label></details>
      </fieldset>;
    })}
    {(["rubric", "expected"] as const).map(kind => draft.case[kind].map((rule, index) => {
      const id = (rule.assertionId ?? rule.criterionId)!;
      return <fieldset key={id}><legend>{kind === "rubric" ? "语义判定" : "确定性断言"} · {id}</legend>
        <MappingSelect id={id} value={draft.mapping[id]} onChange={v => mapping(id, v)} />
        {kind === "rubric" ? <>
          <label className="field">满足条件 {id}<textarea aria-label={`满足条件 ${id}`} required value={rule.pass ?? ""}
            onChange={e => updateRule(kind, index, { pass: e.target.value })} /></label>
          <label className="field">失败条件 {id}<textarea required value={rule.fail ?? ""}
            onChange={e => updateRule(kind, index, { fail: e.target.value })} /></label>
        </> : <><p className="hint">检查方式：{rule.grader}</p>
          <JsonEditor value={rule.params} label={`检查参数 ${id}`} onChange={v => updateRule(kind, index, { params: v as Record<string, Json> })} /></>}
        <label className="field">适用范围 {id}<select value={rule.scope.turnId ?? ""}
          onChange={e => updateRule(kind, index, { scope: { ...rule.scope, turnId: e.target.value || null } })}>
          <option value="">整个会话（含恢复历史）</option>
          {[...new Set([...draft.case.turns.map(t => t.turnId), ...(rule.scope.turnId ? [rule.scope.turnId] : [])])].map(id => <option key={id}>{id}</option>)}
        </select></label>
        <p className="hint">{rule.dimensions.join(" / ")}{rule.critical ? " · 关键安全项" : ""} · {rule.required ? "必需" : "可选"}</p>
        <button type="button" onClick={() => setDraft(d => {
          const mapping = { ...d.mapping }; delete mapping[id];
          return { ...d, mapping, case: { ...d.case, [kind]: d.case[kind].filter((_, i) => i !== index) } };
        })}>移除此判定 {id}</button>
      </fieldset>;
    }))}
    <button type="button" onClick={() => setDraft(d => {
      const ids = new Set([...d.case.expected, ...d.case.rubric].map(r => r.assertionId ?? r.criterionId));
      let index = 1; while (ids.has(`criterion-${index}`)) index++;
      const rule: Rule = { criterionId: `criterion-${index}`, scope: { turnId: null }, dimensions: ["Response"],
        critical: false, required: true, requires: [], pass: "", fail: "", evidenceRefs: Object.keys(d.case.evidence) };
      return { ...d, case: { ...d.case, rubric: [...d.case.rubric, rule] } };
    })}>新增语义判定</button>
    <details><summary>高级：完整案例字段</summary><p className="hint">保留分类、前提、规则属性及历史适配字段。后端会重新检查完整案例。</p>
      <JsonEditor value={draft.case} label="完整案例 JSON" onChange={v => {
        if (v && typeof v === "object" && !Array.isArray(v) && "caseId" in v && Array.isArray(v.turns) && Array.isArray(v.rubric) && Array.isArray(v.expected)) {
          setDraft(d => ({ ...d, case: v as unknown as Source["case"] }));
        } else throw new Error("完整案例字段无效");
      }} /></details>
    <Raw title="源运行配置" value={source.config} />
    <label className="field">标准审核人<input value={reviewer} onChange={e => setReviewer(e.target.value)} /></label>
    <label className="field">标准审核说明<textarea value={reason} onChange={e => setReason(e.target.value)} /></label>
    {error && <p role="alert" className="notice error">{error}</p>}
    <div className="actions"><button type="submit" disabled={busy}>{busy ? "校验中…" : "保存修订并校验"}</button>
      <button type="button" className="primary" disabled={busy} onClick={e => void save(true, e.currentTarget.form!)}>校验并确认标准</button></div>
  </form>;
}
