import { memo, useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  Pie,
  PieChart,
  ReferenceDot,
  ReferenceLine,
  XAxis,
  YAxis,
  type TooltipContentProps,
} from "recharts";
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "../ui/chart";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "../ui/card";
import { ExtendedEnergyChart } from "./ExtendedEnergyCharts";
import { Skeleton } from "../ui/skeleton";
import type {
  PresentationEvent,
  PresentationPointTrend,
  PresentationBucketTrend,
  PresentationComposition,
  PresentationPeriod,
} from "../../state/presentationTypes";
import { energyNumber, plantTime } from "../../state/energyFormatting";
import { timeTicks, axisTime } from "../../state/energyTimeAxis";
import { pointPlot } from "../../state/energyChartData";
export { hasGap } from "../../state/energyChartData";

const color = (metric: string) =>
  `var(--energy-${({ pvPower: "pv", pvEnergy: "pv", gridPower: "grid", gridImportEnergy: "grid", gridExportEnergy: "grid", batteryPower: "ess", essChargeEnergy: "ess", essDischargeEnergy: "ess", loadPower: "load", loadEnergy: "load" } as Record<string, string>)[metric] ?? "soc"})`;
const isChinese = (label: string) => /[\u4e00-\u9fff]/.test(label);

function pathName(from: string, to: string, zh: boolean, fallback: string, commonTarget: boolean): string {
  const sources: Record<string, string[]> = { PV: ["光伏供电", "Solar supply"], GRID: ["电网购电", "Grid import"], ESS: ["电池放电", "Battery discharge"] };
  const destinations: Record<string, string[]> = { LOAD: ["家庭用电", "Household consumption"], GRID: ["电网售电", "Grid export"], ESS: ["电池充电", "Battery charging"] };
  return (commonTarget ? sources[from] : destinations[to])?.[zh ? 0 : 1] ?? fallback;
}

function Heading({
  title,
  period,
}: {
  title: string;
  period: PresentationPeriod;
}) {
  return (
    <CardHeader>
      <CardTitle role="heading" aria-level={3}>
        {title}
      </CardTitle>
      <CardDescription className="energy-period">
        {plantTime(period.start, period.timezone)} –{" "}
        {plantTime(period.end, period.timezone)}
      </CardDescription>
    </CardHeader>
  );
}
function EnergyTooltip({
  active,
  activeIndex,
  rows,
  series,
  period,
  bucket,
}: Pick<TooltipContentProps, "active" | "activeIndex"> & {
  rows: Record<string, string | number | null>[];
  series: { metric: string; label: string; unit: string }[];
  period: PresentationPeriod;
  bucket: boolean;
}) {
  const row = activeIndex == null ? undefined : rows[Number(activeIndex)];
  if (!active || !row) return null;
  const label = bucket
    ? `${plantTime(String(row.time), period.timezone)} – ${plantTime(String(row.end), period.timezone)}`
    : plantTime(String(row.time), period.timezone);
  return (
    <ChartTooltipContent
      active
      label={label}
      labelFormatter={() => label}
      payload={series.map((s, i) => ({
        graphicalItemId: `value${i}`,
        dataKey: `value${i}`,
        name: s.label,
        value: energyNumber(row[`value${i}`] as number | null, s.unit),
        color: color(s.metric),
      }))}
      formatter={(_value, _name, item) => {
        const i = Number(String(item.dataKey).replace("value", ""));
        const s = series[i];
        return (
          <div className="energy-tooltip-row">
            <span>{s.label}</span>
            <strong>
              {energyNumber(row[`value${i}`] as number | null, s.unit)} {s.unit}
            </strong>
          </div>
        );
      }}
    />
  );
}

function Trend({
  payload,
}: {
  payload: PresentationPointTrend | PresentationBucketTrend;
}) {
  const zh = isChinese(payload.series[0].label),
    period = payload.period;
  const plot = useMemo(
    () =>
      payload.chartKind === "POINT_LINE"
        ? pointPlot(payload)
        : {
            rows: payload.series[0].buckets.map((b) => ({
              time: b.start,
              end: b.end,
              timestamp: (Date.parse(b.start) + Date.parse(b.end)) / 2,
              value0: b.value,
            })),
            lines: [],
          },
    [payload],
  );
  const config: ChartConfig = Object.fromEntries(
    payload.series.map((s, i) => [
      `value${i}`,
      { label: s.label, color: color(s.metric) },
    ]),
  );
  const values = payload.series
    .flatMap((s) =>
      "points" in s
        ? s.points.map((p) => p.value)
        : s.buckets.map((b) => b.value),
    )
    .filter((v): v is number => v !== null);
  const soc = payload.series[0].metric === "batterySoc";
  const domain: [number, number] = soc
    ? [0, 100]
    : [Math.min(0, ...values), Math.max(0, ...values) || 1];
  const title = payload.series.map((s) => s.label).join(" / ");
  const tooltip = (
    <ChartTooltip
      filterNull={false}
      isAnimationActive={false}
      cursor={{ stroke: "var(--energy-gridline)", strokeWidth: 1 }}
      content={(props) => (
        <EnergyTooltip
          {...props}
          rows={plot.rows}
          series={payload.series}
          period={period}
          bucket={payload.chartKind === "BUCKET_BAR"}
        />
      )}
    />
  );
  const axis = (
    <YAxis
      width={30}
      domain={domain}
      allowDataOverflow
      tickCount={5}
      tickLine={false}
      axisLine={false}
      tickFormatter={(v) => energyNumber(v, payload.series[0].unit)}
    />
  );
  return (
    <Card
      className="energy-presentation"
      aria-label={title}
      data-testid="energy-trend"
    >
      <Heading title={title} period={period} />
      <CardContent>
        <span className="energy-unit">{payload.series[0].unit}</span>
        <ChartContainer
          config={config}
          className="energy-chart"
          initialDimension={{ width: 320, height: 224 }}
        >
          {payload.chartKind === "POINT_LINE" ? (
            <LineChart
              data={plot.rows}
              accessibilityLayer
              margin={{ left: 0, right: 22, top: 12, bottom: 0 }}
            >
              <CartesianGrid vertical={false} />
              {axis}
              <XAxis
                dataKey="timestamp"
                type="number"
                scale="time"
                domain={[Date.parse(period.start), Date.parse(period.end)]}
                ticks={timeTicks(period)}
                tickLine={false}
                axisLine={false}
                tickMargin={12}
                minTickGap={16}
                tickFormatter={(v) => axisTime(v, period)}
              />
              {domain[0] < 0 ? (
                <ReferenceLine y={0} stroke="var(--energy-axis)" />
              ) : null}
              {tooltip}
              {plot.lines.map((line) => (
                <Line
                  key={line.key}
                  dataKey={line.key}
                  type="linear"
                  connectNulls={false}
                  name={payload.series[line.series].label}
                  stroke={color(payload.series[line.series].metric)}
                  strokeWidth={2.5}
                  dot={line.isolated ? {
                    r: 3,
                    strokeWidth: 0,
                    fill: color(payload.series[line.series].metric),
                  } : false}
                  activeDot={{ r: 4, strokeWidth: 2, stroke: "white" }}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          ) : (
            <BarChart
              data={plot.rows}
              accessibilityLayer
              margin={{ left: 0, right: 22, top: 12, bottom: 0 }}
              barSize={Math.max(3, Math.min(20, 180 / plot.rows.length))}
            >
              <CartesianGrid vertical={false} />
              {axis}
              <XAxis
                dataKey="timestamp"
                type="number"
                scale="time"
                domain={[Date.parse(period.start), Date.parse(period.end)]}
                ticks={timeTicks(period)}
                tickLine={false}
                axisLine={false}
                tickMargin={12}
                minTickGap={16}
                tickFormatter={(v) => axisTime(v, period)}
              />
              {tooltip}
              <Bar
                dataKey="value0"
                fill={color(payload.series[0].metric)}
                radius={[3, 3, 0, 0]}
                isAnimationActive={false}
              />
              {plot.rows
                .filter((row) => row.value0 === null)
                .map((row) => (
                  <ReferenceDot
                    key={String(row.time)}
                    x={Number(row.timestamp)}
                    y={0}
                    r={0}
                    label={{
                      value: "—",
                      position: "top",
                      fill: "var(--energy-muted)",
                      fontSize: 12,
                    }}
                  />
                ))}
            </BarChart>
          )}
        </ChartContainer>
        {payload.series.length > 1 ? (
          <div className="energy-legend">
            {payload.series.map((s) => (
              <span key={s.metric}>
                <i style={{ background: color(s.metric) }} />
                {s.label}
              </span>
            ))}
          </div>
        ) : null}
        {payload.chartKind === "POINT_LINE"
          ? payload.series
              .filter(
                (s) => s.points.filter((p) => p.value !== null).length === 1,
              )
              .map((s) => (
                <p key={s.metric} className="energy-note">
                  {s.label}:{" "}
                  {zh
                    ? "只有一个有效点，无连续趋势。"
                    : "One valid point; no continuous trend."}
                </p>
              ))
          : null}
        {payload.chartKind === "POINT_LINE" &&
        payload.series.some((s) => !s.coverage.missingPeriodsComplete) ? (
          <p className="energy-note">
            {zh
              ? "缺失区间未完整列出，仅展示离散点。"
              : "Missing intervals are incomplete; points shown without connecting lines."}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
function Composition({ payload: p }: { payload: PresentationComposition }) {
  const zh = isChinese(p.label);
  const [selected, setSelected] = useState<string | null>(null);
  const commonTarget = p.components.every((c) => c.to === p.components[0]?.to);
  const pathColor = (path: PresentationComposition["components"][number]) =>
    `var(--energy-${(commonTarget ? path.from : path.to).toLowerCase()})`;
  const config: ChartConfig = Object.fromEntries(
    p.components.map((path, i) => [
      `path${i}`,
      { label: path.label, color: pathColor(path) },
    ]),
  );
  const slices = p.components.map((path, i) => ({
    ...path,
    key: `path${i}`,
    fill: `var(--color-path${i})`,
  }));
  const ring =
    p.totalValue > 0 && p.components.every((c) => c.sharePercent !== null);
  return (
    <Card
      className="energy-presentation"
      aria-label={p.label}
      data-testid="energy-composition"
    >
      <Heading title={p.label} period={p.period} />
      <CardContent>
        <div className={ring ? "energy-ring" : "energy-total-only"}>
          {ring ? (
            <ChartContainer
              config={config}
              className="energy-donut"
              initialDimension={{ width: 180, height: 180 }}
            >
              <PieChart accessibilityLayer>
                <Pie
                  data={slices}
                  dataKey="sharePercent"
                  nameKey="key"
                  innerRadius={64}
                  outerRadius={78}
                  startAngle={90}
                  endAngle={-270}
                  paddingAngle={2}
                  onClick={(entry) => setSelected(`${entry.from}-${entry.to}`)}
                  strokeWidth={0}
                  isAnimationActive={false}
                />
              </PieChart>
            </ChartContainer>
          ) : null}
          <div className="energy-total">
            <span>{p.metric === "loadEnergy" ? (zh ? "总用电量" : "Total consumption") : (zh ? "总量" : "Total")}</span>
            <strong>{energyNumber(p.totalValue, p.unit)}</strong>
            <span>{p.unit}</span>
          </div>
        </div>
        <div className="energy-composition-heading"><span>{zh ? "来源 / 去向" : "Source / destination"}</span><span>{zh ? "电量" : "Energy"}</span><span>{zh ? "占比" : "Share"}</span></div>
        <ul className="energy-composition-list">
          {p.components.map((path) => (
            <li key={`${path.from}-${path.to}`}>
              <button type="button" aria-pressed={selected === `${path.from}-${path.to}`} onClick={() => setSelected(selected === `${path.from}-${path.to}` ? null : `${path.from}-${path.to}`)}>
              <span>
                <i
                  style={{
                    background: pathColor(path),
                  }}
                />
                {pathName(path.from, path.to, zh, path.label, commonTarget)}
              </span>
              <strong>
                {energyNumber(path.value, p.unit)} {p.unit}
              </strong>
              <span>
                {path.sharePercent === null
                  ? "—"
                  : `${energyNumber(path.sharePercent, "%")}%`}
              </span>
              </button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
export const EnergyPresentation = memo(function EnergyPresentation({
  event,
}: {
  event: PresentationEvent;
}) {
  if (event.event_version !== 1 || event.component_version !== 1)
    return (
      <p role="status">
        此内容暂时无法展示 / This content cannot be displayed.
      </p>
    );
  if (event.status === "PENDING")
    return (
      <div className="energy-pending" role="status" aria-label="Loading chart">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-48 w-full" />
      </div>
    );
  if (event.status !== "READY") return null;
  if ("chartKind" in event.payload && ["COMPARISON_BAR", "PRICE_STEP", "COMPOSITION_STACK"].includes(event.payload.chartKind)) {
    const p = event.payload;
    if (p.chartKind === "COMPARISON_BAR" || p.chartKind === "PRICE_STEP" || p.chartKind === "COMPOSITION_STACK") return <ExtendedEnergyChart payload={p} />;
  }
  if (event.component === "energy_trend" && (event.payload.chartKind === "POINT_LINE" || event.payload.chartKind === "BUCKET_BAR"))
    return <Trend payload={event.payload} />;
  if (event.component === "energy_composition" && "components" in event.payload)
    return <Composition payload={event.payload} />;
  return <p role="status">This content cannot be displayed.</p>;
});
