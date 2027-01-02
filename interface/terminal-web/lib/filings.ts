import type { Filing, FilingAlert, FilingRow, Owner } from "./types";

export const ANY_TOPIC = "any";

/** How many filings about a topic the companies have together; without a topic, all filings. */
export function countOf(rows: Pick<FilingRow, "filings" | "topics">[], topic: string | null): number {
  return rows.reduce((sum, row) => sum + (topic ? (row.topics[topic] ?? 0) : row.filings), 0);
}

/** What a filing reports. A Schedule 13D or 13G with data names the owner and the share. */
export function filingText(filing: Pick<Filing, "what" | "holder" | "percent">): string {
  return filing.holder && filing.percent !== null ? `${filing.holder}: ${stakeText(filing.percent)} of the shares` : filing.what;
}

/** A stake as owners report it, with at most two decimals: "7.48%", "5%". */
export function stakeText(percent: number): string {
  return `${Number(percent.toFixed(2))}%`;
}

/** The change since the report before, in points, or null when there is nothing to compare with. */
export function stakeChange(owner: Pick<Owner, "percent" | "previous_percent">): number | null {
  return owner.previous_percent === null ? null : Number((owner.percent - owner.previous_percent).toFixed(2));
}

/** One alert in words: "TSLA: warning signs". */
export function describeFilingAlert(alert: Pick<FilingAlert, "company" | "topic">): string {
  const company = alert.company ? (alert.company.ticker ?? alert.company.name) : "Any company";
  const name = alert.topic.name;
  return `${company}: ${name.charAt(0).toLowerCase()}${name.slice(1)}`;
}
