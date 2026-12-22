import { expect, it } from "vitest";
import { energyNumber, plantTime } from "./energyFormatting";
import { pointPlot } from "./energyChartData";
import { trend } from "./presentation.fixtures";
it("formats UTC in the Plant timezone including a DST change, independent of browser timezone", () => {
  expect(plantTime("2026-10-03T10:00:00Z", "Asia/Shanghai")).toBe(
    "2026-10-03 18:00",
  );
  expect(plantTime("2026-10-03T22:00:00Z", "Asia/Shanghai")).toBe(
    "2026-10-04 06:00",
  );
  expect(plantTime("2026-11-01T05:30:00Z", "America/New_York")).toBe(
    "2026-11-01 01:30",
  );
  expect(plantTime("2026-11-01T06:30:00Z", "America/New_York")).toBe(
    "2026-11-01 01:30",
  );
});
it("hides floating point tails but never turns tiny nonzero, signed or missing values into zero", () => {
  expect(energyNumber(8.779999999999998, "kWh")).toBe("8.78");
  expect(energyNumber(-0.678, "kW")).toBe("-0.678");
  expect(energyNumber(0.0001, "kW")).toBe("<0.001");
  expect(energyNumber(-0.0001, "kW")).toBe(">−0.001");
  expect(energyNumber(0, "kWh")).toBe("0");
  expect(energyNumber(null, "kWh")).toBe("—");
});
it("splits known gaps and incomplete coverage without inserting source times or changing source values", () => {
  if (
    trend.status !== "READY" ||
    trend.component !== "energy_trend" ||
    trend.payload.chartKind !== "POINT_LINE"
  )
    throw Error();
  const payload = {
    ...trend.payload,
    series: [
      {
        ...trend.payload.series[0],
        points: [
          { time: "2026-10-04T18:00:00+08:00", value: 80 },
          { time: "2026-10-04T19:00:00+08:00", value: 55 },
          { time: "2026-10-04T19:55:00+08:00", value: 20 },
        ],
      },
    ],
  };
  const plot = pointPlot(payload);
  expect(plot.rows.map((r) => r.value0)).toEqual([80, 55, 20]);
  expect(plot.lines).toHaveLength(2);
  expect(plot.lines.map((l) => l.isolated)).toEqual([true, false]);
  expect(
    pointPlot({
      ...payload,
      series: [
        {
          ...payload.series[0],
          coverage: {
            ...payload.series[0].coverage,
            missingPeriodsComplete: false,
          },
        },
      ],
    }).lines.every((l) => l.isolated),
  ).toBe(true);
});
