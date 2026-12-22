/** Layout proposal only; production chat components remain unchanged. */
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { soc, composition, buckets } from "./EnergyPresentationPreview";
import type { PresentationEvent, PresentationBucketTrend, PresentationComposition, PresentationPointTrend } from "../state/presentationTypes";
import { plantTime } from "../state/energyFormatting";
import "./chartRefinement.css";
const palette = { pv: "#e4ab36", grid: "#3997ff", ess: "#079a81", load: "#3997ff", soc: "#3997ff" };
function ready(event: PresentationEvent) {
  if (event.status !== "READY") throw new Error("Preview fixture must be ready");
  return event.payload;
}
const source = ready(composition) as PresentationComposition;
const hourly = ready(buckets) as PresentationBucketTrend;
const battery = ready(soc) as PresentationPointTrend;
const shares = source.components.map((p, i) => ({ ...p, name: ["光伏供电", "电网购电", "电池放电"][i], fill: [palette.pv, palette.grid, palette.ess][i] }));
const hours = hourly.series[0].buckets.map((p, i) => ({ ...p, hour: i, midpoint: i + 0.5 }));
const points = battery.series[0].points.map(p => ({ ...p, timestamp: Date.parse(p.time) }));
const ticks = [18, 21, 24, 27, 30].map(h => Date.parse("2026-10-03T00:00:00+08:00") + h * 3600000);
function Cards() {
  const [selectedSource, setSelectedSource] = useState<string | null>(null);
  return <>
    <article className="cr-card">
      <header><h2>每小时用电量</h2><p>2026年10月3日</p></header>
      <div className="cr-unit">kWh</div>
      <div className="cr-plot"><ResponsiveContainer width="100%" height="100%">
        <BarChart data={hours} margin={{ top: 8, right: 18, left: 0, bottom: 4 }} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="#edf0f2" />
          <YAxis width={30} domain={[0, 3]} ticks={[0, 1, 2, 3]} axisLine={false} tickLine={false} />
          <XAxis dataKey="midpoint" type="number" scale="linear" domain={[0, 24]} ticks={[0, 6, 12, 18, 24]} interval={0} tickFormatter={h => `${String(h).padStart(2, "0")}:00`} axisLine={false} tickLine={false} tickMargin={12} />
          <Tooltip cursor={{ fill: "#eef4fc" }} content={({ active, payload }) => {
            const p = payload?.[0]?.payload;
            return active && p ? <div className="cr-tooltip"><span>10月3日 {String(p.hour).padStart(2, "0")}:00–{String(p.hour + 1).padStart(2, "0")}:00</span><strong>{p.value.toFixed(2)} <small>kWh</small></strong></div> : null;
          }} />
          <Bar barSize={7} dataKey="value" fill={palette.load} radius={[3, 3, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer></div>
      <footer>每根柱表示该小时内的用电量</footer>
    </article>
    <article className="cr-card">
      <header><h2>家庭用电来源</h2><p>2026年10月3日</p></header>
      <div className="cr-composition">
        <div className="cr-ring"><ResponsiveContainer width="100%" height="100%"><PieChart><Pie data={shares} dataKey="sharePercent" nameKey="name" innerRadius={65} outerRadius={82} paddingAngle={2} stroke="none" startAngle={90} endAngle={-270} isAnimationActive={false} onClick={(entry) => setSelectedSource(String(entry.from))} /></PieChart></ResponsiveContainer><div className="cr-total"><span>总用电量</span><strong>{source.totalValue.toFixed(2)}</strong><small>kWh</small></div></div>
        <div className="cr-sources"><div className="cr-columns"><span>供电来源</span><span>用电量</span><span>占比</span></div>{shares.map(p => <button type="button" className="cr-source" key={p.from} aria-pressed={selectedSource === p.from} onClick={() => setSelectedSource(selectedSource === p.from ? null : p.from)}><span><i style={{ background: p.fill }} />{p.name}</span><strong>{p.value.toFixed(2)}<small> kWh</small></strong><span>{p.sharePercent?.toFixed(1)}%</span></button>)}</div>
      </div>
    </article>
    <article className="cr-card">
      <header><h2>电池电量变化</h2><p>10月3日 18:00 — 10月4日 06:00</p></header>
      <div className="cr-unit">SOC · %</div>
      <div className="cr-plot"><ResponsiveContainer width="100%" height="100%"><LineChart data={points} margin={{ top: 8, right: 22, left: 0, bottom: 4 }}>
        <CartesianGrid vertical={false} stroke="#edf0f2" />
        <YAxis width={30} domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tickLine={false} axisLine={false} />
        <XAxis dataKey="timestamp" type="number" scale="time" domain={[ticks[0], ticks[4]]} ticks={ticks} interval={0} tickLine={false} axisLine={false} tickMargin={12} tickFormatter={t => plantTime(new Date(t).toISOString(), "Asia/Shanghai", "clock")} />
        <Tooltip content={({ active, payload }) => { const p = payload?.[0]?.payload; return active && p ? <div className="cr-tooltip"><span>{plantTime(p.time, "Asia/Shanghai")}</span><strong>{p.value}%</strong></div> : null; }} />
        <Line dataKey="value" stroke={palette.soc} strokeWidth={2.5} dot={false} activeDot={{ r: 4, stroke: "white", strokeWidth: 2 }} type="linear" isAnimationActive={false} />
      </LineChart></ResponsiveContainer></div>
      <div className="cr-dates"><span>10月3日</span><span>10月4日</span></div>
    </article>
  </>;
}
export default function ChartRefinementPreview() {
  const [mode, setMode] = useState<"mobile" | "desktop">("mobile");
  return <main className="cr-review"><header className="cr-review-header"><div><p>WATTWEAVE · 图表细节设计稿</p><h1>让数据更容易读懂</h1><span>同一组示例数据 · 仅用于视觉审核，聊天组件未变更</span></div><nav aria-label="预览尺寸"><button aria-pressed={mode === "mobile"} onClick={() => setMode("mobile")}>手机 · 375</button><button aria-pressed={mode === "desktop"} onClick={() => setMode("desktop")}>桌面</button><a href="/">返回聊天</a></nav></header><div className={`cr-stage cr-${mode}`}><Cards /></div><p className="cr-review-note">柱图和折线图点选查看数值；环形图点选高亮对应来源。光伏暖金、电网蓝、电池深青绿。</p></main>;
}
