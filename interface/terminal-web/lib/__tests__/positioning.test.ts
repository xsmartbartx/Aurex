import { describe, expect, it } from "vitest";
import { alertConditions, fmtMove, fmtPrice, hasReturn, quoteMove } from "../format";
import { positionLine, stretched } from "../positioning";
import type { Market } from "../types";

const market = (key: string, level: number | null | undefined) => ({ key, name: key, level }) as Market;

describe("positioning", () => {
  it("names the markets at the edges of their range, the most stretched first", () => {
    const { high, low } = stretched([
      market("A", 91), market("B", 100), market("C", 50), market("D", 10), market("E", 0), market("F", null), market("G", undefined),
    ]);
    expect(high.map((m) => m.key)).toEqual(["B", "A"]);
    expect(low.map((m) => m.key)).toEqual(["E", "D"]);
  });
  it("draws contracts or the share of open interest", () => {
    const points = [
      { t: "2026-12-21", speculators: -50, hedgers: 40, small: 10, open_interest: 200 },
      { t: "2026-12-28", speculators: 30, hedgers: -30, small: 0, open_interest: 0 },
    ];
    expect(positionLine(points, "speculators", "contracts").map((p) => p.v)).toEqual([-50, 30]);
    expect(positionLine(points, "hedgers", "share")).toEqual([{ t: "2026-12-21", v: 20 }]);
    const unknown = [{ ...points[0], small: null }, points[1]];
    expect(positionLine(unknown, "small", "contracts")).toEqual([{ t: "2026-12-28", v: 0 }]);
  });
  it("shows a position as whole contracts, never as a price with a return", () => {
    const quote = { unit: "contracts", change: -3754, change_pct: -2.2 };
    expect([fmtPrice(166059, "contracts"), fmtMove(quote), quoteMove(quote)]).toEqual(["166,059", "−3,754", -3754]);
    expect(alertConditions(["above", "change_pct_above", "change_pct_below"], "contracts")).toEqual(["above"]);
    expect(alertConditions(["above", "change_pct_above"], "USD")).toEqual(["above", "change_pct_above"]);
    expect([hasReturn("contracts"), hasReturn("percent"), hasReturn("USD")]).toEqual([false, false, true]);
  });
});
