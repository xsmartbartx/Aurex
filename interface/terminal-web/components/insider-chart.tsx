"use client";

import { useState } from "react";
import { fmtFigure } from "@/lib/format";
import { monthScale, SIDE_COLORS } from "@/lib/insiders";
import { fmtPeriod } from "@/lib/macro";
import type { InsiderMonth } from "@/lib/types";
import { cx } from "./ui";

const HEIGHT = 190;
const SIDES = [["purchases", "Purchases"], ["sales", "Sales"]] as const;
const amount = (month: InsiderMonth, side: "purchases" | "sales") => {
  const value = month[side];
  if (value === null) return month.loaded ? "price not stated" : "not loaded";
  return value === 0 ? "none" : fmtFigure(value);
};

/** Value bought (above the line) and sold (below it) in each month, on one scale. */
export function MonthlyTrades({ months }: { months: InsiderMonth[] }) {
  const [active, setActive] = useState<number | null>(null);
  const { top, bottom, ticks } = monthScale(months);
  const range = top - bottom || 1;
  const y = (value: number) => ((top - value) / range) * HEIGHT;
  const every = Math.ceil(months.length / 6);
  const shown = active === null ? null : months[active];
  return (
    <figure className="relative px-3 pt-2 pb-1">
      <figcaption className="flex min-h-5 flex-wrap items-center gap-x-4 text-[11px] text-dim">
        {SIDES.map(([key, name]) => (
          <span key={key} className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-xs" style={{ background: SIDE_COLORS[key] }} />
            {name}{shown && <span className="num text-fg">{amount(shown, key)}</span>}
          </span>
        ))}
        {months.some((month) => !month.loaded) && (
          <span className="flex items-center gap-1.5 text-faint">
            <span className="inline-block h-2.5 w-2.5 rounded-xs border border-line-strong"
                  style={{ background: "repeating-linear-gradient(135deg, transparent 0 2px, rgb(128 140 164 / 0.5) 2px 3px)" }} />
            Not loaded
          </span>
        )}
        <span className="num ml-auto text-faint">{shown ? fmtPeriod(shown.month, "M") : "USD by month"}</span>
      </figcaption>
      <div className="mt-2 flex" aria-hidden="true">
        <div className="relative w-12 shrink-0" style={{ height: HEIGHT }}>
          {ticks.map((tick) => (
            <span key={tick} className="num absolute right-2 -translate-y-1/2 text-[10.5px] text-faint" style={{ top: y(tick) }}>
              {tick === 0 ? "0" : fmtFigure(Math.abs(tick))}
            </span>
          ))}
        </div>
        <div className="relative flex min-w-0 flex-1" style={{ height: HEIGHT }} onMouseLeave={() => setActive(null)}>
          {ticks.map((tick) => (
            <span key={tick} className={tick === 0 ? "absolute inset-x-0 h-px bg-line-strong" : "absolute inset-x-0 h-px bg-line"}
                  style={{ top: y(tick) }} />
          ))}
          {months.map((month, index) => (
            <div key={month.month} className="relative min-w-0 flex-1" onMouseEnter={() => setActive(index)}
                 style={{
                   background: !month.loaded ? "repeating-linear-gradient(135deg, transparent 0 5px, rgb(128 140 164 / 0.16) 5px 6px)"
                     : active === index ? "rgb(220 226 236 / 0.05)" : undefined,
                 }}>
              {SIDES.map(([key]) => {
                const value = month[key] ?? 0;
                if (value <= 0) return null;
                const height = Math.max(2, (value / range) * HEIGHT - 1);
                return (
                  <span key={key} className="absolute left-1/2 w-3/5 max-w-6 -translate-x-1/2"
                        style={{
                          background: SIDE_COLORS[key], height, top: key === "purchases" ? y(0) - height : y(0) + 1,
                          borderRadius: key === "purchases" ? "3px 3px 0 0" : "0 0 3px 3px",
                        }} />
                );
              })}
            </div>
          ))}
        </div>
      </div>
      <div className="mt-1 ml-12 flex" aria-hidden="true">
        {months.map((month, index) => (
          <span key={month.month} className="num relative h-4 min-w-0 flex-1 text-[10.5px] whitespace-nowrap text-faint">
            {index % every === 0 && (
              <span className={cx("absolute", index > 0 && index === months.length - 1 ? "right-0" : "left-1/2 -translate-x-1/2")}>
                {fmtPeriod(month.month, "M").replace(" 20", " ’")}
              </span>
            )}
          </span>
        ))}
      </div>
      <table className="sr-only">
        <caption>Value of insider purchases and sales by month, in US dollars</caption>
        <thead><tr><th>Month</th><th>Purchases</th><th>Sales</th></tr></thead>
        <tbody>
          {months.map((month) => (
            <tr key={month.month}>
              <th>{fmtPeriod(month.month, "M")}</th><td>{amount(month, "purchases")}</td><td>{amount(month, "sales")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
