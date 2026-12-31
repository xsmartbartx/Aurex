"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useState } from "react";
import { LineChart } from "@/components/chart";
import { CrossAlerts } from "@/components/cross-alerts";
import { ProvenanceLine } from "@/components/provenance";
import { Button, cx, Empty, ErrorNote, Input, Panel, Segmented, Skeleton, Stat } from "@/components/ui";
import { fmtCompact, fmtDate, fmtNumber, tone } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import { type Sort, sortRows } from "@/lib/macro";
import { fmtContracts, HIGH, type Holder, LOW, positionLine, stretched } from "@/lib/positioning";
import type { Market, PositionHistory, Positioning } from "@/lib/types";

const COLUMNS = [
  { key: "net", name: "Net", title: "Long minus short contracts of large speculators" },
  { key: "share", name: "% of OI", title: "Net position in percent of open interest, all contracts held" },
  { key: "change_week", name: "1W", title: "Change of the net position against a week earlier, in contracts" },
  { key: "level", name: "3-year range", title: "0 is the lowest share of open interest in three years, 100 the highest" },
] as const;
const HOLDERS: { key: Holder; name: string; color: string; title: string }[] = [
  { key: "speculators", name: "Large speculators", color: "#f0b44c", title: "Non-commercial traders: funds and others who do not hedge a business" },
  { key: "hedgers", name: "Hedgers", color: "#5fa8ff", title: "Commercial traders: producers, dealers and others who hedge a business" },
  { key: "small", name: "Small traders", color: "#b78cff", title: "Positions below the CFTC's reporting level" },
];
const YEARS = [{ value: "1", label: "1Y" }, { value: "3", label: "3Y" }, { value: "10", label: "10Y" }, { value: "30", label: "Max" }] as const;
const UNITS = [{ value: "contracts", label: "Contracts" }, { value: "share", label: "% of OI" }] as const;
const FORMAT = { contracts: (v: number) => fmtCompact(v), share: (v: number) => `${v.toFixed(1)}%` };
const levelText = (level: number) => (level >= HIGH ? "near its high" : level <= LOW ? "near its low" : "");

/** Where a position stands between its lowest and highest share of open interest in three years. */
function Range({ market }: { market: Market }) {
  if (market.level === null || market.level === undefined) {
    return <span className="text-[11px] text-faint" title="Less than a year of reports">no range yet</span>;
  }
  const edge = levelText(market.level);
  return (
    <span className="flex items-center justify-end gap-2"
          title={`${market.share!.toFixed(1)}% of open interest, between ${market.range_low!.toFixed(1)}% and ${market.range_high!.toFixed(1)}% since ${fmtDate(market.range_since)}${edge && `: ${edge}`}`}>
      <span className="relative hidden h-1 w-20 rounded-full bg-line-strong sm:block" aria-hidden="true">
        <span className={cx("absolute top-1/2 h-2.5 w-1 -translate-x-1/2 -translate-y-1/2 rounded-full", edge ? "bg-gold" : "bg-dim")}
              style={{ left: `${market.level}%` }} />
      </span>
      <span className={cx("num w-7 text-right", edge ? "text-gold" : "text-fg")}>{market.level.toFixed(0)}</span>
    </span>
  );
}

function Row({ market, chosen, onChoose }: { market: Market; chosen: boolean; onChoose: () => void }) {
  return (
    <tr className={cx("border-b border-line hover:bg-raised", chosen && "bg-hover")}>
      <td className="max-w-44 py-1 pl-3">
        <button type="button" onClick={onChoose} aria-pressed={chosen} title={`${market.name}, ${market.size} a contract`}
                className={cx("block w-full truncate text-left", chosen ? "text-gold" : "text-fg")}>
          {market.name}{market.suspect && <span className="text-warn"> (suspect)</span>}
        </button>
      </td>
      {market.available ? (
        <>
          <td className={cx("num py-1 pr-2 text-right whitespace-nowrap", tone(market.net))}>{fmtContracts(market.net)}</td>
          <td className="num py-1 pr-2 text-right whitespace-nowrap text-fg">{market.share === null ? "—" : `${fmtNumber(market.share, 1)}%`}</td>
          <td className="num hidden py-1 pr-2 text-right whitespace-nowrap text-dim sm:table-cell">{fmtContracts(market.change_week)}</td>
          <td className="py-1 pr-3 text-right whitespace-nowrap"><Range market={market} /></td>
        </>
      ) : <td colSpan={4} className="py-1 pr-3 text-right text-[11px] text-faint">no report by this day</td>}
    </tr>
  );
}

function Markets({ data, chosen, onChoose }: { data: Positioning; chosen: string; onChoose: (key: string) => void }) {
  const [sort, setSort] = useState<Sort>(null);
  const sortable = useMemo(() => data.markets.map((market) => ({
    market,
    values: Object.fromEntries(COLUMNS.map(({ key }) => {
      const value = market[key];
      return [key, value === null || value === undefined ? null : { value }];
    })),
  })), [data.markets]);
  const cycle = (key: string) =>
    setSort(sort?.key !== key ? { key, descending: true } : sort.descending ? { key, descending: false } : null);
  const row = (market: Market) => (
    <Row key={market.key} market={market} chosen={chosen === market.key} onChoose={() => onChoose(market.key)} />
  );
  return (
    <table className="w-full border-collapse text-[12px]">
      <thead className="text-[10.5px] tracking-wide text-faint uppercase">
        <tr className="border-b border-line">
          <th className="py-1.5 pl-3 text-left font-normal">Futures</th>
          {COLUMNS.map((column) => {
            const active = sort?.key === column.key;
            return (
              <th key={column.key} aria-sort={active ? (sort.descending ? "descending" : "ascending") : "none"}
                  className={cx("py-1.5 text-right font-normal whitespace-nowrap", column.key === "level" ? "pr-3" : "pr-2",
                                column.key === "change_week" && "hidden sm:table-cell")}>
                <button type="button" onClick={() => cycle(column.key)} title={column.title}
                        className={cx("inline-flex items-center gap-1 uppercase hover:text-fg", active && "text-gold")}>
                  {column.name}{active && (sort.descending ? <ArrowDown size={11} /> : <ArrowUp size={11} />)}
                </button>
              </th>
            );
          })}
        </tr>
      </thead>
      {sort ? <tbody>{sortRows(sortable, sort).map(({ market }) => row(market))}</tbody> : data.groups.map((group) => (
        <tbody key={group.key}>
          <tr className="border-b border-line bg-ink">
            <th colSpan={5} scope="rowgroup" className="py-1 pl-3 text-left text-[10.5px] font-normal tracking-wide text-faint uppercase">
              {group.name}
            </th>
          </tr>
          {data.markets.filter((m) => m.group === group.key).map(row)}
        </tbody>
      ))}
    </table>
  );
}

function Detail({ market, day }: { market: Market; day: string }) {
  const [years, setYears] = useStored<(typeof YEARS)[number]["value"]>("positioning-years", "3");
  const [unit, setUnit] = useStored<(typeof UNITS)[number]["value"]>("positioning-unit", "contracts");
  const { data, error, reload, previous } = useApi<PositionHistory>(
    `/markets/positioning/${market.key}`, { years, ...(day ? { date: day } : {}) },
  );
  const shown = data ?? (previous?.key === market.key ? previous : undefined);
  const lines = useMemo(() => HOLDERS.map((holder) => ({
    name: "", color: holder.color, points: positionLine(shown?.points ?? [], holder.key, unit),
  })), [shown, unit]);
  return (
    <Panel title={`${market.name} futures`} className="min-h-[30rem]" bodyClassName="flex flex-col">
      {market.available && (
        <div className="grid grid-cols-2 gap-x-6 gap-y-2 px-3 pt-2 sm:grid-cols-4">
          <Stat label="Net, large speculators" value={fmtContracts(market.net)} className={tone(market.net)} />
          <Stat label="Long / short" value={`${fmtNumber(market.long, 0)} / ${fmtNumber(market.short, 0)}`} />
          <Stat label="Change 1W / 4W" value={`${fmtContracts(market.change_week)} / ${fmtContracts(market.change_month)}`} />
          <Stat label="Open interest" value={fmtNumber(market.open_interest, 0)} title={`Contracts of ${market.size}`} />
        </div>
      )}
      {market.suspect && (
        <p className="px-3 pt-2 text-[11px] text-warn">
          The two sides of this report do not add up to its open interest, so it is marked suspect. The position of small
          traders is left out.
        </p>
      )}
      <div className="px-3 pt-2">
        <CrossAlerts symbol={market.symbol}
                     below={{ label: "Alert when it turns short", note: `Large speculators turned net short in ${market.name} futures.` }}
                     above={{ label: "Alert when it turns long", note: `Large speculators turned net long in ${market.name} futures.` }} />
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 pt-2 text-[11px]">
        <Segmented label="Period" value={years} options={YEARS} onChange={setYears} />
        <Segmented label="Unit" value={unit} options={UNITS} onChange={setUnit} />
        {HOLDERS.map((holder) => (
          <span key={holder.key} className="flex items-center gap-1.5 text-dim" title={holder.title}>
            <span className="inline-block h-0.5 w-4" style={{ background: holder.color }} />{holder.name}
          </span>
        ))}
      </div>
      <div className="h-80 px-1 py-1" role="img" aria-label={`Net positions of large speculators, hedgers and small traders in ${market.name} futures`}>
        {error ? <ErrorNote error={error} onRetry={reload} /> : !shown ? <Skeleton rows={8} /> : shown.points.length
          ? <LineChart series={lines} format={FORMAT[unit]} /> : <Empty title="No reports in this period" />}
      </div>
    </Panel>
  );
}

function Stretched({ markets, onChoose }: { markets: Market[]; onChoose: (key: string) => void }) {
  const { high, low } = stretched(markets);
  if (!high.length && !low.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-1 px-1 text-[11.5px]">
      {([["Near a three-year high", high], ["Near a three-year low", low]] as const).map(([label, found]) => found.length > 0 && (
        <span key={label} className="flex flex-wrap items-center gap-1.5 text-faint">
          {label}:
          {found.map((m) => (
            <button key={m.key} type="button" onClick={() => onChoose(m.key)} className="text-gold hover:underline">{m.name}</button>
          ))}
        </span>
      ))}
    </div>
  );
}

export default function PositioningPage() {
  const [day, setDay] = useState("");
  const [picked, setPicked] = useStored<string>("positioning-market", "EUR");
  const { data, error, reload } = useApi<Positioning>("/markets/positioning", day ? { date: day } : undefined);
  const today = new Date().toISOString().slice(0, 10);
  const market = data?.markets.find((m) => m.key === picked) ?? data?.markets[0];
  const latest = data?.markets.filter((m) => m.available).sort((a, b) => b.date!.localeCompare(a.date!))[0];
  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Positioning</h1>
        <label className="flex items-center gap-2 text-[11.5px] whitespace-nowrap text-dim">
          Published by
          <Input type="date" value={day || data?.date || ""} max={today} min="2001-01-08" className="w-40"
                 onChange={(e) => setDay(e.target.value === today ? "" : e.target.value)} aria-label="Published by" />
        </label>
        {day && <Button size="sm" onClick={() => setDay("")}>Latest</Button>}
        <span className="ml-auto text-[11px] text-faint">
          {latest ? <>Positions at the close of <span className="text-dim">{fmtDate(latest.date)}</span>, published {fmtDate(latest.published)}. </> : null}
          Who is long and who is short in 32 futures markets.
        </span>
      </div>
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data || !market ? <Skeleton rows={12} /> : !latest ? (
        <Panel><Empty title="No reports loaded for this day">Check the Commitments of Traders dataset in DataLab.</Empty></Panel>
      ) : (
        <>
          <Stretched markets={data.markets} onChoose={setPicked} />
          <div className="grid grid-cols-1 items-start gap-2 xl:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
            <Panel title="Large speculators" className="order-2 xl:order-1"
                   footer={data.sources.map((s) => <ProvenanceLine key={s.dataset} provenance={s} asOf={data.as_of} />)}>
              <Markets data={data} chosen={market.key} onChoose={setPicked} />
            </Panel>
            <div className="order-1 xl:sticky xl:top-0 xl:order-2"><Detail market={market} day={day} /></div>
          </div>
        </>
      )}
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. Futures only, without options. Large speculators are the CFTC&apos;s
        non-commercial traders and hedgers its commercial traders; the CFTC assigns each trader to a group. Net positions,
        shares and ranges are AUREX calculations (engine {data?.engine_version ?? "—"}).
      </p>
    </div>
  );
}
