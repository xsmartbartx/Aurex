"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { LineChart } from "@/components/chart";
import { ProvenanceLine } from "@/components/provenance";
import { Badge, Button, cx, Empty, ErrorNote, Input, Panel, Segmented, Skeleton, Tabs } from "@/components/ui";
import { changeSuffix, comparable, defaultCompanies, visibleCompanies } from "@/lib/companies";
import { fmtDate, fmtFigure, fmtSigned } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import { columnScale, fmtPeriod, SLOT_COLORS, type Slots, type Sort, sortRows, toggleSlot } from "@/lib/macro";
import type { CompanyComparison, CompanyFigure, CompanyHistory, CompanyMetric, CompanyRow } from "@/lib/types";

const YEARS = [5, 10, 15] as const;
const BASES = [{ value: "latest", label: "Last 12 months" }, { value: "annual", label: "Fiscal year" }] as const;
const asPercent = (value: number) => fmtFigure(value, "percent");
const asRatio = (value: number) => fmtFigure(value, "ratio");
const asAmount = (value: number) => fmtFigure(value, "USD");
const label = (company: { ticker: string | null; name: string }) => company.ticker ?? company.name;

function Figure({ figure, shade }: { figure: CompanyFigure | null | undefined; shade: number }) {
  if (!figure) {
    return (
      <>
        <td className="border-l border-line py-1 pr-2 text-right text-faint"
            title="Not reported, or a part of it is missing for this period">—</td>
        <td />
      </>
    );
  }
  return (
    <>
      <td className="num border-l border-line py-1 pr-2 text-right whitespace-nowrap text-fg" title={figure.definition}
          style={{ background: `rgb(95 168 255 / ${(shade * 0.28).toFixed(3)})` }}>
        {fmtFigure(figure.value, figure.unit)}
      </td>
      <td className="num py-1 pr-2 text-right text-[11px] whitespace-nowrap text-dim">
        {figure.change === null ? "" : `${fmtSigned(figure.change, figure.unit === "ratio" ? 2 : 1)}${changeSuffix(figure.unit)}`}
      </td>
    </>
  );
}

function History({ metrics, companies, slots, day }: {
  metrics: CompanyMetric[]; companies: CompanyRow[]; slots: Slots; day: string;
}) {
  const [metric, setMetric] = useStored<string>("company-metric", "revenue");
  const [years, setYears] = useStored<number>("company-years", 10);
  const known = new Set(companies.map((c) => c.id));
  const chosen = slots.filter((s): s is string => s !== null && known.has(s));
  const current = metrics.find((m) => m.key === metric) ?? metrics[0];
  const history = useApi<CompanyHistory>(
    chosen.length ? `/intelligence/companies/compare/${current.key}` : null,
    { company: chosen, years, ...(day ? { date: day } : {}) },
  );
  const data = history.data;
  const lines = useMemo(
    () => (data?.series ?? []).map((s) => ({ name: label(s), points: s.points, color: SLOT_COLORS[slots.indexOf(s.id)] })),
    [data, slots],
  );
  const unit = data?.series[0]?.unit;
  return (
    <Panel title="By fiscal year" bodyClassName="flex flex-col" className="min-h-96"
           actions={
             <div className="flex gap-1">
               {YEARS.map((y) => (
                 <Button key={y} size="sm" aria-pressed={years === y} className={cx(years === y && "text-gold")}
                         onClick={() => setYears(y)}>{y}Y</Button>
               ))}
             </div>
           }>
      <Tabs value={current.key} onChange={setMetric} options={metrics.map((m) => ({ value: m.key, label: m.name }))} />
      <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 pt-2 text-[11px] text-dim">
        {data?.series.map((s) => (
          <span key={s.id} className="flex items-center gap-1.5">
            <span className="inline-block h-0.5 w-4" style={{ background: SLOT_COLORS[slots.indexOf(s.id)] }} />{label(s)}
          </span>
        ))}
        {!!data?.missing.length && (
          <span className="text-faint">Not reported: {data.missing.map((m) => m.name).join(", ")}</span>
        )}
      </div>
      <div className="min-h-72 flex-1 px-1 pb-1">
        {!chosen.length ? <Empty title="Choose a company in the table" />
          : history.error ? <ErrorNote error={history.error} onRetry={history.reload} />
          : !data ? <Skeleton rows={8} />
          : lines.length ? <LineChart series={lines} format={unit === "percent" ? asPercent : unit === "ratio" ? asRatio : asAmount} />
          : <Empty title="Not reported by these companies" />}
      </div>
      <p className="border-t border-line px-3 py-1.5 text-[11px] text-faint">
        {current.definition} Each point is a fiscal year, placed at its last day.
      </p>
    </Panel>
  );
}

export default function CompaniesPage() {
  const [day, setDay] = useState("");
  const [basis, setBasis] = useStored<"latest" | "annual">("company-basis", "latest");
  const [group, setGroup] = useStored<string>("company-group", "growth");
  const [demonstration, setDemonstration] = useStored<boolean>("company-demo", false);
  const [stored, setSlots] = useStored<Slots | null>("company-slots", null);
  const [initial, setInitial] = useState<Slots | null>(null);
  const [sort, setSort] = useState<Sort>(null);
  const { data, error, reload } = useApi<CompanyComparison>("/intelligence/companies/compare",
    { basis, ...(day ? { date: day } : {}) });
  const today = new Date().toISOString().slice(0, 10);

  const rows = useMemo(() => visibleCompanies(data?.companies ?? [], demonstration), [data, demonstration]);
  const compared = useMemo(() => comparable(rows), [rows]);
  // Chosen once, so that another day or period does not swap the companies and their colors.
  if (!initial && rows.length) setInitial(defaultCompanies(rows));
  const slots = useMemo<Slots>(() => stored ?? initial ?? [], [stored, initial]);
  const byId = new Map(rows.map((row) => [row.id, row]));
  const metrics = (data?.metrics ?? []).filter((m) => m.group === group);
  const full = slots.filter((s) => s && byId.has(s)).length >= SLOT_COLORS.length;
  const hasDemo = data?.companies.some((c) => c.demonstration) && data.companies.some((c) => !c.demonstration);

  function cycle(key: string) {
    setSort(sort?.key !== key ? { key, descending: true } : sort.descending ? { key, descending: false } : null);
  }
  // A company that is no longer listed must not keep a slot nobody can free.
  const toggle = (id: string) => setSlots(toggleSlot(slots.map((s) => (s && byId.has(s) ? s : null)), id));

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Companies</h1>
        <Segmented label="Period" value={basis} options={BASES} onChange={setBasis} />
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
        <span className="ml-auto text-[11px] text-faint">
          {day ? "Figures as filed by that day, without later restatements." : "Figures from the latest filings."}{" "}
          {basis === "latest" ? "The last fiscal year, plus the quarters since, less the same quarters a year earlier."
            : "The last complete fiscal year; its end differs between companies."}
        </span>
      </div>
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data ? <Skeleton rows={12} /> : rows.length === 0 ? (
        <Empty title={day ? "No figures had been filed by that day" : "No company figures are loaded"}>
          Track a company by its SEC number in <Link href="/app/intelligence?tab=companies" className="underline">Intelligence</Link>.
        </Empty>
      ) : (
        <div className="grid grid-cols-1 gap-2 2xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Panel title="Comparison"
                 footer={
                   <div className="flex flex-col gap-1">
                     {data.sources.filter((s) => s.license_class !== "demonstration" || rows.some((r) => r.demonstration))
                       .map((s) => <ProvenanceLine key={s.dataset} provenance={s} asOf={day || null} />)}
                   </div>
                 }>
            <Tabs value={group} onChange={setGroup} options={data.groups.map((g) => ({ value: g.key, label: g.name }))} />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] border-collapse text-[12px]">
                <thead className="text-[10.5px] tracking-wide text-faint uppercase">
                  <tr className="border-b border-line">
                    <th className="py-1.5 pl-3 text-left font-normal">Company</th>
                    <th className="py-1.5 pr-2 text-right font-normal">{basis === "latest" ? "12 months to" : "Year to"}</th>
                    {metrics.map((metric) => {
                      const active = sort?.key === metric.key;
                      return (
                        <th key={metric.key} colSpan={2} className="border-l border-line py-1.5 pr-2 text-right font-normal"
                            aria-sort={active ? (sort.descending ? "descending" : "ascending") : "none"}>
                          <button type="button" onClick={() => cycle(metric.key)} title={metric.definition}
                                  className={cx("inline-flex items-center gap-1 uppercase hover:text-fg", active && "text-gold")}>
                            {metric.name}
                            {active && (sort.descending ? <ArrowDown size={11} /> : <ArrowUp size={11} />)}
                          </button>
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody>
                  {sortRows(compared, sort).map((row) => {
                    const slot = slots.indexOf(row.id);
                    const blocked = slot < 0 && full;
                    return (
                      <tr key={row.id} className="border-b border-line hover:bg-raised">
                        <td className="max-w-52 py-1 pl-3">
                          <div className="flex items-center gap-2">
                            <input type="checkbox" checked={slot >= 0} disabled={blocked} onChange={() => toggle(row.id)}
                                   aria-label={`Show ${row.name} in the chart`}
                                   title={blocked ? `The chart holds ${SLOT_COLORS.length} companies` : "Show in the chart"}
                                   style={{ accentColor: slot >= 0 ? SLOT_COLORS[slot] : undefined }} />
                            <Link href={`/app/intelligence?tab=companies&company=${row.id}`} className="min-w-0 truncate hover:underline"
                                  title={`${row.name}${row.industry ? ` · ${row.industry}` : ""}. Open every reported figure with its filing`}>
                              <span className="num font-medium text-fg">{label(row)}</span>
                              {row.ticker && <span className="ml-1.5 text-faint">{row.name}</span>}
                            </Link>
                            {row.demonstration && <Badge tone="demo">Demo</Badge>}
                          </div>
                        </td>
                        <td className="py-1 pr-2 text-right text-[11px] whitespace-nowrap text-faint"
                            title={`Period ends ${fmtDate(row.period_end)}, filed ${fmtDate(row.filed_at)}`}>
                          {fmtPeriod(row.period_end, "M")}
                        </td>
                        {metrics.map((metric) => {
                          const value = row.values[metric.key];
                          return <Figure key={metric.key} figure={byId.get(row.id)?.values[metric.key]}
                                         shade={value ? columnScale(compared, metric.key)(value.value) : 0} />;
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>
          {metrics.length > 0 && <History metrics={metrics} companies={rows} slots={slots} day={day} />}
        </div>
      )}
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. The small figure is the change against the year before: in points for a
        percentage, as growth for an amount. Stronger blue is higher within a column, not better or worse. A dash is a gap in
        the filings, never an estimate.
      </p>
    </div>
  );
}
