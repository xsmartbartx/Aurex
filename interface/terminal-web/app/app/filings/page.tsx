"use client";

import { ArrowDown, ArrowUp, ExternalLink } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { FilingAlerts } from "@/components/filing-alerts";
import { ProvenanceLine } from "@/components/provenance";
import { Badge, Button, cx, Empty, ErrorNote, Input, Panel, Segmented, Skeleton } from "@/components/ui";
import { countOf, filingText, stakeChange, stakeText } from "@/lib/filings";
import { fmtCompact, fmtDate, fmtPoints } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import { type Sort, sortRows } from "@/lib/macro";
import type { Filing, FilingCompany, FilingDetail, FilingOverview, FilingRow, FilingTopic, Owner } from "@/lib/types";

const PERIODS = [
  { value: "30", label: "1M" }, { value: "90", label: "3M" }, { value: "365", label: "1Y" }, { value: "1095", label: "3Y" },
] as const;
type Period = (typeof PERIODS)[number]["value"];
const COLUMNS = [
  { key: "count", name: "Filings", title: "Filings in the period, about the chosen topic" },
  { key: "warnings", name: "Warning signs",
    title: "Late reports, a change of auditor, earlier statements withdrawn, impairments, cyber incidents and the like" },
  { key: "last", name: "Last results", title: "The day of the last results" },
  { key: "ago", name: "Results last year", title: "The day, last year, of the results published at this time of the year. Not a forecast" },
  { key: "filed", name: "Last filed", title: "The last filing in the period" },
] as const;
const label = (company: { ticker: string | null; name: string }) => company.ticker ?? company.name;
const day = (value: string | null) => (value === null ? null : { value: Date.parse(value) });

function Topics({ topics, rows, chosen, onChoose }: {
  topics: FilingTopic[]; rows: FilingRow[]; chosen: string | null; onChoose: (topic: string | null) => void;
}) {
  return (
    <div role="group" aria-label="Topic" className="flex flex-wrap gap-1 px-3 py-2">
      {[{ key: null, name: "All" }, ...topics].map(({ key, name }) => {
        const count = countOf(rows, key);
        return (
          <button key={name} type="button" aria-pressed={chosen === key} onClick={() => onChoose(key)}
                  className={cx("rounded border px-2 py-0.5 text-[11.5px] whitespace-nowrap",
                    chosen === key ? "border-gold/50 bg-hover text-gold" : "border-line-strong hover:text-fg",
                    chosen !== key && (count ? "text-dim" : "text-faint"))}>
            {name} <span className="num ml-0.5 text-[10.5px] text-faint">{count.toLocaleString("en-US")}</span>
          </button>
        );
      })}
    </div>
  );
}

function Companies({ rows, topic, until, chosen, onChoose }: {
  rows: FilingRow[]; topic: string | null; until: string; chosen: string | null; onChoose: (id: string) => void;
}) {
  const [sort, setSort] = useState<Sort>({ key: "filed", descending: true });
  const sortable = useMemo(() => rows.map((row) => ({
    row,
    values: {
      count: { value: countOf([row], topic) }, warnings: { value: countOf([row], "warnings") },
      last: day(row.results.last), ago: day(row.results.a_year_ago), filed: day(row.last_filed),
    },
  })), [rows, topic]);
  const cycle = (key: string) =>
    setSort(sort?.key !== key ? { key, descending: key !== "ago" } : sort.descending === (key !== "ago")
      ? { key, descending: key === "ago" } : null);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-collapse text-[12px]">
        <thead className="text-[10.5px] tracking-wide text-faint uppercase">
          <tr className="border-b border-line">
            <th className="py-1.5 pl-3 text-left font-normal">Company</th>
            {COLUMNS.map((column) => {
              const active = sort?.key === column.key;
              return (
                <th key={column.key} className="py-1.5 pr-3 text-right font-normal whitespace-nowrap"
                    aria-sort={active ? (sort.descending ? "descending" : "ascending") : "none"}>
                  <button type="button" onClick={() => cycle(column.key)} title={column.title}
                          className={cx("inline-flex items-center gap-1 uppercase hover:text-fg", active && "text-gold")}>
                    {column.name}{active && (sort.descending ? <ArrowDown size={11} /> : <ArrowUp size={11} />)}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sortRows(sortable, sort).map(({ row, values }) => {
            const unread = row.covered_since === null || row.covered_since > until;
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
                {[values.count.value, values.warnings.value].map((count, index) => (
                  <td key={index} className={cx("num py-1 pr-3 text-right", !count ? "text-faint" : index ? "text-warn" : "text-fg")}>
                    {unread ? "—" : count}
                  </td>
                ))}
                <td className="num py-1 pr-3 text-right text-[11px] whitespace-nowrap text-dim">{fmtDate(row.results.last)}</td>
                <td className="num py-1 pr-3 text-right text-[11px] whitespace-nowrap text-dim">{fmtDate(row.results.a_year_ago)}</td>
                <td className="num py-1 pr-3 text-right text-[11px] whitespace-nowrap text-faint">{fmtDate(row.last_filed)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function FormLink({ form, url, what }: { form: string; url: string | null; what: string }) {
  if (!url) return <span className="num text-faint">{form}</span>;
  return (
    <a href={url} target="_blank" rel="noreferrer" aria-label={what}
       className="num inline-flex items-center gap-1 whitespace-nowrap text-dim hover:text-fg">
      {form}<ExternalLink size={11} />
    </a>
  );
}

function Owners({ owners }: { owners: Owner[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[12px]">
        <thead className="text-[10.5px] tracking-wide text-faint uppercase">
          <tr className="border-b border-line">
            <th className="py-1.5 pl-3 text-left font-normal">Owner</th>
            <th className="py-1.5 pr-3 text-right font-normal" title="Share of the class of shares">Stake</th>
            <th className="hidden py-1.5 pr-3 text-right font-normal sm:table-cell" title="Against the report before, in points">Change</th>
            <th className="py-1.5 pr-3 text-right font-normal" title="The day the stake is stated for">Held on</th>
            <th className="py-1.5 pr-3 text-right font-normal">Form</th>
          </tr>
        </thead>
        <tbody>
          {owners.map((owner) => {
            const change = stakeChange(owner);
            return (
              <tr key={owner.accession} className="border-b border-line/60">
                <td className="w-full max-w-0 truncate py-1 pr-2 pl-3" title={`${owner.holder}, ${owner.share_class}`}>
                  <span className={owner.below ? "text-dim" : "text-fg"}>{owner.holder}</span>{" "}
                  <span className="text-faint">{owner.share_class}{owner.classes > 1 && ` · one of ${owner.classes} classes`}{owner.joint_holders > 0 && ` · with ${owner.joint_holders} more`}</span>
                </td>
                <td className={cx("num py-1 pr-3 text-right whitespace-nowrap", owner.below ? "text-dim" : "text-fg")}
                    title={owner.below ? "Below the 5% from which owners report. What it holds since is not known"
                      : owner.shares !== null ? `${fmtCompact(owner.shares)} shares` : undefined}>
                  {stakeText(owner.percent)}
                </td>
                <td className="num hidden py-1 pr-3 text-right whitespace-nowrap text-dim sm:table-cell">{change === null ? "" : fmtPoints(change)}</td>
                <td className="num py-1 pr-3 text-right text-[11px] whitespace-nowrap text-faint">{fmtDate(owner.held_on)}</td>
                <td className="py-1 pr-3 text-right">
                  <FormLink form={owner.form.replace("SCHEDULE ", "")} url={owner.url}
                            what={`Form ${owner.form} of ${owner.holder}, filed ${fmtDate(owner.filed_on)}`} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function List({ filings, topics, withCompany }: { filings: Filing[]; topics: FilingTopic[]; withCompany: boolean }) {
  const names = new Map(topics.map((topic) => [topic.key, topic.name]));
  return (
    <div className="max-h-[40rem] overflow-auto">
      <table className="w-full border-collapse text-[12px] sm:min-w-[760px]">
        <thead className="sticky top-0 bg-panel text-[10.5px] tracking-wide text-faint uppercase">
          <tr className="border-b border-line">
            <th className="py-1.5 pl-3 text-left font-normal">Filed</th>
            {withCompany && <th className="py-1.5 pr-3 text-left font-normal">Company</th>}
            <th className="py-1.5 pr-3 text-left font-normal">Reports</th>
            <th className="hidden py-1.5 pr-3 text-left font-normal md:table-cell">Topic</th>
            <th className="hidden py-1.5 pr-3 text-right font-normal sm:table-cell"
                title="The day of the event, or the last day of the period reported">About</th>
            <th className="py-1.5 pr-3 text-right font-normal">Form</th>
          </tr>
        </thead>
        <tbody>
          {filings.map((filing) => (
            <tr key={`${filing.company?.id}-${filing.accession}`} className="border-b border-line/60 align-top hover:bg-raised">
              <td className="num py-1 pr-3 pl-3 whitespace-nowrap text-faint">{fmtDate(filing.filed_on)}</td>
              {withCompany && (
                <td className="py-1 pr-3 whitespace-nowrap">
                  <span className="num text-fg" title={filing.company?.name}>{filing.company && label(filing.company)}</span>
                </td>
              )}
              <td className="w-full py-1 pr-3 text-fg">{filingText(filing)}</td>
              <td className="hidden py-1 pr-3 whitespace-nowrap md:table-cell">
                <span className="inline-flex gap-1">
                  {filing.topics.map((topic) => (
                    <Badge key={topic} tone={topic === "warnings" ? "gold" : "neutral"}>{names.get(topic) ?? topic}</Badge>
                  ))}
                </span>
              </td>
              <td className="num hidden py-1 pr-3 text-right text-[11px] whitespace-nowrap text-dim sm:table-cell">{fmtDate(filing.report_date)}</td>
              <td className="py-1 pr-3 text-right">
                <FormLink form={filing.form.replace("SCHEDULE ", "")} url={filing.url}
                          what={`Form ${filing.form}, filed ${fmtDate(filing.filed_on)}: ${filingText(filing)}`} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Filings() {
  const router = useRouter();
  const linked = useSearchParams().get("company"); // a notification leads here with the company it is about
  const [on, setOn] = useState("");
  const [period, setPeriod] = useStored<Period>("filing-period", "90");
  const [topic, setTopic] = useStored<string | null>("filing-topic", null);
  const [demonstration, setDemonstration] = useStored<boolean>("filing-demo", false);
  const [picked, setPicked] = useStored<string | null>("filing-company", null);
  const [chosenScope, setScope] = useState<"all" | "company" | null>(null);
  const scope = chosenScope ?? (linked ? "company" : "all");
  const query = { days: Number(period), ...(on ? { date: on } : {}), ...(topic ? { topic } : {}) };
  const overview = useApi<FilingOverview>("/intelligence/filings", { ...query, demonstration });
  const { error, reload } = overview;
  const data = overview.data ?? overview.previous; // a click on a topic keeps the page while the longer list loads
  const today = new Date().toISOString().slice(0, 10);

  const rows = useMemo(() => {
    const real = (data?.companies ?? []).filter((c) => !c.demonstration);
    return demonstration || !real.length ? (data?.companies ?? []) : real;
  }, [data, demonstration]);
  const hasDemo = data?.companies.some((c) => c.demonstration) && data.companies.some((c) => !c.demonstration);
  const newest = useMemo(
    () => [...rows].sort((a, b) => (b.last_filed ?? "").localeCompare(a.last_filed ?? ""))[0], [rows]);
  // A link can name a company that the list leaves out, so it is asked for by itself and never replaced by another.
  const chosenId = linked ?? (rows.find((row) => row.id === picked) ?? newest)?.id ?? null;
  const choose = (id: string) => {
    setPicked(id);
    setScope("company");
    if (linked) router.replace("/app/filings", { scroll: false });
  };
  const detail = useApi<FilingDetail>(chosenId ? `/intelligence/companies/${chosenId}/filings` : null, query);
  const chosen: FilingCompany | null = rows.find((row) => row.id === chosenId) ?? detail.data?.company ?? null;

  const visible = new Set(rows.map((row) => row.id));
  const all = (data?.filings ?? []).filter((filing) => filing.company && visible.has(filing.company.id)
    && (!topic || filing.topics.includes(topic)));
  const listed = scope === "all" ? all : (detail.data?.filings ?? []);
  const total = scope === "all" ? countOf(rows, topic) : (detail.data?.filings_total ?? 0);
  const name = data?.topics.find((t) => t.key === topic)?.name;
  const unread = scope === "company" && data && (!chosen?.covered_since || chosen.covered_since > data.date);

  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Filings</h1>
        <Segmented label="Period" value={period} options={PERIODS} onChange={setPeriod} />
        <label className="flex items-center gap-2 text-[11.5px] whitespace-nowrap text-dim">
          Filed by
          <Input type="date" value={on || data?.date || ""} max={today} min="2010-01-01" className="w-40"
                 onChange={(e) => setOn(e.target.value === today ? "" : e.target.value)} aria-label="Filed by" />
        </label>
        {on && <Button size="sm" onClick={() => setOn("")}>Latest</Button>}
        {hasDemo && (
          <label className="flex cursor-pointer items-center gap-1.5 text-[11.5px] text-dim">
            <input type="checkbox" checked={demonstration} onChange={(e) => setDemonstration(e.target.checked)} />
            Demonstration companies
          </label>
        )}
        {data && <FilingAlerts companies={rows} topics={data.topics} />}
        <span className="ml-auto text-[11px] text-faint">
          What tracked companies report to the SEC, by kind of event.{on && " Only what had been filed by that day."}
        </span>
      </div>
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data ? <Skeleton rows={12} /> : rows.length === 0 ? (
        <Empty title="No company filings are loaded yet">
          They are read for every tracked company. Track one by its SEC number in{" "}
          <Link href="/app/intelligence?tab=companies" className="underline">Intelligence</Link>.
        </Empty>
      ) : (
        <>
          <div className="shrink-0 rounded-md border border-line bg-panel">
            <Topics topics={data.topics} rows={rows} chosen={topic} onChoose={setTopic} />
          </div>
          <div className="grid shrink-0 grid-cols-1 gap-2 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <Panel title="By company"
                   footer={
                     <div className="flex flex-col gap-1">
                       {data.sources.filter((s) => s.license_class !== "demonstration" || rows.some((r) => r.demonstration))
                         .map((s) => <ProvenanceLine key={s.dataset} provenance={s} asOf={on || null} />)}
                     </div>
                   }>
              <Companies rows={rows} topic={topic} until={data.date} chosen={chosen?.id ?? null} onChoose={choose} />
            </Panel>
            <Panel title={chosen ? `Large owners of ${label(chosen)}` : "Large owners"}
                   actions={chosen && (
                     <Link href={`/app/insiders?company=${chosen.id}`} className="text-[11px] text-dim underline hover:text-fg">
                       Insiders
                     </Link>
                   )}>
              {detail.error ? <ErrorNote error={detail.error} onRetry={detail.reload} /> : !detail.data ? <Skeleton rows={6} />
                : detail.data.owners.length ? <Owners owners={detail.data.owners} />
                : <Empty title="No owner of more than 5% is named in the loaded forms" />}
              <p className="px-3 py-2 text-[11px] text-faint">
                From Schedules 13D and 13G, due when a stake passes 5%. The forms name the owner as data since December 2024,
                so an owner whose last form is older is missing here.
              </p>
            </Panel>
          </div>
          <Panel title={name ?? "All filings"} className="shrink-0"
                 actions={chosen && (
                   <Segmented label="Companies" value={scope} onChange={setScope}
                              options={[{ value: "all", label: "All" }, { value: "company", label: label(chosen) }]} />
                 )}>
            {scope === "company" && !detail.data ? (detail.error ? <ErrorNote error={detail.error} onRetry={detail.reload} /> : <Skeleton rows={6} />)
              : listed.length ? <List filings={listed} topics={data.topics} withCompany={scope === "all"} />
              : <Empty title={unread ? "No filings from this period are loaded"
                  : name ? `No filings about ${name.toLowerCase()} in this period` : "No filings in this period"} />}
            {total > listed.length && listed.length > 0 && (
              <p className="border-t border-line px-3 py-2 text-[11px] text-faint">
                The latest {listed.length} of {total.toLocaleString("en-US")} filings in this period. The counts cover all of them.
              </p>
            )}
          </Panel>
        </>
      )}
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. The topic follows the form and the item numbers a company chose; the event itself is
        described in the filing. Trades of insiders are on their own page, and prospectuses of structured notes are left out.
        Results last year is a past date: companies announce the next one themselves.
      </p>
    </div>
  );
}

export default function FilingsPage() {
  return <Suspense fallback={<Skeleton rows={12} />}><Filings /></Suspense>;
}
