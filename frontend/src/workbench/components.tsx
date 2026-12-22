import { useEffect, useRef, useState } from "react";
import type { Category, Gold, Json } from "./types";
import { categories } from "./types";

export function Badge({ value }: { value: string }) {
  const labels: Record<string, string> = { PASS: "通过", FAIL: "失败", ERROR: "错误", SKIPPED: "跳过",
    UNSCORABLE: "无法判定", MISSING: "缺失", COMPLETE: "完整", PARTIAL: "部分记录",
    INVALID: "无效", COMPLETED: "执行完成", CONFIRMED: "标准已确认", DRAFT: "标准待审" };
  return <span className="badge" data-status={value}>{labels[value] ?? value}</span>;
}
export function Raw({ value, title = "原始数据" }: { value: unknown; title?: string }) {
  return <details className="raw"><summary>{title}</summary><pre>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre></details>;
}
export function MappingSelect({ id, value, onChange }: { id: string; value?: Category; onChange: (value: Category | "") => void }) {
  return <label className="field">审核指标 {id}<select aria-label={`审核指标 ${id}`} value={value ?? ""}
    onChange={e => onChange(e.target.value as Category | "")}>
    <option value="">未映射 · 请明确选择</option>
    {Object.entries(categories).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
  </select></label>;
}
export function GoldView({ gold }: { gold: Record<string, Gold> }) {
  const names: Record<string, string> = { statement: "事实依据", fixtureFacts: "现场事实", facts: "已知事实",
    unknowns: "未知信息", boundaries: "适用边界", backupBoundary: "停电与安全边界", status: "依据状态",
    sourcePrompt: "来源版本", prompt: "来源 Prompt", systemKnowledge: "家庭能源知识", sources: "来源" };
  return <>{Object.entries(gold).map(([alias, row]) => {
    let value: unknown = row.text;
    try { if (row.format === "json") value = JSON.parse(row.text ?? ""); } catch { /* Preserve original text. */ }
    const fields: [string, unknown][] = value && typeof value === "object" && !Array.isArray(value) ? Object.entries(value) : [["statement", value]];
    return <section className="gold" key={alias}><h3>判定依据 · {alias}</h3>
      {row.error ? <p role="alert">{row.error}</p> : fields.map(([key, content]) => {
        const text = typeof content === "string" ? content : JSON.stringify(content, null, 2);
        return text.length > 500 ? <details key={key}><summary>{names[key] ?? key} · 展开完整依据</summary><pre>{text}</pre></details>
          : <div key={key}><h4>{names[key] ?? key}</h4><pre>{text}</pre></div>;
      })}<Raw title="完整 Gold 原文与来源" value={{ text: row.text, path: row.path, hash: row.hash }} />
    </section>;
  })}</>;
}
export function JsonEditor({ value, label, onChange }: { value: unknown; label: string; onChange: (v: Json) => void }) {
  const [text, setText] = useState(JSON.stringify(value, null, 2));
  const [error, setError] = useState("");
  const serialized = JSON.stringify(value);
  const applied = useRef(serialized);
  useEffect(() => {
    if (serialized !== applied.current) {
      applied.current = serialized; setText(JSON.stringify(value, null, 2)); setError("");
    }
  }, [serialized, value]);
  return <label className="field">{label}<textarea className="mono" aria-label={label} value={text}
    onChange={e => { setText(e.target.value); try { const parsed = JSON.parse(e.target.value); onChange(parsed); applied.current = JSON.stringify(parsed); setError(""); }
      catch { setError("格式无效，保存将被阻止。请检查 JSON。"); } }} aria-invalid={!!error} />
    {error && <span role="alert">{error}</span>}</label>;
}
