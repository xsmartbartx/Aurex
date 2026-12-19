"use client";

import { BellPlus, CandlestickChart } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { LineChart } from "@/components/chart";
import { ProvenanceLine } from "@/components/provenance";
import { Button, cx, Empty, ErrorNote, Input, Panel, Skeleton, Stat } from "@/components/ui";
import { api, describeError } from "@/lib/api";
import { fmtDate, tone } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { Curve, Curves } from "@/lib/types";

// Latest, 1 month earlier, 1 year earlier: the order the API returns them in.
const LINES = [
  { color: "#f0b44c", width: 2, dash: undefined },
  { color: "#5fa8ff", width: 1.25, dash: undefined },
  { color: "#9aa6b8", width: 1.25, dash: "4 3" },
];
const W = 640;
const H = 240;
const PAD = { left: 40, right: 12, top: 12, bottom: 26 };

/** Maturity on a square-root scale, so the short end stays readable next to 30 years. */
const xOf = (years: number, max: number) => PAD.left + (Math.sqrt(years) / Math.sqrt(max)) * (W - PAD.left - PAD.right);

function CurveChart({ curve }: { curve: Curve }) {
  const values = curve.points.flatMap((p) => p.values.filter((v): v is number => v !== null));
  const maxYears = Math.max(...curve.points.map((p) => p.years));
  const lo = Math.floor((Math.min(...values) - 0.1) * 4) / 4;
  const hi = Math.ceil((Math.max(...values) + 0.1) * 4) / 4;
  const yOf = (v: number) => PAD.top + ((hi - v) / (hi - lo || 1)) * (H - PAD.top - PAD.bottom);
  const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img"
         aria-label={`${curve.name}: yield by maturity, latest and earlier dates`}>
      {ticks.map((t) => (
        <g key={t}>
          <line x1={PAD.left} x2={W - PAD.right} y1={yOf(t)} y2={yOf(t)} stroke="#161b26" />
          <text x={PAD.left - 6} y={yOf(t) + 3} textAnchor="end" fontSize="10" fill="#9aa6b8">{t.toFixed(2)}%</text>
        </g>
      ))}
      {curve.points.map((p) => (
        <text key={p.tenor} x={xOf(p.years, maxYears)} y={H - 8} textAnchor="middle" fontSize="10" fill="#9aa6b8">
          {p.tenor}
        </text>
      ))}
      {[2, 1, 0].map((index) => {
        const pts = curve.points.filter((p) => p.values[index] !== null);
        if (pts.length < 2) return null;
        const d = pts.map((p, i) => `${i ? "L" : "M"}${xOf(p.years, maxYears).toFixed(1)},${yOf(p.values[index]!).toFixed(1)}`).join(" ");
        return <path key={index} d={d} fill="none" stroke={LINES[index].color} strokeWidth={LINES[index].width}
                     strokeDasharray={LINES[index].dash} />;
      })}
      {curve.points.filter((p) => p.values[0] !== null).map((p) => (
        <circle key={p.tenor} cx={xOf(p.years, maxYears)} cy={yOf(p.values[0]!)} r="2.5" fill={LINES[0].color}>
          <title>{`${p.tenor}: ${p.values[0]!.toFixed(2)}%`}</title>
        </circle>
      ))}
    </svg>
  );
}

/** One-click alerts on the stored spread series: once when the curve inverts, once when it turns positive. */
function SpreadAlerts({ symbol }: { symbol: string }) {
  const { can } = useSession();
  const [message, setMessage] = useState<string | null>(null);
  if (!can("markets.alerts")) return <span className="text-[11px] text-faint">Alerts start with the Pro plan.</span>;
  async function create(condition: "crosses_below" | "crosses_above", note: string) {
    setMessage(null);
    try {
      await api.post("/markets/alerts", { instrument: symbol, condition, threshold: 0, note, cooldown_minutes: 1440 });
      setMessage("Alert set. You will be notified after the import that crosses zero.");
    } catch (error) {
      setMessage(describeError(error));
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Button size="sm" onClick={() => create("crosses_below", "The curve inverted.")}>
        <BellPlus size={13} className="mr-1 inline" />Alert when it inverts
      </Button>
      <Button size="sm" onClick={() => create("crosses_above", "The curve is no longer inverted.")}>
        <BellPlus size={13} className="mr-1 inline" />Alert when it turns positive
      </Button>
      <Link href={`/app/markets?symbol=${encodeURIComponent(symbol)}`}
            className="inline-flex h-6 items-center gap-1 px-1.5 text-[11.5px] text-dim hover:text-fg">
        <CandlestickChart size={13} />Chart and other alerts
      </Link>
      {message && <span role="status" className="text-[11px] text-dim">{message}</span>}
    </div>
  );
}

const bp = (a: number | null, b: number | null) => (a === null || b === null ? null : Math.round((a - b) * 100));

function CurvePanel({ curve, asOf }: { curve: Curve; asOf: string | null }) {
  const spread = curve.spread.latest;
  const lines = useMemo(() => [{ name: "10Y-2Y", points: curve.spread.points }], [curve.spread.points]);
  if (!curve.available) {
    return (
      <Panel title={curve.name}>
        <Empty title="No yields loaded">Check the dataset status in DataLab.</Empty>
      </Panel>
    );
  }
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <Panel title={curve.name} footer={curve.provenance && <ProvenanceLine provenance={curve.provenance} asOf={asOf} />}>
        <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 pt-2 text-[11px]">
          {curve.dates.map((d, i) => (
            <span key={d.label} className="flex items-center gap-1.5 text-dim">
              <span className="inline-block h-0.5 w-4" style={{ background: LINES[i].color }} />
              {d.label} <span className="num text-faint">{d.date ? fmtDate(d.date) : "no data"}</span>
            </span>
          ))}
        </div>
        <div className="px-2 py-1"><CurveChart curve={curve} /></div>
        <table className="w-full border-collapse text-[12px]">
          <thead>
            <tr className="border-y border-line text-[10.5px] tracking-wide text-faint uppercase">
              <th className="py-1 pl-3 text-left font-normal">Maturity</th>
              <th className="py-1 text-right font-normal">Yield</th>
              <th className="py-1 text-right font-normal">Change 1M</th>
              <th className="py-1 pr-3 text-right font-normal">Change 1Y</th>
            </tr>
          </thead>
          <tbody>
            {curve.points.map((p) => {
              const [now, month, year] = p.values;
              const changes = [bp(now, month), bp(now, year)];
              return (
                <tr key={p.tenor} className="border-b border-line">
                  <td className="num py-1 pl-3 text-fg">{p.tenor}</td>
                  <td className="num py-1 text-right">{now === null ? "—" : `${now.toFixed(2)}%`}</td>
                  {changes.map((c, i) => (
                    <td key={i} className={cx("num py-1 text-right", i === 1 && "pr-3", tone(c))}>
                      {c === null ? "—" : `${c > 0 ? "+" : ""}${c} bp`}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </Panel>
      <Panel title={`${curve.currency} 10-year minus 2-year`} bodyClassName="flex flex-col">
        <div className="flex gap-6 px-3 pt-2">
          <Stat label="Spread" value={spread === null ? "—" : `${spread > 0 ? "+" : ""}${Math.round(spread * 100)} bp`}
                className={tone(spread)} />
          <Stat label="Shape" value={spread === null ? "—" : spread < 0 ? "Inverted" : "Upward sloping"} />
          <Stat label="Calculation" value={`AUREX engine ${curve.spread.engine_version}`} className="text-dim" />
        </div>
        <div className="px-3 pt-2"><SpreadAlerts symbol={curve.spread.symbol} /></div>
        <div className="h-48 px-1 pb-1">
          {curve.spread.points.length ? <LineChart series={lines} /> : <Empty title="Not enough data for the spread" />}
        </div>
      </Panel>
    </div>
  );
}

export default function CurvesPage() {
  const [day, setDay] = useState("");
  const { data, error, reload } = useApi<Curves>(
    "/markets/curves", day ? { date: day } : undefined,
  );
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto p-2">
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2">
        <h1 className="mr-2 text-[13px] font-semibold text-fg">Yield curves</h1>
        <label className="flex items-center gap-2 text-[11.5px] text-dim">
          On
          <Input type="date" value={day || data?.date || ""} max={today} min="1990-01-02" className="w-40"
                 onChange={(e) => setDay(e.target.value === today ? "" : e.target.value)} aria-label="Curve date" />
        </label>
        {day && <Button size="sm" onClick={() => setDay("")}>Latest</Button>}
        <span className="ml-auto text-[11px] text-faint">
          {day ? "Values as they were known at the end of that day." : "Latest published values."} Compared with 1 month and
          1 year earlier; changes in basis points.
        </span>
      </div>
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data ? <Skeleton rows={10} /> : (
        <div className="grid grid-cols-1 gap-2 xl:grid-cols-2">
          {data.curves.map((curve) => <CurvePanel key={curve.key} curve={curve} asOf={data.as_of} />)}
        </div>
      )}
      <p className="px-1 text-[11px] text-faint">
        Analysis only, not investment advice. U.S. figures are par yields; euro area figures are AAA-rated government
        spot yields.
      </p>
    </div>
  );
}
