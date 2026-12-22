import {
  Bar,
  BarChart,
  Line,
  LineChart,
  CartesianGrid,
  XAxis,
  YAxis,
  ReferenceLine,
} from "recharts";
import { ChartContainer, ChartTooltip } from "../ui/chart";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "../ui/card";
import type {
  PresentationComparisonTrend,
  PresentationPriceTrend,
  PresentationStackComposition,
} from "../../state/presentationTypes";
import { timeTicks, axisTime } from "../../state/energyTimeAxis";
import { plantTime, energyNumber } from "../../state/energyFormatting";

type Payload =
  | PresentationComparisonTrend
  | PresentationPriceTrend
  | PresentationStackComposition;
const colors = ["#3997ff", "#9bc9f8", "#079a81"];
const nodeColor: Record<string, string> = {
  PV: "#e4ab36",
  GRID: "#3997ff",
  ESS: "#079a81",
  LOAD: "#195cba",
};
export function ExtendedEnergyChart({ payload: p }: { payload: Payload }) {
  const zh = /[\u4e00-\u9fff]/.test(p.label);
  const compare = p.chartKind === "COMPARISON_BAR";
  const price = p.chartKind === "PRICE_STEP";
  const stack = p.chartKind === "COMPOSITION_STACK";
  const series: { key: string; label: string; color: string }[] = [];
  // Comparison uses distinct hues; the target keeps its energy identity.
  const palette = compare
    ? p.metric === "pvEnergy"
      ? ["#e4ab36", "#4276c8"]
      : p.metric.startsWith("ess")
        ? ["#079a81", "#9763c4"]
        : ["#3997ff", "#e4ab36"]
    : colors;
  const rows: Record<string, string | number | null>[] = [];
  if (compare) {
    series.push(
      {
        key: "v0",
        label: plantTime(p.period.start, p.period.timezone, "date"),
        color: palette[0],
      },
      {
        key: "v1",
        label: plantTime(p.baselinePeriod.start, p.period.timezone, "date"),
        color: palette[1],
      },
    );
    p.rows.forEach((pair, i) =>
      rows.push({
        x: i,
        v0: pair.target?.value ?? null,
        v1: pair.baseline?.value ?? null,
        t0: pair.target
          ? `${plantTime(pair.target.start, p.period.timezone)} – ${plantTime(pair.target.end, p.period.timezone)}`
          : "—",
        t1: pair.baseline
          ? `${plantTime(pair.baseline.start, p.period.timezone)} – ${plantTime(pair.baseline.end, p.period.timezone)}`
          : "—",
      }),
    );
  } else if (price) {
    series.push({ key: "v0", label: p.label, color: colors[0] });
    p.intervals.forEach((i) => {
      const row = {
        v0: i.value,
        t0: `${plantTime(i.start, p.period.timezone)} – ${plantTime(i.end, p.period.timezone)}`,
        published: i.publishedAt ?? "",
      };
      rows.push(
        { ...row, x: Date.parse(i.start) },
        { ...row, x: Date.parse(i.end) },
      );
    });
  } else {
    const paths = Array.from(
      new Map(
        p.buckets
          .flatMap((b) => b.components)
          .map((c) => [`${c.from}-${c.to}`, c]),
      ).values(),
    );
    const commonTarget = paths.every((c) => c.to === paths[0]?.to);
    const names: Record<string, string[]> = {
      PV: ["光伏供电", "Solar supply"],
      GRID: ["电网购电", "Grid import"],
      ESS: ["电池放电", "Battery discharge"],
    };
    const destinations: Record<string, string[]> = {
      LOAD: ["家庭用电", "Household consumption"],
      GRID: ["电网售电", "Grid export"],
      ESS: ["电池充电", "Battery charging"],
    };
    paths.forEach((c, i) =>
      series.push({
        key: `v${i}`,
        label:
          (commonTarget ? names[c.from] : destinations[c.to])?.[zh ? 0 : 1] ??
          c.label,
        color: nodeColor[commonTarget ? c.from : c.to],
      }),
    );
    p.buckets.forEach((b) => {
      const row: Record<string, string | number | null> = {
        x: (Date.parse(b.start) + Date.parse(b.end)) / 2,
        t0: `${plantTime(b.start, p.period.timezone)} – ${plantTime(b.end, p.period.timezone)}`,
      };
      paths.forEach(
        (c, i) =>
          (row[`v${i}`] =
            b.status === "READY"
              ? (b.components.find((v) => v.from === c.from && v.to === c.to)
                  ?.value ?? null)
              : null),
      );
      rows.push(row);
    });
  }
  const config = Object.fromEntries(
    series.map((s) => [s.key, { label: s.label, color: s.color }]),
  );
  const axisLabel = (x: number) => {
    if (compare) {
      const pair = p.rows[Math.round(x)],
        bucket = pair?.target ?? pair?.baseline;
      if (x === rows.length - 0.5) {
        const last = p.rows.at(-1),
          b = last?.target ?? last?.baseline;
        return b
          ? axisTime(
              Date.parse(b.end),
              last?.target ? p.period : p.baselinePeriod,
            )
          : "";
      }
      return bucket
        ? plantTime(
            bucket.start,
            p.period.timezone,
            p.granularity === "DAY" ? "date" : "clock",
          )
        : "";
    }
    return axisTime(x, p.period);
  };
  const tooltip = (
    <ChartTooltip
      filterNull={false}
      isAnimationActive={false}
      content={({ active, payload }) => {
        const r = payload?.[0]?.payload as
          | Record<string, string | number | null>
          | undefined;
        if (!active || !r) return null;
        return (
          <div className="energy-tooltip">
            {series.map((s, i) => (
              <div key={s.key}>
                <small>{String(r[compare ? `t${i}` : "t0"])}</small>
                <p>
                  <i style={{ background: s.color }} />
                  {s.label}{" "}
                  <strong>
                    {r[s.key] === null
                      ? "—"
                      : price
                        ? new Intl.NumberFormat(zh ? "zh-CN" : "en", {
                            maximumFractionDigits: 6,
                          }).format(Number(r[s.key]))
                        : energyNumber(Number(r[s.key]), p.unit)}{" "}
                    {p.unit}
                  </strong>
                </p>
              </div>
            ))}
          </div>
        );
      }}
    />
  );
  const shared = (
    <>
      {<CartesianGrid vertical={false} />}
      <XAxis
        dataKey="x"
        type="number"
        domain={
          compare
            ? [-0.5, Math.max(0.5, rows.length - 0.5)]
            : [Date.parse(p.period.start), Date.parse(p.period.end)]
        }
        ticks={
          compare
            ? [
                -0.5,
                ...Array.from(
                  { length: 3 },
                  (_, i) => ((i + 1) * rows.length) / 4 - 0.5,
                ),
                rows.length - 0.5,
              ]
            : timeTicks(p.period)
        }
        allowDataOverflow
        tickFormatter={axisLabel}
        tickCount={5}
        minTickGap={25}
        axisLine={false}
        tickLine={false}
      />
      <YAxis
        width={40}
        domain={stack ? [0, "auto"] : ["auto", "auto"]}
        tickLine={false}
        axisLine={false}
      />
      {price ? <ReferenceLine y={0} stroke="var(--energy-gridline)" /> : null}
      {tooltip}
    </>
  );
  return (
    <Card
      className="energy-presentation"
      data-testid="energy-extended"
      data-chart-kind={p.chartKind}
    >
      <CardHeader>
        <CardTitle role="heading" aria-level={3}>
          {p.label}
        </CardTitle>
        <CardDescription>
          {plantTime(p.period.start, p.period.timezone)} –{" "}
          {plantTime(p.period.end, p.period.timezone)}
          {compare ? (
            <>
              <br />
              {plantTime(p.baselinePeriod.start, p.period.timezone)} –{" "}
              {plantTime(p.baselinePeriod.end, p.period.timezone)}
            </>
          ) : null}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <span className="energy-unit">
          {price && !p.unit.includes(p.currency) ? `${p.currency} · ` : ""}
          {p.unit}
        </span>
        <ChartContainer
          config={config}
          className="energy-chart"
          initialDimension={{ width: 320, height: 224 }}
        >
          {price ? (
            <LineChart
              data={rows}
              accessibilityLayer
              margin={{ right: 20, top: 12 }}
            >
              {shared}
              <Line
                dataKey="v0"
                type="stepAfter"
                dot={false}
                connectNulls={false}
                stroke={colors[0]}
                strokeWidth={2.5}
                isAnimationActive={false}
              />
            </LineChart>
          ) : (
            <BarChart
              data={rows}
              accessibilityLayer
              margin={{ right: 20, top: 12 }}
              barGap={0.2}
              barSize={Math.max(
                0.3,
                Math.min(14, (compare ? 80 : 150) / rows.length),
              )}
            >
              {shared}
              {series.map((s) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  fill={s.color}
                  stackId={stack ? "energy" : undefined}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          )}
        </ChartContainer>
        {series.length > 1 ? (
          <div className="energy-legend">
            {series.map((s) => (
              <span key={s.key}>
                <i style={{ background: s.color }} />
                {s.label}
              </span>
            ))}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
