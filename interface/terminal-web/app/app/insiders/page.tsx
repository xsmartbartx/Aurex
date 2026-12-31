"use client";

import { ArrowDown, ArrowUp, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { InsiderAlerts } from "@/components/insider-alerts";
import { MonthlyTrades } from "@/components/insider-chart";
import { ProvenanceLine } from "@/components/provenance";
import { Badge, Button, cx, Empty, ErrorNote, Input, Panel, Segmented, Skeleton } from "@/components/ui";
import { fmtDate, fmtFigure, fmtNumber } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import { isMarketTrade, tradeNotes } from "@/lib/insiders";
import { type Sort, sortRows } from "@/lib/macro";
import type { InsiderDetail, InsiderOverview, InsiderRow, InsiderSide, InsiderTrade } from "@/lib/types";

const PERIODS = [
  { value: "30", label: "1M" }, { value: "90", label: "3M" }, { value: "180", label: "6M" }, { value: "365", label: "1Y" },
] as const;
type Period = (typeof PERIODS)[number]["value"];
const COLUMNS = [
  { key: "purchases", name: "Purchases", title: "Bought in the open market or privately (code P)" },
  { key: "sales", name: "Sales", title: "Sold in the open market or privately (code S)" },
  { key: "net", name: "Net", title: "Purchases less sales" },
] as const;
const label = (company: { ticker: string | null; name: string }) => company.ticker ?? company.name;
const people = (side: InsiderSide) => `${side.people} ${side.people === 1 ? "person" : "people"}`;

function sideTitle(side: InsiderSide): string {
  if (!side.trades) return "None reported in this period";
  const unpriced = side.unpriced ? `. ${side.unpriced} without a stated price, so there is no total` : "";
  return `${side.trades} ${side.trades === 1 ? "trade" : "trades"} by ${people(side)}${unpriced}`;
}

const NONE = <span className="text-faint">0</span>;
const UNREAD = <span className="text-faint" title="No filings from this period are loaded">—</span>;

function Side({ side, unread }: { side: InsiderSide; unread: boolean }) {
  return (
    <>
      <td className="num border-l border-line py-1 pr-2 text-right whitespace-nowrap text-fg" title={sideTitle(side)}>
        {unread ? UNREAD : side.trades ? fmtFigure(side.value) : NONE}
      </td>
      <td className="py-1 pr-2 text-right text-[11px] whitespace-nowrap text-dim">{side.trades ? people(side) : ""}</td>
    </>
  );
}

function Companies({ rows, day, chosen, onChoose }: {
  rows: InsiderRow[]; day: string; chosen: string | null; onChoose: (id: string) => void;
}) {
  const [sort, setSort] = useState<Sort>({ key: "sales", descending: true });
  const sortable = useMemo(() => rows.map((row) => {
    const value = (v: number | null) => (v === null ? null : { value: v });
    return { row, values: { purchases: value(row.purchases.value), sales: value(row.sales.value), net: value(row.net_value) } };
  }), [rows]);
  const cycle = (key: string) =>
    setSort(sort?.key !== key ? { key, descending: true } : sort.descending ? { key, descending: false } : null);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[12px] sm:min-w-[640px]">
        <thead className="text-[10.5px] tracking-wide text-faint uppercase">
          <tr className="border-b border-line">
            <th className="py-1.5 pl-3 text-left font-normal">Company</th>
            {COLUMNS.map((column) => {
              const active = sort?.key === column.key;
              return (
                <th key={column.key} colSpan={column.key === "net" ? 1 : 2}
                    className="border-l border-line py-1.5 pr-2 text-right font-normal"
                    aria-sort={active ? (sort.descending ? "descending" : "ascending") : "none"}>
                  <button type="button" onClick={() => cycle(column.key)} title={column.title}
                          className={cx("inline-flex items-center gap-1 uppercase hover:text-fg", active && "text-gold")}>
                    {column.name}{active && (sort.descending ? <ArrowDown size={11} /> : <ArrowUp size={11} />)}
                  </button>
                </th>
              );
            })}
            <th className="border-l border-line py-1.5 pr-2 text-right font-normal"
                title="Share of the sales made under a Rule 10b5-1 plan, set up in advance">Under a plan</th>
            <th className="py-1.5 pr-3 text-right font-normal">Last filed</th>
          </tr>
        </thead>
        <tbody>
          {sortRows(sortable, sort).map(({ row }) => {
            const unread = row.covered_since === null || row.covered_since > day;
            return (
            <tr key={row.id} className={cx("border-b border-line hover:bg-raised", chosen === row.id && "bg-hover")}>
              <td className="max-w-56 py-1 pl-3">
                <button type="button" onClick={() => onChoose(row.id)} aria-pressed={chosen === row.id}
                        className="flex w-full min-w-0 items-center gap-2 text-left" title={row.name}>
                  <span className={cx("num font-medium", chosen === row.id ? "text-gold" : "text-fg")}>{label(row)}</span>
                  {row.ticker && <span className="hidden truncate text-faint sm:inline">{row.name}</span>}
                  {row.demonstration && <Badge tone="demo">Demo</Badge>}
                  {!row.covered && (
                    <span className="shrink-0 text-[10.5px] whitespace-nowrap text-warn"
                          title="Filings before this day are not loaded, so the period is only partly covered">
                      from {fmtDate(row.covered_since)}
                    </span>
                  )}
                </button>
              </td>
              <Side side={row.purchases} unread={unread} />
              <Side side={row.sales} unread={unread} />
              <td className="num border-l border-line py-1 pr-2 text-right whitespace-nowrap text-fg">
                {unread ? UNREAD : row.purchases.trades + row.sales.trades ? fmtFigure(row.net_value) : NONE}
              </td>
              <td className="num border-l border-line py-1 pr-2 text-right text-dim">
                {row.sales.trades ? fmtFigure(row.sales.planned_share, "percent") : ""}
              </td>
              <td className="num py-1 pr-3 text-right text-[11px] whitespace-nowrap text-faint">{fmtDate(row.last_filed)}</td>
            </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function People({ detail }: { detail: InsiderDetail }) {
  if (!detail.people.length) return null;
  return (
    <div className="overflow-x-auto border-t border-line">
      <table className="w-full border-collapse text-[12px]">
        <thead className="text-[10.5px] tracking-wide text-faint uppercase">
          <tr className="border-b border-line">
            <th className="py-1.5 pl-3 text-left font-normal">Insider</th>
            <th className="py-1.5 pr-2 text-right font-normal">Purchases</th>
            <th className="py-1.5 pr-2 text-right font-normal">Sales</th>
            <th className="py-1.5 pr-3 text-right font-normal">Last trade</th>
          </tr>
        </thead>
        <tbody>
          {detail.people.map((person) => (
            <tr key={person.owner_key} className="border-b border-line/60">
              <td className="w-full max-w-0 truncate py-1 pr-2 pl-3" title={`${person.name}, ${person.role}`}>
                <span className="text-fg">{person.name}</span> <span className="text-faint">{person.role}</span>
              </td>
              {[person.purchases, person.sales].map((side, index) => (
                <td key={index} className="num py-1 pr-2 text-right text-fg" title={sideTitle(side)}>
                  {side.trades ? fmtFigure(side.value) : ""}
                </td>
              ))}
              <td className="num py-1 pr-3 text-right text-[11px] whitespace-nowrap text-faint">{fmtDate(person.last_trade)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Trades({ trades, withCompany }: { trades: InsiderTrade[]; withCompany: boolean }) {
  return (
    <div className="max-h-[36rem] overflow-auto">
      <table className="w-full min-w-[980px] border-collapse text-[12px]">
        <thead className="sticky top-0 bg-panel text-[10.5px] tracking-wide text-faint uppercase">
          <tr className="border-b border-line">
            <th className="py-1.5 pl-3 text-left font-normal">Traded</th>
            <th className="py-1.5 pr-2 text-left font-normal">Filed</th>
            {withCompany && <th className="py-1.5 pr-2 text-left font-normal">Company</th>}
            <th className="py-1.5 pr-2 text-left font-normal">Insider</th>
            <th className="py-1.5 pr-2 text-left font-normal">Type</th>
            <th className="py-1.5 pr-2 text-right font-normal">Value</th>
            <th className="py-1.5 pr-2 text-right font-normal">Shares</th>
            <th className="py-1.5 pr-2 text-right font-normal">Price</th>
            <th className="py-1.5 pr-2 text-right font-normal" title="Shares of this class held after the trade, in the same form of ownership">Held after</th>
            <th className="py-1.5 pr-3 text-right font-normal">Form</th>
          </tr>
        </thead>
        <tbody>
          {trades.map((trade, index) => (
            <tr key={`${trade.accession}-${index}`} className="border-b border-line/60 hover:bg-raised">
              <td className="num py-1 pl-3 whitespace-nowrap text-fg">{fmtDate(trade.traded_on)}</td>
              <td className="num py-1 pr-2 whitespace-nowrap text-faint">{fmtDate(trade.filed_on)}</td>
              {withCompany && (
                <td className="py-1 pr-2 whitespace-nowrap">
                  <span className="num text-fg" title={trade.company?.name}>{trade.company && label(trade.company)}</span>
                </td>
              )}
              <td className="max-w-72 truncate py-1 pr-2" title={`${trade.owner_name}, ${trade.role}`}>
                <span className="text-fg">{trade.owner_name}</span>{" "}
                <span className="text-faint">{trade.role}{trade.joint_owners > 0 && ` · with ${trade.joint_owners} more`}</span>
              </td>
              <td className="py-1 pr-2 whitespace-nowrap">
                <span className="inline-flex items-center gap-1.5">
                  <span className={isMarketTrade(trade) ? "text-fg" : "text-dim"} title={trade.security}>{trade.kind}</span>
                  {tradeNotes(trade).map((note) => <Badge key={note.label} title={note.title}>{note.label}</Badge>)}
                </span>
              </td>
              <td className="num py-1 pr-2 text-right text-fg">{fmtFigure(trade.value)}</td>
              <td className="num py-1 pr-2 text-right text-fg"
                  title={trade.lines > 1 ? `Filled in ${trade.lines} parts` : undefined}>
                {trade.acquired ? "+" : "−"}{fmtNumber(trade.shares, 0)}
              </td>
              <td className="num py-1 pr-2 text-right text-dim" title={trade.lines > 1 ? "Average of the parts" : undefined}>
                {fmtNumber(trade.price, 2)}
              </td>
              <td className="num py-1 pr-2 text-right text-dim" title={trade.direct ? "Held directly" : "Held indirectly, for example through a trust"}>
                {fmtNumber(trade.shares_after, 0)}{trade.direct ? "" : " (ind.)"}
              </td>
              <td className="py-1 pr-3 text-right">
                {trade.url ? (
                  <a href={trade.url} target="_blank" rel="noreferrer" className="num inline-flex items-center gap-1 text-dim hover:text-fg"
                     aria-label={`Form ${trade.form} of ${trade.owner_name}, filed ${fmtDate(trade.filed_on)}`}>
                    {trade.form}<ExternalLink size={11} />
                  </a>
                ) : <span className="num text-faint">{trade.form}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Insiders() {
  const router = useRouter();
  const linked = useSearchParams().get("company"); // a notification leads here with the company it is about
  const [day, setDay] = useState("");
  const [period, setPeriod] = useStored<Period>("insider-period", "180");
  const [demonstration, setDemonstration] = useStored<boolean>("insider-demo", false);
  const [picked, setPicked] = useStored<string | null>("insider-company", null);
  const [chosenScope, setScope] = useState<"all" | "company" | null>(null);
  const scope = chosenScope ?? (linked ? "company" : "all");
  const [kinds, setKinds] = useState<"market" | "every">("market");
  const query = { days: Number(period), ...(day ? { date: day } : {}) };
  const { data, error, reload } = useApi<InsiderOverview>("/intelligence/insiders", query);
  const today = new Date().toISOString().slice(0, 10);

  const rows = useMemo(() => {
    const real = (data?.companies ?? []).filter((c) => !c.demonstration || c.id === linked);
    return demonstration || !real.length ? (data?.companies ?? []) : real;
  }, [data, demonstration, linked]);
  const hasDemo = data?.companies.some((c) => c.demonstration) && data.companies.some((c) => !c.demonstration);
  const largest = useMemo(
    () => [...rows].sort((a, b) => (b.sales.value ?? 0) + (b.purchases.value ?? 0) - (a.sales.value ?? 0) - (a.purchases.value ?? 0))[0],
    [rows]);
  const chosen = rows.find((row) => row.id === (linked ?? picked)) ?? largest ?? null;
  const choose = (id: string) => {
    setPicked(id);
    setScope("company");
    if (linked) router.replace("/app/insiders", { scroll: false });
  };
  const detail = useApi<InsiderDetail>(chosen ? `/intelligence/companies/${chosen.id}/insiders` : null, query);

  const visible = new Set(rows.map((row) => row.id));
  const all = (data?.latest ?? []).filter((trade) => trade.company && visible.has(trade.company.id));
  const own = (detail.data?.trades ?? []).filter((trade) => kinds === "every" || isMarketTrade(trade));
  const trades = scope === "all" ? all : own;
  const listed = scope === "all"
    ? { shown: all.length, total: rows.reduce((sum, row) => sum + row.purchases.trades + row.sales.trades, 0) }
    : detail.data && { shown: detail.data.trades.length, total: detail.data.trades_total };
  const nothing = (since: string | null | undefined) =>
    since && data && since <= data.date ? "No purchases or sales were reported in this period"
      : "No filings from this period are loaded";
  const summary = detail.data?.summary;
  const other = Object.entries(summary?.other ?? {});

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Insiders</h1>
        <Segmented label="Period" value={period} options={PERIODS} onChange={setPeriod} />
        <label className="flex items-center gap-2 text-[11.5px] whitespace-nowrap text-dim">
          Filed by
          <Input type="date" value={day || data?.date || ""} max={today} min="2010-01-01" className="w-40"
                 onChange={(e) => setDay(e.target.value === today ? "" : e.target.value)} aria-label="Filed by" />
        </label>
        {day && <Button size="sm" onClick={() => setDay("")}>Latest</Button>}
        {hasDemo && (
          <label className="flex cursor-pointer items-center gap-1.5 text-[11.5px] text-dim">
            <input type="checkbox" checked={demonstration} onChange={(e) => setDemonstration(e.target.checked)} />
            Demonstration companies
          </label>
        )}
        {data && <InsiderAlerts companies={rows} />}
        <span className="ml-auto text-[11px] text-faint">
          Trades by directors, officers and 10% owners in their own company.{" "}
          {day ? "Only what had been filed by that day." : "They are due within two business days."}
        </span>
      </div>
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data ? <Skeleton rows={12} /> : rows.length === 0 ? (
        <Empty title="No insider filings are loaded yet">
          They are read for every tracked company. Track one by its SEC number in{" "}
          <Link href="/app/intelligence?tab=companies" className="underline">Intelligence</Link>.
        </Empty>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-2 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <Panel title="By company"
                   footer={
                     <div className="flex flex-col gap-1">
                       {data.sources.filter((s) => s.license_class !== "demonstration" || rows.some((r) => r.demonstration))
                         .map((s) => <ProvenanceLine key={s.dataset} provenance={s} asOf={day || null} />)}
                     </div>
                   }>
              <Companies rows={rows} day={data.date} chosen={chosen?.id ?? null} onChoose={choose} />
            </Panel>
            <Panel title={chosen ? `${label(chosen)} by month` : "By month"}
                   actions={chosen && (
                     <Link href={`/app/intelligence?tab=companies&company=${chosen.id}`} className="text-[11px] text-dim underline hover:text-fg">
                       Financials
                     </Link>
                   )}>
              {detail.error ? <ErrorNote error={detail.error} onRetry={detail.reload} /> : !detail.data ? <Skeleton rows={8} />
                : detail.data.people.length === 0 ? <Empty title={nothing(detail.data.company.covered_since)} /> : (
                  <>
                    <MonthlyTrades months={detail.data.months} />
                    <People detail={detail.data} />
                  </>
                )}
              {(other.length > 0 || !!summary?.amendments) && (
                <p className="px-3 py-2 text-[11px] text-faint">
                  Not in the totals: {[...other.map(([kind, count]) => `${kind.toLowerCase()} ${count}`),
                    ...(summary?.amendments ? [`lines of amended forms ${summary.amendments}`] : [])].join(" · ")}
                </p>
              )}
            </Panel>
          </div>
          <Panel title="Trades" className="shrink-0"
                 actions={
                   <>
                     {scope === "company" && (
                       <Segmented label="Kind of transaction" value={kinds} onChange={setKinds}
                                  options={[{ value: "market", label: "Purchases and sales" }, { value: "every", label: "Everything" }]} />
                     )}
                     {chosen && (
                       <Segmented label="Companies" value={scope} onChange={setScope}
                                  options={[{ value: "all", label: "All companies" }, { value: "company", label: label(chosen) }]} />
                     )}
                   </>
                 }>
            {scope === "company" && !detail.data ? (detail.error ? <ErrorNote error={detail.error} onRetry={detail.reload} /> : <Skeleton rows={6} />)
              : trades.length ? <Trades trades={trades} withCompany={scope === "all"} />
              : <Empty title={nothing(chosen?.covered_since)} />}
            {listed && listed.total > listed.shown && (
              <p className="border-t border-line px-3 py-2 text-[11px] text-faint">
                The latest {listed.shown} of {listed.total} transactions in this period. The totals cover all of them.
              </p>
            )}
          </Panel>
        </>
      )}
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. Totals hold purchases and sales; awards, option exercises, shares withheld for
        tax and gifts are listed apart. People sell for many reasons, and a sale under a plan was arranged in advance. Names
        are as filed. Option trades themselves are not included.
      </p>
    </div>
  );
}

export default function InsidersPage() {
  return <Suspense fallback={<Skeleton rows={12} />}><Insiders /></Suspense>;
}
