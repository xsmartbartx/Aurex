import { describe, expect, it } from "vitest";
import { fmtAge, fmtCompact, fmtFigure, fmtMove, fmtPct, fmtPrice, fmtSigned, quoteMove, tone } from "../format";

describe("number formatting", () => {
  it("shows prices with precision that fits their size", () => {
    expect(fmtPrice(1.12145)).toBe("1.1215");
    expect(fmtPrice(262.054)).toBe("262.05");
    expect(fmtPrice(null)).toBe("—");
  });
  it("signs changes with a typographic minus", () => {
    expect(fmtSigned(1.5)).toBe("+1.50");
    expect(fmtSigned(-1.5)).toBe("−1.50");
    expect(fmtPct(-0.25)).toBe("−0.25%");
  });
  it("gives the change of a percentage in points, and of a price in percent", () => {
    const inflation = { unit: "percent", change: -0.0607, change_pct: -1.62 };
    const spread = { unit: "percentage points", change: 0.05, change_pct: -125 };
    const price = { unit: "USD", change: 2.5, change_pct: 1.25 };
    expect([inflation, spread, price].map(fmtMove)).toEqual(["−0.061 pp", "+0.050 pp", "+1.25%"]);
    expect(fmtMove({ ...inflation, change: 0.25 })).toBe("+0.25 pp");
    expect(fmtMove({ ...inflation, change: 0 })).toBe("0.00 pp");
    expect(quoteMove(spread)).toBe(0.05);
    expect(fmtMove(null)).toBe("—");
    expect(fmtMove({ unit: "percent", change: null, change_pct: null })).toBe("—");
  });
  it("gives no direction to a change that rounds to zero", () => {
    expect(fmtSigned(-0.004)).toBe("0.00");
    expect(fmtSigned(0.3, 0)).toBe("0");
    expect(fmtSigned(-0.006)).toBe("−0.01");
  });
  it("shows a reported figure in its unit", () => {
    expect(fmtFigure(33.04, "percent")).toBe("33.0%");
    expect(fmtFigure(-1.254, "ratio")).toBe("−1.25x");
    expect(fmtFigure(478_900_000_000, "USD")).toBe("478.90B");
    expect(fmtFigure(8.97, "USD/shares")).toBe("8.97");
    expect(fmtFigure(1_500_000_000, "CNY")).toBe("1.50B CNY");
    expect(fmtFigure(undefined)).toBe("—");
  });
  it("abbreviates large amounts", () => {
    expect(fmtCompact(21_540_000_000)).toBe("21.54B");
    expect(fmtCompact(-1_500_000)).toBe("−1.5M");
  });
  it("colors by direction", () => {
    expect(tone(1)).toBe("text-up");
    expect(tone(-1)).toBe("text-down");
    expect(tone(0)).toBe("text-dim");
  });
  it("describes data age", () => {
    const now = new Date("2026-11-15T12:00:00Z");
    expect(fmtAge("2026-11-15T11:30:00Z", now)).toBe("30 min ago");
    expect(fmtAge("2026-11-12T12:00:00Z", now)).toBe("3 d ago");
  });
});
