import type { PresentationPointTrend } from "./presentationTypes";
export function hasGap(
  a: string,
  b: string,
  coverage: PresentationPointTrend["series"][number]["coverage"],
): boolean {
  const start = Date.parse(a),
    end = Date.parse(b);
  return (
    !coverage.missingPeriodsComplete ||
    coverage.missingPeriods.some(
      (g) => Date.parse(g.start) < end && Date.parse(g.end) > start,
    )
  );
}
/** Separate line dataKeys retain gaps without adding/interpolating source points. */
export function pointPlot(payload: PresentationPointTrend) {
  const times = [
    ...new Set(payload.series.flatMap((s) => s.points.map((p) => p.time))),
  ].sort((a, b) => Date.parse(a) - Date.parse(b));
  const rows = times.map(
    (time) =>
      ({ time, timestamp: Date.parse(time) }) as Record<
        string,
        string | number | null
      >,
  );
  const index = new Map(times.map((t, i) => [t, i]));
  const lines: { key: string; series: number; isolated: boolean }[] = [];
  payload.series.forEach((s, si) => {
    let segment = -1;
    s.points.forEach((p, i) => {
      rows[index.get(p.time)!][`value${si}`] = p.value;
      if (p.value === null) return;
      const previous = s.points[i - 1];
      // Adjacent native samples prove there is no missing sample between
      // them, even when a legacy coverage summary reports a conflicting gap.
      // Adaptive points farther apart still require the coverage evidence.
      const interval = /^([1-9][0-9]*)([smhd])$/.exec(payload.sampling.sourceInterval);
      const nativeStep = interval
        ? Number(interval[1]) * ({s:1000,m:60000,h:3600000,d:86400000}[interval[2] as "s" | "m" | "h" | "d"])
        : null;
      const nativeAdjacent = previous && nativeStep !== null &&
        Date.parse(p.time) - Date.parse(previous.time) === nativeStep;
      if (
        !previous ||
        previous.value === null ||
        (!nativeAdjacent && hasGap(previous.time, p.time, s.coverage))
      ) {
        segment += 1;
        lines.push({
          key: `series${si}segment${segment}`,
          series: si,
          isolated: true,
        });
      } else lines[lines.length - 1].isolated = false;
      rows[index.get(p.time)!][`series${si}segment${segment}`] = p.value;
    });
  });
  return { rows, lines };
}
