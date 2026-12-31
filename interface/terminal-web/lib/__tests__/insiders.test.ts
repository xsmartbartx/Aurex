import { describe, expect, it } from "vitest";
import { describeAlert, isMarketTrade, monthScale, niceStep, parseAmount, tradeNotes } from "../insiders";
import type { InsiderTrade } from "../types";

const month = (purchases: number | null, sales: number | null) => ({ month: "2026-03-01", loaded: true, purchases, sales });

describe("insider chart scale", () => {
  it("steps by round amounts", () => {
    expect([niceStep(100, 4), niceStep(37, 4), niceStep(8, 4), niceStep(0, 4)]).toEqual([50, 10, 2, 1]);
  });
  it("puts purchases and sales on one scale around zero", () => {
    const scale = monthScale([month(10, 0), month(0, 70), month(null, 30)]);
    expect(scale).toEqual({ top: 20, bottom: -80, ticks: [20, 0, -20, -40, -60, -80] });
  });
  it("needs no room for a side without trades", () => {
    expect(monthScale([month(0, 40)])).toMatchObject({ top: 0, bottom: -40 });
    expect(monthScale([month(0, 0), month(null, null)])).toEqual({ top: 0, bottom: 0, ticks: [0] });
  });
});

describe("insider trades", () => {
  const trade = { code: "S", planned: null, amendment: false, amended_later: false, repeated: false } as InsiderTrade;
  it("marks only what changes the reading", () => {
    expect(tradeNotes(trade)).toEqual([]);
    expect(tradeNotes({ ...trade, planned: true, repeated: true }).map((n) => n.label)).toEqual(["Plan", "Repeated"]);
    expect(tradeNotes({ ...trade, code: "G", planned: true })).toEqual([]);
  });
  it("tells trades from awards", () => {
    expect([trade, { ...trade, code: "A" }].map(isMarketTrade)).toEqual([true, false]);
  });
});

describe("insider alerts", () => {
  it("reads amounts the way people type them", () => {
    expect(["", " ", "250000", "250,000", "1 000 000", "$2.5M", "500k", "0.29", "1b"].map(parseAmount))
      .toEqual([0, 0, 250000, 250000, 1000000, 2500000, 500000, 0.29, 1e9]);
  });
  it("refuses what could mean two amounts, and what is not one", () => {
    expect(["2,5M", "1,00", "-5", "abc", "1e6", "M", "9999999B"].map(parseAmount)).toEqual(Array(7).fill(null));
  });
  it("says what an alert watches", () => {
    const alert = { company: null, condition: "insider_purchase", threshold: 0, planned: true } as const;
    expect(describeAlert(alert)).toBe("Any company: purchases of any amount");
    expect(describeAlert({ company: { id: "1", name: "Nvidia", ticker: "NVDA" }, condition: "insider_sale", threshold: 1e6, planned: false }))
      .toBe("NVDA: sales of 1,000,000 USD or more, not under a plan");
  });
});
