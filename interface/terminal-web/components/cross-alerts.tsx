"use client";

import { BellPlus, CandlestickChart } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, describeError } from "@/lib/api";
import { useSession } from "@/lib/session";
import { Button } from "./ui";

type Side = { label: string; note: string };

/** One-click alerts on a stored series that can cross zero: once when it falls below, once when it rises above. */
export function CrossAlerts({ symbol, below, above }: { symbol: string; below: Side; above: Side }) {
  const { can } = useSession();
  const [message, setMessage] = useState<{ symbol: string; text: string } | null>(null);
  if (!can("markets.alerts")) return <span className="text-[11px] text-faint">Alerts start with the Pro plan.</span>;
  async function create(condition: "crosses_below" | "crosses_above", note: string) {
    setMessage(null);
    try {
      await api.post("/markets/alerts", { instrument: symbol, condition, threshold: 0, note, cooldown_minutes: 1440 });
      setMessage({ symbol, text: "Alert set. You will be notified after the import that crosses zero." });
    } catch (error) {
      setMessage({ symbol, text: describeError(error) });
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Button size="sm" onClick={() => create("crosses_below", below.note)}>
        <BellPlus size={13} className="mr-1 inline" />{below.label}
      </Button>
      <Button size="sm" onClick={() => create("crosses_above", above.note)}>
        <BellPlus size={13} className="mr-1 inline" />{above.label}
      </Button>
      <Link href={`/app/markets?symbol=${encodeURIComponent(symbol)}`}
            className="inline-flex h-6 items-center gap-1 px-1.5 text-[11.5px] text-dim hover:text-fg">
        <CandlestickChart size={13} />Chart and other alerts
      </Link>
      {message?.symbol === symbol && <span role="status" className="text-[11px] text-dim">{message.text}</span>}
    </div>
  );
}
