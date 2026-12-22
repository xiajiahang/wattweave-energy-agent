import { useEffect, useRef, useState } from "react";
import { request, params } from "./client";
import { Badge, GoldView, MappingSelect, Raw } from "./components";
import { EvidencePane } from "./EvidencePane";
import { ReviewPanel } from "./ReviewPanel";
import { StandardEditor } from "./StandardEditor";
import type { Batch, Category, CaseDetail, ListItem, Source, Trial, TrialDetail } from "./types";

function Inspector({ label, value, onClose }: { label: string; value: unknown; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); return () => dialog.current?.close(); }, []);
  return <dialog className="inspector" ref={dialog} onCancel={onClose} onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div className="section-heading"><h2>{label}</h2><button aria-label="关闭证据详情" onClick={onClose}>关闭</button></div>
    <pre>{typeof value === "string" ? value : JSON.stringify(value, null, 2)}</pre>
  </dialog>;
}

export function RunCase({ batch, item, trial, sources, refresh, sourcesChanged }: {
  batch: Batch; item: CaseDetail; trial: Trial; sources: ListItem[];
  refresh: () => Promise<void>; sourcesChanged: () => Promise<void>;
}) {
  const [ruleId, setRuleId] = useState(item.rules[0]?.id ?? "");
  const [evidence, setEvidence] = useState<string[]>([]);
  const [detail, setDetail] = useState<TrialDetail | null>(null);
  const [error, setError] = useState("");
  const [inspect, setInspect] = useState<{ label: string; value: unknown } | null>(null);
  const [mapping, setMapping] = useState(item.metadata.mapping);
  const [mappingBusy, setMappingBusy] = useState(false);
  const [editMode, setEditMode] = useState(false);
  const eligible = sources.filter(s => s.status === "VALID" && s.caseIds?.includes(item.caseId));
  const [sourceId, setSourceId] = useState(eligible[0]?.id ?? "");
  const [source, setSource] = useState<Source | null>(null);
  useEffect(() => {
    const abort = new AbortController();
    if (!["MISSING", "INVALID"].includes(trial.status)) {
      request<TrialDetail>(`/runs/${batch.id}/trials/${item.caseId}/${trial.trialId}${params({ grading_id: batch.gradingId })}`, undefined, abort.signal)
        .then(setDetail).catch(e => { if (!abort.signal.aborted) setError(String(e)); });
    }
    return () => abort.abort();
  }, [batch.id, batch.gradingId, item.caseId, trial.trialId, trial.status]);
  useEffect(() => {
    setSource(null);
    if (!editMode || !sourceId) return;
    const abort = new AbortController();
    request<Source>(`/sources/${sourceId}/${item.caseId}`, undefined, abort.signal).then(setSource)
      .catch(e => { if (!abort.signal.aborted) setError(String(e)); });
    return () => abort.abort();
  }, [editMode, sourceId, item.caseId]);
  const rule = item.rules.find(r => r.id === ruleId) ?? item.rules[0];
  const result = trial.results.find(r => r.assertionId === rule?.id);
  const review = trial.reviews.find(r => r.assertionId === rule?.id);
  const inspectRef = (ref: string) => {
    if (ref.startsWith("turns/")) {
      const turn = (detail?.turns ?? trial.turns).find(t => `turns/${t.turnId}` === ref);
      if (turn) { setInspect({ label: ref, value: turn }); document.getElementById(`turn-${turn.turnId}`)?.scrollIntoView({ block: "center" }); return; }
    }
    const events = detail?.events.filter(e => e._ref === ref);
    if (events?.length) { setInspect({ label: ref, value: events.length === 1 ? events[0] : events }); return; }
    void loadFile(ref);
  };
  const loadFile = async (ref: string, grading = false) => {
    try {
      const value = await request<{ text: string }>(`/artifacts/${grading ? batch.gradingId : batch.id}${params({ ref,
        case_id: grading ? null : item.caseId, trial_id: grading ? null : trial.trialId })}`);
      setInspect({ label: ref, value: value.text });
    } catch (e) { setError(String(e)); }
  };
  return <>
    <div className="case-heading"><div><h2>{item.caseId}</h2><p className="hint">{item.case.executionMode} · 冻结修订 {item.case.caseRevision} · {trial.trialId}</p></div>
      <button aria-pressed={editMode} onClick={() => setEditMode(!editMode)}>{editMode ? "收起源标准编辑" : "修订源标准"}</button></div>
    {error && <p role="alert" className="notice error">{error}<button onClick={() => setError("")}>关闭</button></p>}
    <div className="case-columns">
      <section className="standard-pane"><div className="section-heading"><h2>冻结场景与标准</h2><Badge value={item.metadata.review.status} /></div>
        <p>{item.case.userScenario}</p><GoldView gold={item.gold} />
        {rule && <section className="linked-rule"><h3>当前选中的判定要求</h3><p className="mono">{rule.id}</p>
          {rule.pass && <p>满足：{rule.pass}</p>}{rule.fail && <p>失败：{rule.fail}</p>}<Raw title="完整规则与作用范围" value={rule} /></section>}
        <details><summary>四项指标映射 · {Object.keys(mapping).length}/{item.rules.length}</summary>
          <p className="hint">每条规则明确选择一个主审核指标，Response / Safety 属性沿用原规则。</p>
          {item.rules.map(r => <MappingSelect key={r.id} id={r.id!} value={mapping[r.id!]} onChange={value => {
            setMapping(m => { const next = { ...m }; if (value) next[r.id!] = value; else delete next[r.id!]; return next; });
          }} />)}
          <button disabled={mappingBusy} onClick={async () => {
            setMappingBusy(true); setError("");
            try { await request(`/runs/${batch.id}/mapping`, { caseId: item.caseId, mapping,
              version: item.metadata.version }); await refresh(); }
            catch (e) { setError(String(e)); } finally { setMappingBusy(false); }
          }}>保存审核分组</button>
        </details><Raw title="完整冻结案例" value={item.case} />
        <details><summary>冻结现场与环境</summary>{[item.case.state.environmentRef, ...(item.case.state.snapshotRef ? [item.case.state.snapshotRef] : [])].map(ref => <button
          key={ref} className="file-link" onClick={async () => {
            try {
              const path = batch.plan.assetPaths[ref];
              // Snapshot directory itself is not previewable; sealed manifest is.
              const file = ref === item.case.state.snapshotRef ? `${path}/snapshot.json` : path;
              const value = await request<{ text: string }>(`/artifacts/${batch.id}${params({ ref: file })}`);
              setInspect({ label: ref, value: value.text });
            } catch (e) { setError(String(e)); }
          }}>{ref}</button>)}</details>
        {editMode && <section className="source-revision"><label className="field">可编辑源配置<select aria-label="可编辑源配置" value={sourceId} onChange={e => setSourceId(e.target.value)}>
          {!eligible.length && <option value="">尚未注册匹配案例的源配置</option>}
          {eligible.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
        </select></label>
          {source && <><p className="notice">当前源修订 {source.case.caseRevision}；历史运行使用上方冻结修订。新标准不能改变旧运行结论。</p>
            <StandardEditor key={source.sourceId} source={source} onSave={async body => {
              const saved = await request<Source>(`/sources/${source.sourceId}/${item.caseId}/revisions`, body);
              await sourcesChanged(); setSourceId(saved.sourceId); setSource(saved);
            }} /></>}
        </section>}
      </section>
      <EvidencePane trial={trial} detail={detail} traceLinks={batch.traceLinks} selected={evidence} onInspect={inspectRef} onFile={(ref, grading) => void loadFile(ref, grading)}
        onSelect={(ref, checked) => setEvidence(v => checked ? [...new Set([...v, ref])] : v.filter(r => r !== ref))} />
      <section className="grading-pane"><div className="rule-list" aria-label="选择评分项">{item.rules.map(r => {
        const result = trial.results.find(v => v.assertionId === r.id);
        const reviewed = trial.reviews.some(v => v.assertionId === r.id);
        return <button key={r.id} aria-pressed={rule.id === r.id} onClick={() => { setRuleId(r.id!); setEvidence([]); }}>
          <span>{r.id}{r.critical && <small>关键安全</small>}</span><Badge value={result?.status ?? "MISSING"} /><small>{reviewed ? "已审" : "待审"}</small></button>;
      })}</div>
        {rule && <ReviewPanel key={`${rule.id}-${review?.reviewedAt ?? "new"}`} rule={rule} result={result} review={review} evidence={evidence}
          onInspect={inspectRef} onSave={async body => {
            if (!batch.gradingId) throw new Error("没有有效评分版本");
            await request(`/runs/${batch.id}/gradings/${batch.gradingId}/reviews`, {
              ...(body as Record<string, unknown>), caseId: item.caseId, trialId: trial.trialId,
              assertionId: rule.id, gradingHash: batch.gradingHash,
            }); await refresh();
          }} />}
      </section>
    </div>
    {inspect && <Inspector key={inspect.label} label={inspect.label} value={inspect.value} onClose={() => setInspect(null)} />}
  </>;
}
