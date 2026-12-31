import { fmtSigned } from "./format";
import type { Market, PositionPoint } from "./types";

/** At this height or depth of its three-year range a position counts as stretched. */
export const HIGH = 90;
export const LOW = 10;

/** Markets near the top and near the bottom of their own three-year range, the most stretched first. */
export function stretched(markets: Market[]): { high: Market[]; low: Market[] } {
  const at = (test: (level: number) => boolean) => markets.filter((m) => m.level !== null && m.level !== undefined && test(m.level));
  return {
    high: at((level) => level >= HIGH).sort((a, b) => b.level! - a.level!),
    low: at((level) => level <= LOW).sort((a, b) => a.level! - b.level!),
  };
}

/** Contracts are whole: "+17,046", "−2,132,253". */
export const fmtContracts = (value: number | null | undefined): string => fmtSigned(value, 0);

export type Holder = "speculators" | "hedgers" | "small";

/** One line of the chart, in contracts or in percent of the open interest on that day. */
export function positionLine(points: PositionPoint[], holder: Holder, unit: "contracts" | "share"): { t: string; v: number }[] {
  return points.flatMap((p) => {
    const held = p[holder];
    if (held === null || (unit === "share" && p.open_interest <= 0)) return [];
    return [{ t: p.t, v: unit === "contracts" ? held : (held / p.open_interest) * 100 }];
  });
}
