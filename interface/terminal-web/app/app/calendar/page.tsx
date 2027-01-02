"use client";

import { Bell } from "lucide-react";
import { useMemo, useState } from "react";
import { AlertsButton, useAlerts } from "@/components/alerts-dialog";
import { LineChart } from "@/components/chart";
import { EventReminders } from "@/components/event-reminders";
import { ProvenanceLine } from "@/components/provenance";
import { Button, cx, Empty, ErrorNote, Panel, Segmented, Skeleton } from "@/components/ui";
import {
  AUCTION_GROUPS, type AuctionGroup, auctionLine, type AuctionMeasure, auctionsIn, byDay, dayIn, dayTitle, distance,
  fmtOffering, isFollowed, localZone, periodOf, RATE_NAME, timeIn,
} from "@/lib/calendar";
import { fmtDate, fmtNumber } from "@/lib/format";
import { useApi, useStored } from "@/lib/hooks";
import type { Agenda, Auction, AuctionHistory, AuctionResults, CalendarItem, EventAlert } from "@/lib/types";

const AHEAD = [{ value: "14", label: "2 weeks" }, { value: "31", label: "Month" }, { value: "92", label: "3 months" }, { value: "365", label: "Year" }] as const;
const REGIONS = [{ value: "", label: "All" }, { value: "US", label: "U.S." }, { value: "EA", label: "Euro area" }] as const;
const KINDS = [
  { value: "", label: "All" }, { value: "policy", label: "Central banks" }, { value: "release", label: "Statistics" },
  { value: "auction", label: "Auctions" },
] as const;
const WEIGHT = [{ value: "", label: "All" }, { value: "major", label: "Major" }] as const;
const YEARS = [{ value: "1", label: "1Y" }, { value: "5", label: "5Y" }, { value: "30", label: "Max" }] as const;
const MEASURES = [
  { value: "rate", label: "Rate" }, { value: "bid_to_cover", label: "Bid-to-cover" }, { value: "indirect", label: "Indirect %" },
] as const;
const FORMAT: Record<AuctionMeasure, (v: number) => string> = {
  rate: (v) => `${v.toFixed(2)}%`, bid_to_cover: (v) => v.toFixed(2), indirect: (v) => `${v.toFixed(0)}%`,
};
const REGION_NAME = { US: "United States", EA: "Euro area" };

function Detail({ item }: { item: CalendarItem }) {
  const { meta, latest } = item;
  if (meta.result) return <>{fmtNumber(meta.result.rate, 3)}%, bid-to-cover {fmtNumber(meta.result.bid_to_cover)}</>;
  if (item.kind === "auction") return meta.offering ? <>{fmtOffering(meta.offering)}</> : <span className="text-faint" title="The Treasury has not announced the size yet">size TBA</span>;
  if (!latest) return null;
  return (
    <span title="The latest value in AUREX, which this event follows">
      <span className="hidden sm:inline">{latest.name} </span>
      <span className="text-fg">{fmtNumber(latest.value, latest.frequency === "D" ? 2 : 1).replace("-", "−")}%</span>{" "}
      <span className="text-faint">{periodOf(latest.date, latest.frequency)}</span>
    </span>
  );
}

type Actions = { reminders: EventAlert[]; onSecurity: (key: string) => void; onRemind: (topic: string) => void };

function Event({ item, zone, over, reminders, onSecurity, onRemind }: { item: CalendarItem; zone: string; over: boolean } & Actions) {
  const { meta } = item;
  const followed = isFollowed(item, reminders);
  const more = [meta.period, meta.reopening && "reopening", meta.note].filter(Boolean).join(" · ");
  return (
    <li className={cx("flex items-start gap-3 px-3 py-1.5 text-[12px]", over && "opacity-60")}>
      <span className={cx("num w-12 shrink-0", meta.usual_time ? "text-faint" : "text-dim")}
            title={meta.usual_time ? "The usual time; the Treasury has not announced it yet" : undefined}>
        {meta.usual_time && "~"}{timeIn(item.scheduled_at, zone)}
      </span>
      <span className="w-7 shrink-0 text-[10.5px] leading-[18px] text-faint" title={meta.region && REGION_NAME[meta.region]}>{meta.region}</span>
      <span className="min-w-0 flex-1">
        {item.kind === "auction" && meta.security ? (
          <button type="button" onClick={() => onSecurity(meta.security!)} title="Show its earlier auctions"
                  className={cx("text-left hover:text-gold", meta.major ? "font-medium text-fg" : "text-dim")}>{item.title}</button>
        ) : (
          <a href={meta.url} target="_blank" rel="noreferrer" title="Open the publisher's calendar"
             className={cx("hover:text-gold", meta.major ? "font-medium text-fg" : "text-dim")}>{item.title}</a>
        )}
        {more && <span className="ml-2 text-[11px] text-faint">{more}</span>}
      </span>
      <span className="num shrink-0 text-right text-[11.5px] text-dim"><Detail item={item} /></span>
      {/* Takes its place when the event is over too, so that the figures stay in line. */}
      <button type="button" onClick={() => onRemind(item.topic!)} disabled={over || !item.topic} aria-haspopup="dialog"
              aria-label={`Remind me before: ${item.title}`} title={followed ? "You have a reminder for this" : "Remind me before this"}
              className={cx("shrink-0 self-center disabled:invisible", followed ? "text-gold" : "text-faint hover:text-fg")}>
        <Bell size={12} />
      </button>
    </li>
  );
}

function AgendaList({ data, zone, ...actions }: { data: Agenda; zone: string } & Actions) {
  const today = dayIn(data.as_of, zone);
  const days = useMemo(() => byDay(data.items, zone), [data.items, zone]);
  if (!days.length) return <Empty title="Nothing in this period">Choose a longer period or fewer filters.</Empty>;
  return (
    <>
      {days.map(({ day, items }) => (
        <section key={day} aria-label={dayTitle(day, today)}>
          <h3 className={cx("flex items-baseline gap-2 border-y border-line bg-ink px-3 py-1 text-[11px]", day === today ? "text-gold" : "text-dim")}>
            {dayTitle(day, today)}<span className="text-faint">{distance(day, today)}</span>
          </h3>
          <ul className="divide-y divide-line">
            {items.map((item) => <Event key={item.id} item={item} zone={zone} over={item.scheduled_at <= data.as_of} {...actions} />)}
          </ul>
        </section>
      ))}
      {data.truncated && <p className="px-3 py-2 text-[11px] text-warn">Too many events for one list: the last ones are left out. Choose a shorter period.</p>}
    </>
  );
}

function Sources({ data }: { data: Agenda }) {
  const [open, setOpen] = useState(false);
  const behind = data.sources.filter((s) => s.provenance.status !== "ok");
  return (
    <div className="text-[11px] text-faint">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="hover:text-fg">
        {data.sources.length} publishers {open ? "▾" : "▸"}
      </button>
      {behind.length > 0 && <span className="ml-3 text-warn">Not up to date: {behind.map((s) => s.provenance.dataset_name).join(", ")}</span>}
      {open && (
        <ul className="mt-1.5 space-y-2">
          {data.sources.map((source) => (
            <li key={source.provenance.dataset}>
              <p className="text-dim">{source.provenance.dataset_name}{source.until && `, dates until ${fmtDate(source.until)}`}</p>
              <ProvenanceLine provenance={source.provenance} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A figure with the average of the auctions before it, so demand can be judged at a glance. */
function Compared({ value, usual, digits, unit = "" }: { value: number | null; usual: number | null; digits: number; unit?: string }) {
  if (value === null) return <span className="text-faint">—</span>;
  const higher = usual === null ? 0 : Math.sign(Number(value.toFixed(digits)) - Number(usual.toFixed(digits)));
  return (
    <span title={usual === null ? "Fewer than six earlier auctions" : `Average of the six before: ${usual.toFixed(digits)}${unit}`}>
      <span className="text-fg">{value.toFixed(digits)}{unit}</span>
      <span className={cx("ml-1 inline-block w-2.5 text-center", higher > 0 ? "text-up" : "text-down")}
            aria-label={higher > 0 ? "above the average of six" : higher < 0 ? "below the average of six" : undefined}>
        {higher > 0 ? "▲" : higher < 0 ? "▼" : ""}
      </span>
    </span>
  );
}

function Results({ results, chosen, onChoose }: { results: Auction[]; chosen: string; onChoose: (key: string) => void }) {
  if (!results.length) return <Empty title="No auctions in the last 60 days" />;
  return (
    <table className="w-full border-collapse text-[12px]">
      <thead className="text-[10.5px] tracking-wide text-faint uppercase">
        <tr className="border-b border-line [&>th]:py-1.5 [&>th]:font-normal [&>th]:whitespace-nowrap">
          <th className="pl-3 text-left">Day</th>
          <th className="text-left">Security</th>
          <th className="hidden pr-3 text-right sm:table-cell">Size</th>
          <th className="pr-3 text-right" title="The highest rate accepted: a yield, for bills a discount rate, for FRN a margin over the index">Rate</th>
          <th className="pr-1 text-right" title="Bids for each dollar sold, against the average of the six auctions before">Cover</th>
          <th className="pr-2 text-right" title="Share of competitive bids won by indirect bidders, among them foreign central banks and funds that bid through dealers">Indirect</th>
          <th className="hidden pr-3 text-right md:table-cell" title="Share left with primary dealers, who have to bid">Dealers</th>
        </tr>
      </thead>
      <tbody>
        {results.map((row) => (
          <tr key={row.id} className={cx("border-b border-line hover:bg-raised", row.security === chosen && "bg-hover")}>
            <td className="num py-1 pl-3 whitespace-nowrap text-dim">{fmtDate(row.at).slice(0, 6)}</td>
            <td className="py-1">
              <button type="button" onClick={() => onChoose(row.security)} aria-pressed={row.security === chosen}
                      title={`CUSIP ${row.cusip}, matures ${fmtDate(row.matures)}`}
                      className={cx("text-left", row.security === chosen ? "text-gold" : "text-fg")}>
                {row.name}{row.reopening && <span className="text-faint"> reopened</span>}
              </button>
            </td>
            <td className="num hidden py-1 pr-3 text-right text-dim sm:table-cell">{fmtOffering(row.offering)}</td>
            <td className="num py-1 pr-3 text-right text-fg"
                title={`${RATE_NAME[row.rate_kind]}${row.investment_rate ? `; as a yield ${fmtNumber(row.investment_rate, 3)}%` : ""}`}>
              {fmtNumber(row.rate, 3).replace("-", "−")}%
            </td>
            <td className="num py-1 pr-1 text-right whitespace-nowrap"><Compared value={row.bid_to_cover} usual={row.bid_to_cover_usual} digits={2} /></td>
            <td className="num py-1 pr-2 text-right whitespace-nowrap"><Compared value={row.indirect} usual={row.indirect_usual} digits={1} unit="%" /></td>
            <td className="num hidden py-1 pr-3 text-right text-dim md:table-cell">{row.dealers === null ? "—" : `${row.dealers.toFixed(1)}%`}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function History({ security, options, onChoose }: { security: string; options: AuctionResults["securities"]; onChoose: (key: string) => void }) {
  const [years, setYears] = useStored<(typeof YEARS)[number]["value"]>("auction-years", "5");
  const [measure, setMeasure] = useStored<AuctionMeasure>("auction-measure", "bid_to_cover");
  const { data, error, reload, previous } = useApi<AuctionHistory>(`/markets/auctions/${security}`, { years });
  const shown = data ?? (previous?.security === security ? previous : undefined);
  const lines = useMemo(() => [{ name: "", points: auctionLine(shown?.points ?? [], measure) }], [shown, measure]);
  const name = options.find((o) => o.key === security)?.name ?? security;
  const what = measure === "rate" ? RATE_NAME[shown?.rate_kind ?? "yield"] : measure === "indirect" ? "Share of indirect bidders" : "Bid-to-cover ratio";
  return (
    <Panel title={`${name} auctions`} bodyClassName="flex flex-col"
           actions={(
             <select value={security} onChange={(e) => onChoose(e.target.value)} aria-label="Security"
                     className="h-6 rounded border border-line-strong bg-ink px-1.5 text-[11.5px] text-fg">
               {options.map((o) => <option key={o.key} value={o.key}>{o.name}</option>)}
             </select>
           )}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 pt-2 text-[11px] text-dim">
        <Segmented label="Measure" value={measure} options={MEASURES} onChange={setMeasure} />
        <Segmented label="Period" value={years} options={YEARS} onChange={setYears} />
        {what}, one point for each auction
      </div>
      <div className="h-56 px-1 py-1" role="img" aria-label={`${what} of ${name} auctions`}>
        {error ? <ErrorNote error={error} onRetry={reload} /> : !shown ? <Skeleton rows={6} /> : lines[0].points.length
          ? <LineChart series={lines} format={FORMAT[measure]} /> : <Empty title="No auctions in this period" />}
      </div>
    </Panel>
  );
}

export default function CalendarPage() {
  const [ahead, setAhead] = useStored<(typeof AHEAD)[number]["value"]>("calendar-ahead", "14");
  const [region, setRegion] = useStored<(typeof REGIONS)[number]["value"]>("calendar-region", "");
  const [kind, setKind] = useStored<(typeof KINDS)[number]["value"]>("calendar-kind", "");
  const [weight, setWeight] = useStored<(typeof WEIGHT)[number]["value"]>("calendar-weight", "");
  const [past, setPast] = useState(false);
  const [picked, setPicked] = useStored<string>("auction-security", "note-10y");
  const [group, setGroup] = useStored<AuctionGroup>("auction-group", "notes");
  const agenda = useApi<Agenda>("/markets/calendar", {
    days_back: past ? 14 : 0, days_ahead: Number(ahead), kind: kind ? [kind] : ["policy", "release", "auction"],
    ...(region ? { region: [region] } : {}), ...(weight ? { major: true } : {}),
  });
  const auctions = useApi<AuctionResults>("/markets/auctions");
  const reminders = useAlerts<EventAlert>("event");
  const [asked, setAsked] = useState<string | null>(null); // the topic the reminder form is open on
  const shown = agenda.data ?? agenda.previous;
  const securities = auctions.data?.securities ?? [];
  const security = securities.some((s) => s.key === picked) ? picked : securities[0]?.key;
  const zone = localZone();
  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Calendar</h1>
        <Segmented label="Period" value={ahead} options={AHEAD} onChange={setAhead} />
        <Segmented label="Region" value={region} options={REGIONS} onChange={setRegion} />
        <Segmented label="Kind of event" value={kind} options={KINDS} onChange={setKind} />
        <Segmented label="Importance" value={weight} options={WEIGHT} onChange={setWeight} />
        <Button size="sm" aria-pressed={past} onClick={() => setPast(!past)}>{past ? "Hide the past" : "Show last 2 weeks"}</Button>
        <AlertsButton label="Reminders" alerts={reminders} onClick={() => setAsked("major")} />
        <EventReminders asked={asked} onClose={() => setAsked(null)} alerts={reminders} />
        <span className="ml-auto text-[11px] text-faint">Times in <span className="text-dim">{zone}</span></span>
      </div>
      <div className="grid grid-cols-1 items-start gap-2 xl:grid-cols-[minmax(0,6fr)_minmax(0,5fr)]">
        <Panel title="Coming up" footer={shown && <Sources data={shown} />}>
          {agenda.error ? <ErrorNote error={agenda.error} onRetry={agenda.reload} /> : !shown ? <Skeleton rows={12} />
            : <AgendaList data={shown} zone={zone} reminders={reminders.items ?? []} onSecurity={setPicked} onRemind={setAsked} />}
        </Panel>
        <div className="flex min-w-0 flex-col gap-2">
          {auctions.error ? <ErrorNote error={auctions.error} onRetry={auctions.reload} /> : !auctions.data ? <Skeleton rows={12} /> : !security ? (
            <Panel title="U.S. Treasury auctions"><Empty title="No auctions loaded">Check the U.S. Treasury auctions dataset in DataLab.</Empty></Panel>
          ) : (
            <>
              <History security={security} options={securities} onChoose={setPicked} />
              <Panel title="Auction results" actions={<Segmented label="Securities" value={group} options={AUCTION_GROUPS} onChange={setGroup} />}
                     footer={auctions.data.sources.map((s) => <ProvenanceLine key={s.dataset} provenance={s} />)}>
                <Results results={auctionsIn(auctions.data.results, group)} chosen={security} onChoose={setPicked} />
              </Panel>
            </>
          )}
        </div>
      </div>
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. Dates are the publishers&apos; own and can change; U.S. labor statistics follow the
        yearly schedule, without later changes. ▲ and ▼ compare an auction with the average of the six before it of the same
        security, an AUREX calculation (engine {auctions.data?.engine_version ?? "—"}).
      </p>
    </div>
  );
}
