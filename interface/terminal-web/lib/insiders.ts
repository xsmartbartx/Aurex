import { fmtNumber } from "./format";
import type { InsiderAlert, InsiderMonth, InsiderTrade } from "./types";

/** Colors of the two sides in charts; both pass the contrast and color-blindness checks on the panel color. */
export const SIDE_COLORS = { purchases: "#3987e5", sales: "#c98500" } as const;

/** A round step that splits a range into at most `parts` intervals: 1, 2 or 5 times a power of ten. */
export function niceStep(range: number, parts: number): number {
  if (!(range > 0)) return 1;
  const raw = range / parts;
  const power = 10 ** Math.floor(Math.log10(raw));
  return ([1, 2, 5, 10].find((m) => m * power >= raw * (1 - 1e-9)) ?? 10) * power;
}

/** One scale for both sides: purchases above zero, sales below. The ends are round amounts that hold every month. */
export function monthScale(months: InsiderMonth[]): { top: number; bottom: number; ticks: number[] } {
  const highest = Math.max(0, ...months.map((m) => m.purchases ?? 0));
  const lowest = Math.max(0, ...months.map((m) => m.sales ?? 0));
  if (highest + lowest === 0) return { top: 0, bottom: 0, ticks: [0] };
  const step = niceStep(highest + lowest, 4);
  const [up, down] = [highest, lowest].map((value) => Math.max(0, Math.ceil(value / step - 1e-9)));
  return {
    top: up * step,
    bottom: -down * step,
    ticks: Array.from({ length: up + down + 1 }, (_, i) => (up - i) * step),
  };
}

export const isMarketTrade = (trade: InsiderTrade) => trade.code === "P" || trade.code === "S";

/** What a reader has to know about one line before reading its figures. */
export function tradeNotes(trade: InsiderTrade): { label: string; title: string }[] {
  const notes = [];
  // A form carries one mark for all its lines, and it speaks of trades, not of awards or tax.
  if (trade.planned && isMarketTrade(trade)) {
    notes.push({ label: "Plan", title: "The form says it was made under a Rule 10b5-1 plan, set up in advance" });
  }
  if (trade.amendment) {
    notes.push({ label: "Amendment", title: "Corrects an earlier form. Listed, but not added to the totals" });
  }
  if (trade.amended_later) {
    notes.push({ label: "Amended", title: "A later form corrects this filing; the figures here are the original ones" });
  }
  if (trade.repeated) {
    notes.push({ label: "Repeated", title: "The same shares, reported by a related owner as well. Counted once" });
  }
  return notes;
}

/** An amount as people type it: "250,000", "250 000", "2.5M" or nothing at all, which is zero. Null when unreadable:
 * "2,5M" is refused, because a comma could mean thousands or decimals there. */
export function parseAmount(text: string): number | null {
  const match = /^((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)([kmb]?)$/i.exec(text.replace(/\s|^\s*\$/g, "") || "0");
  if (!match) return null;
  const size = { "": 1, k: 1e3, m: 1e6, b: 1e9 }[match[2].toLowerCase() as "" | "k" | "m" | "b"];
  const amount = Number(match[1].replaceAll(",", "")) * size;
  return amount < 1e15 ? Math.round(amount * 100) / 100 : null;
}

/** One alert in words: "NVDA: sales of 1,000,000 USD or more, not under a plan". */
export function describeAlert(alert: Pick<InsiderAlert, "company" | "condition" | "threshold" | "planned">): string {
  const company = alert.company ? (alert.company.ticker ?? alert.company.name) : "Any company";
  const side = alert.condition === "insider_purchase" ? "purchases" : "sales";
  const amount = alert.threshold > 0 ? ` of ${fmtNumber(alert.threshold, 0)} USD or more` : " of any amount";
  return `${company}: ${side}${amount}${alert.planned ? "" : ", not under a plan"}`;
}
