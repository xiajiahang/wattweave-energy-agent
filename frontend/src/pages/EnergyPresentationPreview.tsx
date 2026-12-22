/** Development-only gallery using the exact production presentation components. */
import { EnergyPresentation } from "../components/Chat/EnergyPresentation";
import type {
  PresentationEvent,
  PresentationPeriod,
} from "../state/presentationTypes";
const period: PresentationPeriod = {
  start: "2026-10-03T10:00:00Z",
  end: "2026-10-03T22:00:00Z",
  timezone: "Asia/Shanghai",
  endExclusive: true,
};
const base = {
  type: "presentation" as const,
  event_version: 1 as const,
  answer_id: "preview",
  revision: 2,
  component_version: 1 as const,
  status: "READY" as const,
};
const points = [
  ["2026-10-03T18:00:00+08:00", 85.27],
  ["2026-10-03T18:50:00+08:00", 85.27],
  ["2026-10-03T19:00:00+08:00", 56.54],
  ["2026-10-03T19:50:00+08:00", 56.54],
  ["2026-10-03T20:00:00+08:00", 27.82],
  ["2026-10-03T20:50:00+08:00", 27.82],
  ["2026-10-03T21:00:00+08:00", 20],
  ["2026-10-04T05:55:00+08:00", 20],
] as const;
export const soc: PresentationEvent = {
  ...base,
  block_id: "soc",
  order: 0,
  component: "energy_trend",
  payload: {
    period,
    chartKind: "POINT_LINE",
    sampling: {
      mode: "ADAPTIVE",
      sourceInterval: "5m",
      returnedPointCount: 8,
      summaryBasis: "FULL_SOURCE_SERIES",
    },
    series: [
      {
        metric: "batterySoc",
        label: "电池电量",
        unit: "%",
        coverage: {
          expectedSourcePoints: 144,
          availableSourcePoints: 144,
          missingPeriodCount: 0,
          missingPeriodsComplete: true,
          missingPeriods: [],
        },
        points: points.map(([time, value]) => ({ time, value })),
      },
    ],
  },
};
const day: PresentationPeriod = {
  ...period,
  start: "2026-10-02T16:00:00Z",
  end: "2026-10-03T16:00:00Z",
};
export const composition: PresentationEvent = {
  ...base,
  block_id: "composition",
  order: 1,
  component: "energy_composition",
  payload: {
    period: day,
    metric: "loadEnergy",
    label: "家庭用电来源",
    unit: "kWh",
    totalValue: 28.55,
    components: [
      {
        from: "PV",
        to: "LOAD",
        label: "光伏 → 家庭负载",
        value: 8.779999999999998,
        sharePercent: 30.75306479859894,
      },
      {
        from: "GRID",
        to: "LOAD",
        label: "电网 → 家庭负载",
        value: 13.189999999999998,
        sharePercent: 46.19964973730297,
      },
      {
        from: "ESS",
        to: "LOAD",
        label: "电池 → 家庭负载",
        value: 6.580000000000001,
        sharePercent: 23.047285464098078,
      },
    ],
  },
};
export const buckets: PresentationEvent = {
  ...base,
  block_id: "buckets",
  order: 2,
  component: "energy_trend",
  payload: {
    period: day,
    chartKind: "BUCKET_BAR",
    granularity: "HOUR",
    series: [
      {
        metric: "loadEnergy",
        label: "每小时用电量",
        unit: "kWh",
        buckets: Array.from({ length: 24 }, (_, h) => ({
          start: new Date(Date.UTC(2026, 9, 2, 16 + h)).toISOString(),
          end: new Date(Date.UTC(2026, 9, 2, 17 + h)).toISOString(),
          value:
            h < 6
              ? 1.05
              : h >= 7 && h < 9
                ? 1.55
                : h >= 18 && h < 21
                  ? 2.7
                  : 0.85,
        })),
      },
    ],
  },
};
export const powerComparison: PresentationEvent = {
  ...soc,
  block_id: "power-comparison",
  payload: {
    period,
    chartKind: "POINT_LINE",
    sampling: {
      mode: "ADAPTIVE",
      sourceInterval: "5m",
      returnedPointCount: 8,
      summaryBasis: "FULL_SOURCE_SERIES",
    },
    series: [
      {
        metric: "pvPower",
        label: "光伏功率",
        values: [1.8, 1.2, 0.6, 0.1, 0, 0, 0, 0],
      },
      {
        metric: "loadPower",
        label: "家庭负载功率",
        values: [2.5, 3.1, 3.6, 2.7, 2.4, 2.8, 1.2, 0.8],
      },
      {
        metric: "batteryPower",
        label: "电池功率",
        values: [0.7, 1.9, 3, 2.6, 2.4, 2.8, -0.8, -0.6],
      },
    ].map((s) => ({
      metric: s.metric,
      label: s.label,
      unit: "kW",
      coverage: {
        expectedSourcePoints: 144,
        availableSourcePoints: 144,
        missingPeriodCount: 0,
        missingPeriodsComplete: true,
        missingPeriods: [],
      },
      points: points.map(([time], i) => ({ time, value: s.values[i] })),
    })),
  },
};
export const solarDestinations: PresentationEvent = {
  ...base,
  block_id: "solar-destinations",
  order: 4,
  component: "energy_composition",
  payload: {
    period: day,
    metric: "pvEnergy",
    label: "光伏发电去向",
    unit: "kWh",
    totalValue: 15,
    components: [
      {
        from: "PV",
        to: "LOAD",
        label: "光伏 → 家庭负载",
        value: 8,
        sharePercent: 53.333333333333336,
      },
      {
        from: "PV",
        to: "GRID",
        label: "光伏 → 电网",
        value: 3,
        sharePercent: 20,
      },
      {
        from: "PV",
        to: "ESS",
        label: "光伏 → 电池",
        value: 4,
        sharePercent: 26.666666666666668,
      },
    ],
  },
};
export const chargingSources: PresentationEvent = {
  ...base,
  block_id: "charging-sources",
  order: 5,
  component: "energy_composition",
  payload: {
    period: day,
    metric: "essChargeEnergy",
    label: "电池充电来源",
    unit: "kWh",
    totalValue: 6,
    components: [
      {
        from: "PV",
        to: "ESS",
        label: "光伏 → 电池",
        value: 4,
        sharePercent: 66.66666666666667,
      },
      {
        from: "GRID",
        to: "ESS",
        label: "电网 → 电池",
        value: 2,
        sharePercent: 33.333333333333336,
      },
    ],
  },
};
export const intervalComparison: PresentationEvent = {
  ...base,
  block_id: "interval-comparison",
  order: 6,
  component: "energy_trend",
  payload: {
    period: day,
    baselinePeriod: {
      ...day,
      start: "2026-10-01T16:00:00Z",
      end: "2026-10-02T16:00:00Z",
    },
    chartKind: "COMPARISON_BAR",
    alignment: "PERIOD_OFFSET",
    metric: "pvEnergy",
    label: "两天每小时发电量对比",
    unit: "kWh",
    granularity: "HOUR",
    rows: Array.from({ length: 24 }, (_, h) => ({
      target: {
        start: new Date(Date.UTC(2026, 9, 2, 16 + h)).toISOString(),
        end: new Date(Date.UTC(2026, 9, 2, 17 + h)).toISOString(),
        value: h >= 7 && h <= 17 ? Math.max(0, 3 - Math.abs(12 - h) * 0.5) : 0,
      },
      baseline: {
        start: new Date(Date.UTC(2026, 9, 1, 16 + h)).toISOString(),
        end: new Date(Date.UTC(2026, 9, 1, 17 + h)).toISOString(),
        value:
          h >= 7 && h <= 17 ? Math.max(0, 2.4 - Math.abs(12 - h) * 0.4) : 0,
      },
    })),
  },
};
export const stackedSupply: PresentationEvent = {
  ...base,
  block_id: "stacked-supply",
  order: 7,
  component: "energy_composition",
  payload: {
    period: day,
    chartKind: "COMPOSITION_STACK",
    metric: "loadEnergy",
    label: "每小时家庭用电来源",
    unit: "kWh",
    granularity: "HOUR",
    buckets: Array.from({ length: 24 }, (_, h) => ({
      start: new Date(Date.UTC(2026, 9, 2, 16 + h)).toISOString(),
      end: new Date(Date.UTC(2026, 9, 2, 17 + h)).toISOString(),
      status: "READY" as const,
      totalValue: 2,
      components: [
        {
          from: "PV" as const,
          to: "LOAD" as const,
          label: "光伏 → 家庭负载",
          value: h >= 8 && h <= 16 ? 1 : 0,
          sharePercent: h >= 8 && h <= 16 ? 50 : 0,
        },
        {
          from: "GRID" as const,
          to: "LOAD" as const,
          label: "电网 → 家庭负载",
          value: h >= 8 && h <= 16 ? 0.5 : 1.5,
          sharePercent: h >= 8 && h <= 16 ? 25 : 75,
        },
        {
          from: "ESS" as const,
          to: "LOAD" as const,
          label: "电池 → 家庭负载",
          value: 0.5,
          sharePercent: 25,
        },
      ],
    })),
  },
};
export const tariff: PresentationEvent = {
  ...base,
  block_id: "tariff",
  order: 8,
  component: "energy_trend",
  payload: {
    period: day,
    chartKind: "PRICE_STEP",
    label: "日内15分钟购电电价",
    currency: "EUR",
    unit: "EUR/kWh",
    status: "PARTIAL",
    intervalMinutes: 15,
    intervals: Array.from({ length: 96 }, (_, i) => ({
      start: new Date(Date.UTC(2026, 9, 2, 16, 15 * i)).toISOString(),
      end: new Date(Date.UTC(2026, 9, 2, 16, 15 * (i + 1))).toISOString(),
      value:
        i >= 88
          ? null
          : i >= 44 && i < 52
            ? -0.03
            : i >= 68 && i < 80
              ? 0.36
              : 0.15,
      publishedAt: "2026-10-02T12:00:00Z",
    })),
  },
};
export default function EnergyPresentationPreview() {
  return (
    <main className="energy-preview">
      <header>
        <h1>WATTWEAVE 图表组件</h1>
        <p>shadcn/ui Charts + Recharts · 示例数据 · 与聊天使用同一组件</p>
        <a href="/">返回聊天</a>
      </header>
      <div className="energy-preview-grid">
        {[
          {
            event: soc,
            text: "昨晚电量从 85.27% 降到 20%，主要下降发生在 19:00–21:00。",
          },
          {
            event: composition,
            text: "昨天共用了 28.55 度电，电网供电占比最大，为 46.2%。",
          },
          {
            event: buckets,
            text: "昨天用电最高的时段是 18:00–21:00，每小时 2.7 度。",
          },
          {
            event: powerComparison,
            text: "同区间三个功率指标对比；电池正值为放电、负值为充电。",
          },
          {
            event: solarDestinations,
            text: "光伏发电分别用于家庭用电、电网售电和电池充电。",
          },
          { event: chargingSources, text: "电池充电来自光伏和电网。" },
          {
            event: intervalComparison,
            text: "两天按区间起点对齐，点选可查看各自日期。",
          },
          {
            event: stackedSupply,
            text: "每小时来源使用权威路径数据；这里为明确示例。",
          },
          { event: tariff, text: "15分钟阶梯电价；含负价格，未发布时段留空。" },
        ].map(({ event, text }) => (
          <section key={event.block_id}>
            <p>{text}</p>
            <EnergyPresentation event={event} />
          </section>
        ))}
      </div>
    </main>
  );
}
