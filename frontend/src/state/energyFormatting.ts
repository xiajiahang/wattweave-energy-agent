/** Presentation-only formatting: source snapshots and copied facts stay exact. */
export function energyNumber(value: number | null, unit: string): string {
  if (value === null) return "—";
  const digits = unit === "kW" ? 3 : 2;
  const threshold = 10 ** -digits;
  if (value !== 0 && Math.abs(value) < threshold)
    return value < 0 ? `>−${threshold}` : `<${threshold}`;
  return new Intl.NumberFormat(undefined, {
    maximumFractionDigits: digits,
  }).format(value);
}
export function plantTime(
  time: string,
  timezone: string,
  style: "full" | "clock" | "date" = "full",
): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(time));
  const get = (key: string) => parts.find((p) => p.type === key)?.value ?? "";
  const date = `${get("year")}-${get("month")}-${get("day")}`;
  const clock = `${get("hour")}:${get("minute")}`;
  return style === "date"
    ? date.slice(5)
    : style === "clock"
      ? clock
      : `${date} ${clock}`;
}
