import { useEffect, useState } from "react";
import { BatchOverview } from "./BatchOverview";
import { params, request, setSession } from "./client";
import { Badge } from "./components";
import { RunCase } from "./RunCase";
import { StandardEditor } from "./StandardEditor";
import type { Batch, ListItem, Source } from "./types";

export function Workbench() {
  const [runs, setRuns] = useState<ListItem[]>([]);
  const [sources, setSources] = useState<ListItem[]>([]);
  const [runId, setRunId] = useState("");
  const [gradingId, setGradingId] = useState("");
  const [batch, setBatch] = useState<Batch | null>(null);
  const [mode, setMode] = useState("results");
  const [sourceId, setSourceId] = useState("");
  const [sourceCase, setSourceCase] = useState("");
  const [source, setSource] = useState<Source | null>(null);
  const [caseId, setCaseId] = useState("");
  const [trialId, setTrialId] = useState("trial-001");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [roots, setRoots] = useState("");
  const refreshSources = async () => setSources(await request<ListItem[]>("/sources"));
  const refresh = async () => {
    const next = await request<Batch>(`/runs/${runId}${params({ grading_id: gradingId })}`);
    setBatch(next);
  };
  useEffect(() => {
    const abort = new AbortController();
    (async () => {
      try {
        const session = await request<{ token: string; runsRoot: string }>("/session", undefined, abort.signal);
        setSession(session.token); setRoots(session.runsRoot);
        const [r, s] = await Promise.all([request<ListItem[]>("/runs", undefined, abort.signal), request<ListItem[]>("/sources", undefined, abort.signal)]);
        setRuns(r); setSources(s);
        setRunId(r.find(row => row.status === "VALID" && row.label.includes("live-preflight-isolated") && row.label.endsWith("/run"))?.id ?? r.find(row => row.status === "VALID")?.id ?? "");
        const src = s.find(row => row.status === "VALID");
        setSourceId(src?.id ?? ""); setSourceCase(src?.caseIds?.[0] ?? "");
      } catch (e) { if (!abort.signal.aborted) setError(String(e)); }
      finally { if (!abort.signal.aborted) setLoading(false); }
    })();
    return () => abort.abort();
  }, []);
  useEffect(() => {
    if (!runId) return;
    const abort = new AbortController(); setBatch(null); setLoading(true); setError("");
    request<Batch>(`/runs/${runId}${params({ grading_id: gradingId })}`, undefined, abort.signal).then(next => {
      setBatch(next); setCaseId(c => next.cases.some(item => item.caseId === c) ? c : next.cases[0]?.caseId ?? "");
      setTrialId("trial-001");
    }).catch(e => { if (!abort.signal.aborted) setError(String(e)); }).finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, [runId, gradingId]);
  useEffect(() => {
    setSource(null);
    if (mode !== "standards" || !sourceId || !sourceCase) return;
    const abort = new AbortController();
    request<Source>(`/sources/${sourceId}/${sourceCase}`, undefined, abort.signal).then(setSource)
      .catch(e => { if (!abort.signal.aborted) setError(String(e)); });
    return () => abort.abort();
  }, [mode, sourceId, sourceCase]);
  const current = batch?.cases.find(c => c.caseId === caseId);
  const trial = current?.trials.find(t => t.trialId === trialId) ?? current?.trials[0];
  const isIssue = (item: NonNullable<typeof current>) => item.trials.some(t => t.status !== "COMPLETE" || t.results.some(r => ["FAIL", "ERROR", "UNSCORABLE"].includes(r.status)) || t.reviews.some(r => r.status !== r.automaticStatus));
  const queue = batch?.cases.filter(item => (item.caseId + item.case.userScenario).toLowerCase().includes(query.toLowerCase()))
    .filter(item => filter === "all" || (filter === "issues" ? isIssue(item) : filter === "pending"
      ? item.trials.some(t => t.reviews.length < item.rules.length)
      : item.trials.every(t => t.status === "COMPLETE" && t.results.length === item.rules.length && t.results.every(r => r.status === "PASS"))))
    .sort((a, b) => Number(isIssue(b)) - Number(isIssue(a))) ?? [];
  return <div className="workbench">
    <header className="app-header"><a className="wordmark" href="/">WATTWEAVE <span>Eval Workbench</span></a>
      <nav aria-label="工作模式"><button aria-pressed={mode === "results"} onClick={() => setMode("results")}>结果评审</button>
        <button aria-pressed={mode === "standards"} onClick={() => setMode("standards")}>执行前标准审核</button></nav>
      <span className="local-indicator">本地工作台</span></header>
    {error && <p role="alert" className="notice error global-notice">{error}</p>}
    {notice && <p role="status" className="notice success global-notice">{notice}<button onClick={() => setNotice("")}>关闭</button></p>}
    <main>
      {mode === "results" ? <>
        <div className="batch-picker"><label className="field">选择历史批次<select aria-label="选择历史批次" value={runId} onChange={e => {
          setRunId(e.target.value); setGradingId(""); setCaseId("");
        }}><option value="">请选择批次</option>{runs.map(row => <option key={row.id} value={row.id} disabled={row.status !== "VALID"}>{row.label}{row.status !== "VALID" ? " · 无效" : ""}</option>)}</select></label>
          <p className="hint">已注册 {runs.length} 个批次。浏览和保存评审不会调用模型。</p></div>
        {runs.filter(r => r.error).map(r => <p role="alert" className="notice error" key={r.id}>{r.label}：{r.error}</p>)}
        {loading && <p role="status">正在校验并加载批次…</p>}
        {!loading && !runs.length && <div className="empty"><h1>还没有 Suite 批次</h1><p>将 --runs-root 指向已有产物目录。也可先进入“执行前标准审核”准备案例。</p><p className="mono">{roots}</p></div>}
        {batch && <><BatchOverview batch={batch} onGrading={setGradingId} />
          <section className="review-queue"><div className="section-heading"><h2>案例评审队列 <small>{queue.length}</small></h2>
            <div className="queue-tools"><input aria-label="搜索案例" placeholder="搜索案例或家庭场景" value={query} onChange={e => setQuery(e.target.value)} />
              <select aria-label="评审筛选" value={filter} onChange={e => setFilter(e.target.value)}><option value="all">全部案例</option><option value="issues">问题与分歧优先</option><option value="pending">待人工评审</option><option value="passed">抽查自动通过</option></select></div></div>
            <div className="case-queue">{queue.map(item => <button key={item.caseId} aria-pressed={caseId === item.caseId}
              onClick={() => { setCaseId(item.caseId); setTrialId("trial-001"); }}><strong>{item.caseId}</strong>
              <span>{item.case.userScenario}</span><small>{item.trials.filter(t => t.status === "COMPLETE").length}/{item.trials.length} 完整 · {item.trials.reduce((n, t) => n + t.reviews.length, 0)} 项已审</small>
              {isIssue(item) && <Badge value="需关注" />}</button>)}</div>
            {!queue.length && <p className="hint">没有匹配的案例。</p>}
          </section>
          {current && trial && <><label className="field trial-select">重复 trial<select aria-label="重复 trial" value={trial.trialId} onChange={e => setTrialId(e.target.value)}>
            {current.trials.map(t => <option key={t.trialId} value={t.trialId}>{t.trialId} · {t.status}</option>)}</select></label>
            <RunCase key={`${runId}-${batch.gradingId}-${current.caseId}-${trial.trialId}`} batch={batch} item={current} trial={trial}
              sources={sources} sourcesChanged={refreshSources} refresh={async () => { await refresh(); setNotice("已保存；自动结果保留，人工进度已更新。"); }} /></>}
        </>}
      </> : <section className="source-workspace"><div className="source-intro"><h1>执行前标准审核</h1><p>从现有草稿开始，核对家庭场景、事实依据和满足条件。</p>
        <label className="field">源配置<select aria-label="源配置" value={sourceId} onChange={e => {
          setSourceId(e.target.value); setSourceCase(sources.find(s => s.id === e.target.value)?.caseIds?.[0] ?? "");
        }}><option value="">请选择源配置</option>{sources.map(s => <option key={s.id} value={s.id} disabled={s.status !== "VALID"}>{s.label}</option>)}</select></label>
        <label className="field">源案例<select aria-label="源案例" value={sourceCase} onChange={e => setSourceCase(e.target.value)}>
          {(sources.find(s => s.id === sourceId)?.caseIds ?? []).map(id => <option key={id}>{id}</option>)}</select></label>
        <p className="hint">修改保存为新修订；标准确认需要审核人、说明和完整指标映射。</p>
        {!sources.length && <p className="notice">启动时用 --config 注册至少一个 Suite 配置以编辑标准。</p>}
        {sources.filter(s => s.error).map(s => <p role="alert" key={s.id}>{s.error}</p>)}
      </div><div>{source ? <StandardEditor key={`${source.sourceId}-${source.case.caseId}`} source={source} onSave={async body => {
        const saved = await request<Source>(`/sources/${source.sourceId}/${source.case.caseId}/revisions`, body);
        await refreshSources(); setSourceId(saved.sourceId); setSource(saved); setNotice("新修订已通过 Suite 校验，原始资产保留。");
      }} /> : sourceId && <p role="status">正在加载源案例…</p>}</div></section>}
    </main><footer>WATTWEAVE Eval Suite · Workbench 1.0.0 · 自动结果、标准确认与人工裁决分别记录</footer>
  </div>;
}
