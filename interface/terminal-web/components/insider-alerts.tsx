"use client";

import { Bell, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api, describeError } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { describeAlert, parseAmount } from "@/lib/insiders";
import { useSession } from "@/lib/session";
import type { InsiderAlert, InsiderCompany } from "@/lib/types";
import { Button, cx, Empty, ErrorNote, Input, Modal, Skeleton } from "./ui";

const SELECT = "h-8 min-w-0 rounded border border-line-strong bg-ink px-2 text-[12.5px] text-fg";
const LARGE_SALE = "1,000,000";

function Form({ companies, onAdded }: { companies: InsiderCompany[]; onAdded: () => void }) {
  const [side, setSide] = useState<InsiderAlert["condition"]>("insider_purchase");
  const [company, setCompany] = useState("");
  const [least, setLeast] = useState("");
  const [skipPlanned, setSkipPlanned] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const amount = parseAmount(least);

  function choose(next: InsiderAlert["condition"]) {
    // Insiders sell every week, mostly small amounts and under a plan. A purchase is rare enough to report each one.
    const selling = next === "insider_sale";
    if (least === (selling ? "" : LARGE_SALE)) setLeast(selling ? LARGE_SALE : "");
    setSkipPlanned(selling);
    setSide(next);
  }
  async function add(event: FormEvent) {
    event.preventDefault();
    if (amount === null) return;
    setBusy(true);
    setMessage(null);
    try {
      await api.post("/markets/alerts/insiders", {
        condition: side, company: company || null, least: String(amount), planned: !skipPlanned,
      });
      setMessage({ text: "Alert set. It covers the forms imported from now on.", error: false });
      onAdded();
    } catch (error) {
      setMessage({ text: describeError(error), error: true });
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={add} className="flex flex-col gap-2.5 text-[12.5px] text-dim">
      <div className="flex flex-wrap items-center gap-2">
        Tell me when insiders of
        <select value={company} onChange={(e) => setCompany(e.target.value)} aria-label="Company" className={cx(SELECT, "max-w-44")}>
          <option value="">any tracked company</option>
          {companies.map((c) => <option key={c.id} value={c.id}>{c.ticker ?? c.name}</option>)}
        </select>
        <select value={side} onChange={(e) => choose(e.target.value as InsiderAlert["condition"])} aria-label="Side" className={SELECT}>
          <option value="insider_purchase">buy</option>
          <option value="insider_sale">sell</option>
        </select>
        at least
        <span className="w-28">
          <Input value={least} onChange={(e) => setLeast(e.target.value)} inputMode="decimal" placeholder="any amount"
                 aria-label="Least value in USD" aria-invalid={amount === null} />
        </span>
        USD
      </div>
      <label className="flex w-fit cursor-pointer items-center gap-1.5">
        <input type="checkbox" checked={skipPlanned} onChange={(e) => setSkipPlanned(e.target.checked)} />
        Leave out trades under a plan set up in advance
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" disabled={busy || amount === null}>Add alert</Button>
        {amount === null && <span role="status" className="text-[11.5px] text-warn">Enter an amount such as 250,000 or 2.5M.</span>}
        {message && (
          <span role={message.error ? "alert" : "status"} className={cx("text-[11.5px]", message.error ? "text-down" : "text-up")}>
            {message.text}
          </span>
        )}
      </div>
      <p className="text-[11px] text-faint">
        The amount is the total of one form. Forms are imported every 12 hours, and several new ones about a company make
        one notification.
      </p>
    </form>
  );
}

/** Alerts on trades of insiders: a button that opens the form and the list of the alerts already set. */
export function InsiderAlerts({ companies }: { companies: InsiderCompany[] }) {
  const { can, me } = useSession();
  const allowed = can("markets.alerts");
  const { data, error, reload } = useApi<{ items: (InsiderAlert | { kind: "series" })[] }>(allowed ? "/markets/alerts" : null);
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const mine = (data?.items ?? []).filter((item): item is InsiderAlert => item.kind === "insider");
  const active = mine.filter((alert) => alert.active).length;
  const change = (request: Promise<unknown>) => {
    setFailed(null);
    request.then(reload, (reason) => setFailed(describeError(reason)));
  };
  return (
    <>
      <Button size="sm" onClick={() => setOpen(true)} aria-haspopup="dialog">
        <Bell size={13} className="mr-1 inline" />Alerts{active > 0 && <span className="num ml-1 text-gold">{active}</span>}
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Insider alerts" width="max-w-xl">
        {!allowed ? (
          <Empty title={`Alerts are not part of the ${me.tenant.plan_name} plan`}>Alerts start with the Pro plan.</Empty>
        ) : (
          <>
            <Form companies={companies} onAdded={reload} />
            {failed && <p role="alert" className="mt-2 text-[12px] text-down">{failed}</p>}
            <div className="mt-3 max-h-72 overflow-auto border-t border-line">
              {error ? <ErrorNote error={error} onRetry={reload} /> : !data ? <Skeleton rows={2} /> : mine.length === 0 ? (
                <p className="py-3 text-[12px] text-faint">No alerts on insiders yet.</p>
              ) : (
                <ul className="divide-y divide-line">
                  {mine.map((alert) => (
                    <li key={alert.id} className="flex items-center gap-3 py-2 text-[12.5px]">
                      <span className={cx("min-w-0", alert.active ? "text-fg" : "text-faint line-through")}>{describeAlert(alert)}</span>
                      <span className="ml-auto shrink-0 text-[11px] text-faint">
                        {alert.last_triggered_at ? `last sent ${fmtDate(alert.last_triggered_at)}` : "not sent yet"}
                      </span>
                      <button type="button" className="shrink-0 text-[11.5px] text-dim hover:text-fg"
                              onClick={() => change(api.patch(`/markets/alerts/${alert.id}`, { active: !alert.active }))}>
                        {alert.active ? "Pause" : "Resume"}
                      </button>
                      <button type="button" aria-label={`Delete alert: ${describeAlert(alert)}`} className="shrink-0 text-faint hover:text-down"
                              onClick={() => change(api.delete(`/markets/alerts/${alert.id}`))}>
                        <Trash2 size={13} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </>
        )}
      </Modal>
    </>
  );
}
