/** Lines a comparison chart can hold. An entry keeps its slot, and so its color, until it is removed. */
export const SLOT_COLORS = ["#f0b44c", "#5fa8ff", "#b78cff", "#3fcf8e", "#ff8f70", "#c5cedb"] as const;
export type Slots = (string | null)[];

/** Add an entry to the first free slot, or free its slot. A full chart stays as it is. */
export function toggleSlot(slots: Slots, entry: string): Slots {
  const next = Array.from({ length: SLOT_COLORS.length }, (_, i) => slots[i] ?? null);
  const at = next.indexOf(entry);
  const target = at >= 0 ? at : next.indexOf(null);
  if (target >= 0) next[target] = at >= 0 ? null : entry;
  return next;
}

/** "Nov 2026" for a month, "Q3 2026" for a quarter. Dates are period ends, read in UTC. */
export function fmtPeriod(date: string, frequency: string): string {
  const day = new Date(`${date.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(day.getTime())) return "—";
  if (frequency === "Q") return `Q${Math.floor(day.getUTCMonth() / 3) + 1} ${day.getUTCFullYear()}`;
  return day.toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });
}

export type Sort = { key: string; descending: boolean } | null;

type Row = { values: Record<string, { value: number } | null | undefined> };

/** Rows by one column; those without a value go last in either direction. */
export function sortRows<T extends Row>(rows: T[], sort: Sort): T[] {
  if (!sort) return rows;
  return [...rows].sort((a, b) => {
    const [x, y] = [a.values[sort.key]?.value, b.values[sort.key]?.value];
    if (x === undefined || y === undefined) return Number(x === undefined) - Number(y === undefined);
    return sort.descending ? y - x : x - y;
  });
}

/** Position of each value between the lowest and highest of its column, 0 to 1, for shading. */
export function columnScale(rows: Row[], key: string): (value: number) => number {
  const values = rows.flatMap((r) => r.values[key]?.value ?? []);
  const [lo, hi] = [Math.min(...values), Math.max(...values)];
  return (value) => (values.length && hi > lo ? (value - lo) / (hi - lo) : 0);
}
