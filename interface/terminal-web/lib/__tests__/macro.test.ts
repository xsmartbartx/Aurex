import { describe, expect, it } from "vitest";
import { columnScale, fmtPeriod, sortAreas, toggleSlot } from "../macro";
import type { MacroArea } from "../types";

const area = (key: string, value: number | null): MacroArea => ({
  key, name: key,
  values: {
    gdp: value === null ? null
      : { date: "2026-09-30", value, change: null, change_1y: null, quality: "validated", series: "", symbol: "" },
  },
});

describe("macro comparison", () => {
  it("keeps an economy in its slot when another is removed", () => {
    const three = ["US", "EA", "UK"].reduce(toggleSlot, [] as (string | null)[]);
    const without = toggleSlot(three, "EA");
    expect(without.slice(0, 3)).toEqual(["US", null, "UK"]);
    expect(toggleSlot(without, "JP").slice(0, 3)).toEqual(["US", "JP", "UK"]);
  });

  it("does not replace an economy when every slot is taken", () => {
    const full = ["US", "EA", "UK", "JP", "CA", "KR"].reduce(toggleSlot, [] as (string | null)[]);
    expect(toggleSlot(full, "CH")).toEqual(full);
  });

  it("names periods by their end date", () => {
    expect(fmtPeriod("2026-11-30", "M")).toBe("Nov 2026");
    expect(fmtPeriod("2026-09-30", "Q")).toBe("Q3 2026");
    expect(fmtPeriod("2025-12-31", "Q")).toBe("Q4 2025");
  });

  it("sorts missing values last both ways", () => {
    const areas = [area("A", null), area("B", 1), area("C", 3)];
    expect(sortAreas(areas, { key: "gdp", descending: true }).map((a) => a.key)).toEqual(["C", "B", "A"]);
    expect(sortAreas(areas, { key: "gdp", descending: false }).map((a) => a.key)).toEqual(["B", "C", "A"]);
    expect(sortAreas(areas, null)).toBe(areas);
  });

  it("scales a column from its lowest to its highest value", () => {
    const scale = columnScale([area("A", -1), area("B", 3), area("C", null)], "gdp");
    expect([scale(-1), scale(1), scale(3)]).toEqual([0, 0.5, 1]);
    expect(columnScale([area("A", 2)], "gdp")(2)).toBe(0);
  });
});
