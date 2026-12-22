"use client";

import { ArrowDown, ArrowUp, CandlestickChart } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { LineChart } from "@/components/chart";
import { ProvenanceLine } from "@/components/provenance";
import { Button, cx, Empty, ErrorNote, Input, Panel, Skeleton, Tabs } from "@/components/ui";
import { fmtSigned } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import { columnScale, fmtPeriod, SLOT_COLORS, type Slots, type Sort, sortAreas, toggleSlot } from "@/lib/macro";
import type { Macro, MacroHistory, MacroIndicator, MacroValue } from "@/lib/types";

const YEARS = [5, 10, 25] as const;
const NO_CHANGE = "The source has no value for the period to compare with";
const DEFAULT_SLOTS: Slots = ["US", "EA", "UK", "JP", null, null];

/** Changes stay neutral in color: a higher rate is not good or bad by itself. */
function Cells({ value, frequency, shade }: { value: MacroValue | null; frequency: string; shade: number }) {
  if (!value) {
    return (
      <>
        <td className="border-l border-line py-1 pr-2 text-right text-faint" title="No value for this economy">—</td>
        <td /><td /><td />
      </>
    );
  }
  return (
    <>
      <td className="num border-l border-line py-1 pr-2 text-right text-fg"
          style={{ background: `rgb(95 168 255 / ${(shade * 0.28).toFixed(3)})` }}
          title={value.quality === "validated" ? undefined : `Marked ${value.quality} by the source`}>
        {value.value.toFixed(1)}%{value.quality !== "validated" && <span className="text-faint">*</span>}
      </td>
      <td className="num py-1 pr-2 text-right text-dim"
          title={value.change === null ? NO_CHANGE : undefined}>{fmtSigned(value.change, 1)}</td>
      <td className="num py-1 pr-2 text-right text-dim"
          title={value.change_1y === null ? NO_CHANGE : undefined}>{fmtSigned(value.change_1y, 1)}</td>
      <td className="py-1 pr-2 text-right text-[11px] whitespace-nowrap text-faint">
        <Link href={`/app/markets?symbol=${encodeURIComponent(value.symbol)}`} className="hover:text-fg"
              title={`Open ${value.symbol} in Markets: full history, alerts and export`}>
          {fmtPeriod(value.date, frequency)} <CandlestickChart size={11} className="inline" />
        </Link>
      </td>
    </>
  );
}

function Comparison({ indicators, slots, day }: { indicators: MacroIndicator[]; slots: Slots; day: string }) {
  const [indicator, setIndicator] = useStored<string>("macro-indicator", "inflation");
  const [years, setYears] = useStored<number>("macro-years", 10);
  const chosen = slots.filter((s): s is string => s !== null);
  const current = indicators.find((i) => i.key === indicator) ?? indicators[0];
  const history = useApi<MacroHistory>(
    chosen.length ? `/markets/macro/${current.key}` : null, { area: chosen, years, ...(day ? { date: day } : {}) },
  );
  const data = history.data;
  const lines = useMemo(
    () => (data?.series ?? []).map((s) => ({ name: s.area, points: s.points, color: SLOT_COLORS[slots.indexOf(s.area)] })),
    [data, slots],
  );
  return (
    <Panel title="Comparison" bodyClassName="flex flex-col" className="min-h-96"
           actions={
             <div className="flex gap-1">
               {YEARS.map((y) => (
                 <Button key={y} size="sm" aria-pressed={years === y} className={cx(years === y && "text-gold")}
                         onClick={() => setYears(y)}>{y}Y</Button>
               ))}
             </div>
           }>
      <Tabs value={current.key} onChange={setIndicator} options={indicators.map((i) => ({ value: i.key, label: i.name }))} />
      <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 pt-2 text-[11px] text-dim">
        {data?.series.map((s) => (
          <span key={s.area} className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4" style={{ background: SLOT_COLORS[slots.indexOf(s.area)] }} />{s.name}
          </span>
        ))}
        {!!data?.missing.length && (
          <span className="text-faint">No data: {data.missing.map((m) => m.name).join(", ")}</span>
        )}
      </div>
      <div className="min-h-72 flex-1 px-1 pb-1">
        {!chosen.length ? <Empty title="Choose an economy in the table" />
          : history.error ? <ErrorNote error={history.error} onRetry={history.reload} />
          : !data ? <Skeleton rows={8} />
          : lines.length ? <LineChart series={lines} percent /> : <Empty title="No values in this range" />}
      </div>
      <p className="border-t border-line px-3 py-1.5 text-[11px] text-faint">{current.definition}</p>
    </Panel>
  );
}

export default function MacroPage() {
  const [day, setDay] = useState("");
  const [sort, setSort] = useState<Sort>(null);
  const [slots, setSlots] = useStored<Slots>("macro-areas", DEFAULT_SLOTS);
  const { data, error, reload } = useApi<Macro>("/markets/macro", day ? { date: day } : undefined);
  const today = new Date().toISOString().slice(0, 10);
  const full = slots.filter(Boolean).length >= SLOT_COLORS.length;

  function cycle(key: string) {
    setSort(sort?.key !== key ? { key, descending: true } : sort.descending ? { key, descending: false } : null);
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Macro</h1>
        <label className="flex items-center gap-2 text-[11.5px] text-dim">
          On
          <Input type="date" value={day || data?.date || ""} max={today} min="2001-01-01" className="w-40"
                 onChange={(e) => setDay(e.target.value === today ? "" : e.target.value)} aria-label="Comparison date" />
        </label>
        {day && <Button size="sm" onClick={() => setDay("")}>Latest</Button>}
        <span className="ml-auto text-[11px] text-faint">
          {day ? "Periods published by that day. Revisions made before AUREX first loaded a figure are included."
            : "Latest published values."} Changes in percentage points against the previous period and a year earlier.
        </span>
      </div>
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data ? <Skeleton rows={12} /> : (
        <div className="grid grid-cols-1 gap-2 2xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Panel title="Economies"
                 footer={
                   <div className="flex flex-col gap-1">
                     {data.sources.map((s) => <ProvenanceLine key={s.dataset} provenance={s} asOf={data.as_of} />)}
                   </div>
                 }>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] border-collapse text-[12px]">
                <thead className="text-[10.5px] tracking-wide text-faint uppercase">
                  <tr className="border-b border-line">
                    <th rowSpan={2} className="py-1 pl-3 text-left align-bottom font-normal">Economy</th>
                    {data.indicators.map((item) => {
                      const active = sort?.key === item.key;
                      return (
                        <th key={item.key} colSpan={4} className="border-l border-line py-1 text-center font-normal"
                            aria-sort={active ? (sort.descending ? "descending" : "ascending") : "none"}>
                          <button type="button" onClick={() => cycle(item.key)} title={item.definition}
                                  className={cx("inline-flex items-center gap-1 uppercase hover:text-fg", active && "text-gold")}>
                            {item.name}
                            {active && (sort.descending ? <ArrowDown size={11} /> : <ArrowUp size={11} />)}
                          </button>
                        </th>
                      );
                    })}
                  </tr>
                  <tr className="border-b border-line">
                    {data.indicators.map((item) => ["Latest", item.frequency === "Q" ? "1Q" : "1M", "1Y", "Period"].map((h, i) => (
                      <th key={`${item.key}-${h}`}
                          className={cx("py-1 pr-2 text-right font-normal", i === 0 && "border-l border-line")}>{h}</th>
                    )))}
                  </tr>
                </thead>
                <tbody>
                  {sortAreas(data.areas, sort).map((area) => {
                    const slot = slots.indexOf(area.key);
                    return (
                      <tr key={area.key} className="border-b border-line hover:bg-raised">
                        <td className="py-1 pl-3 whitespace-nowrap">
                          <label className={cx("flex items-center gap-2", slot < 0 && full ? "text-faint" : "cursor-pointer text-fg")}
                                 title={slot < 0 && full ? `The chart holds ${SLOT_COLORS.length} economies` : "Show in the comparison"}>
                            <input type="checkbox" checked={slot >= 0} disabled={slot < 0 && full}
                                   onChange={() => setSlots(toggleSlot(slots, area.key))}
                                   style={{ accentColor: slot >= 0 ? SLOT_COLORS[slot] : undefined }} />
                            {area.name}
                          </label>
                        </td>
                        {data.indicators.map((item) => {
                          const value = area.values[item.key];
                          return <Cells key={item.key} value={value} frequency={item.frequency}
                                        shade={value ? columnScale(data.areas, item.key)(value.value) : 0} />;
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>
          <Comparison indicators={data.indicators} slots={slots} day={day} />
        </div>
      )}
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. * marks a value its source calls provisional, estimated or of low
        reliability. Stronger blue is higher within a column, not better or worse.
      </p>
    </div>
  );
}
