import { describe, expect, it } from "vitest";
import { changeSuffix, comparable, defaultCompanies, visibleCompanies } from "../companies";
import { columnScale, sortRows } from "../macro";
import type { CompanyRow } from "../types";

const company = (id: string, revenue: number | null, unit = "USD", demonstration = false): CompanyRow => ({
  id, name: id, ticker: id, industry: null, demonstration, period_end: "2026-09-30", fiscal_year: null, filed_at: "2026-10-30",
  values: { revenue: revenue === null ? null : { value: revenue, unit, change: null } },
});

describe("company comparison", () => {
  const rows = [company("A", 5), company("B", 900, "CNY"), company("C", 20), company("D", null)];

  it("does not rank an amount in another currency", () => {
    const ranked = sortRows(comparable(rows), { key: "revenue", descending: true });
    expect(ranked.map((r) => r.id)).toEqual(["C", "A", "B", "D"]);
    expect(columnScale(comparable(rows), "revenue")(20)).toBe(1);
  });
  it("keeps invented companies apart from real ones", () => {
    const mixed = [...rows, company("X.DEMO", 1, "USD", true)];
    expect(visibleCompanies(mixed, false).map((r) => r.id)).toEqual(["A", "B", "C", "D"]);
    expect(visibleCompanies(mixed, true)).toHaveLength(5);
    expect(visibleCompanies([company("X.DEMO", 1, "USD", true)], false)).toHaveLength(1); // nothing real is loaded
  });
  it("starts the chart with the largest companies", () => {
    expect(defaultCompanies([1, 9, 3, 7, 5].map((v) => company(`R${v}`, v)))).toEqual(["R9", "R7", "R5", "R3"]);
  });
  it("names the unit of a change", () => {
    expect(["percent", "ratio", "USD"].map(changeSuffix)).toEqual([" pp", "x", "%"]);
  });
});
