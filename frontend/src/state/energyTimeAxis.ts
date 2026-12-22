import type { PresentationPeriod } from "./presentationTypes";
import { plantTime } from "./energyFormatting";
export function timeTicks(period: PresentationPeriod): number[] {
  const start = Date.parse(period.start),
    end = Date.parse(period.end);
  const steps = [
    60000, 300000, 900000, 1800000, 3600000, 10800000, 21600000, 43200000,
    86400000, 604800000, 2592000000,
  ];
  const step = steps.find((s) => (end - start) / s <= 4) ?? (end - start) / 4;
  const ticks = [start];
  // Anchor to the requested Plant-local boundary, never shift or resample data.
  for (let t = start + step; t < end; t += step) ticks.push(t);
  ticks.push(end);
  return ticks;
}
export function axisTime(value: number, period: PresentationPeriod): string {
  const iso = new Date(value).toISOString();
  if (Date.parse(period.end) - Date.parse(period.start) > 86400000)
    return plantTime(iso, period.timezone, "date");
  const clock = plantTime(iso, period.timezone, "clock");
  return value === Date.parse(period.end) && clock === "00:00"
    ? "24:00"
    : clock;
}
