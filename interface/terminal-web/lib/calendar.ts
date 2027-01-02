import type { Auction, AuctionPoint, CalendarItem, EventAlert } from "./types";

// A calendar is read in the reader's own time; the rest of the terminal uses UTC.
export const localZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

/** The day of a moment in a time zone, as 2027-01-13. */
export function dayIn(at: string | Date, zone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(new Date(at));
  const part = (type: string) => parts.find((p) => p.type === type)!.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

export function timeIn(at: string, zone: string): string {
  return new Date(at).toLocaleTimeString("en-GB", { timeZone: zone, hour: "2-digit", minute: "2-digit", hour12: false });
}

/** "Wednesday 13 January", with the year only when it is another one. */
export function dayTitle(day: string, today: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", {
    timeZone: "UTC", weekday: "long", day: "numeric", month: "long",
    ...(day.slice(0, 4) === today.slice(0, 4) ? {} : { year: "numeric" }),
  }).replace(",", ""); // browsers differ on the comma
}

/** "Today", "Tomorrow", "in 5 days", "yesterday", "3 days ago". */
export function distance(day: string, today: string): string {
  const days = Math.round((Date.parse(day) - Date.parse(today)) / 86_400_000);
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
}

export function byDay(items: CalendarItem[], zone: string): { day: string; items: CalendarItem[] }[] {
  const days: { day: string; items: CalendarItem[] }[] = [];
  for (const item of items) {
    const day = dayIn(item.scheduled_at, zone);
    if (days.at(-1)?.day !== day) days.push({ day, items: [] });
    days.at(-1)!.items.push(item);
  }
  return days;
}

/** The period a stored value is about: "Nov 2026", "Q3 2026" or "31 Dec 2026". */
export function periodOf(date: string, frequency: string): string {
  const when = new Date(`${date}T00:00:00Z`);
  if (frequency === "Q") return `Q${Math.floor(when.getUTCMonth() / 3) + 1} ${when.getUTCFullYear()}`;
  return when.toLocaleDateString("en-GB", {
    timeZone: "UTC", month: "short", year: "numeric", ...(frequency === "D" ? { day: "numeric" } : {}),
  });
}

/** An amount offered, in billions of dollars: "$42B", "$24.5B". */
export const fmtOffering = (value: number | null | undefined): string =>
  value === null || value === undefined ? "—" : `$${Number((value / 1e9).toFixed(1))}B`;

export const RATE_NAME: Record<string, string> = {
  yield: "High yield", discount: "High discount rate", margin: "High margin over the index",
};

export const AUCTION_GROUPS = [
  { value: "notes", label: "Notes & bonds", groups: ["note", "bond"] },
  { value: "bills", label: "Bills", groups: ["bill", "cmb"] },
  { value: "other", label: "TIPS & FRN", groups: ["tips", "frn"] },
  { value: "all", label: "All", groups: null },
] as const;
export type AuctionGroup = (typeof AUCTION_GROUPS)[number]["value"];

export function auctionsIn(results: Auction[], group: AuctionGroup): Auction[] {
  const groups: readonly string[] | null = AUCTION_GROUPS.find((g) => g.value === group)!.groups;
  return groups ? results.filter((r) => groups.includes(r.group)) : results;
}

export type AuctionMeasure = "rate" | "bid_to_cover" | "indirect";

export function auctionLine(points: AuctionPoint[], measure: AuctionMeasure): { t: string; v: number }[] {
  // A chart has one value a day: of two auctions on one day, which only cash management bills have, the last stays.
  const days = new Map<string, number>();
  for (const point of points) {
    const value = point[measure];
    if (value !== null) days.set(point.t, value);
  }
  return [...days].map(([t, v]) => ({ t, v }));
}

export const LEADS = [
  { minutes: 15, label: "15 minutes" }, { minutes: 60, label: "1 hour" }, { minutes: 180, label: "3 hours" },
  { minutes: 1440, label: "1 day" }, { minutes: 10080, label: "1 week" },
] as const;

export const TOPIC_GROUPS = [
  { label: "Major events", kind: null }, { label: "Central banks", kind: "policy" }, { label: "Statistics", kind: "release" },
  { label: "Auctions", kind: "auction" },
] as const;

function leadText(minutes: number): string {
  const known = LEADS.find((lead) => lead.minutes === minutes);
  if (known) return known.label;
  const [size, unit] = minutes % 1440 === 0 ? [1440, "days"] : minutes % 60 === 0 ? [60, "hours"] : [1, "minutes"];
  return `${minutes / size} ${unit}`;
}

/** One reminder in words: "U.S. consumer prices (CPI), 1 hour before". */
export const describeReminder = (alert: Pick<EventAlert, "topic" | "threshold">): string =>
  `${alert.topic.name}, ${leadText(alert.threshold)} before`;

/** Whether one of the reminders that are on covers an event. The rule is the one the API follows. */
export function isFollowed(item: Pick<CalendarItem, "topic" | "meta">, alerts: Pick<EventAlert, "topic" | "active">[]): boolean {
  const broad = item.meta.major ? ["major", `major:${item.meta.region}`] : [];
  return alerts.some(({ active, topic }) => active && (topic.key === item.topic || broad.includes(topic.key)));
}
