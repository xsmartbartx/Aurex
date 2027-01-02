"use client";

import { useState, type FormEvent } from "react";
import { api, describeError } from "@/lib/api";
import { describeAlert, parseAmount } from "@/lib/insiders";
import type { InsiderAlert, InsiderCompany } from "@/lib/types";
import { ALERT_SELECT as SELECT, AlertsButton, AlertsDialog, useAlerts } from "./alerts-dialog";
import { Button, cx, Input } from "./ui";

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
  const alerts = useAlerts<InsiderAlert>("insider");
  const [open, setOpen] = useState(false);
  return (
    <>
      <AlertsButton label="Alerts" alerts={alerts} onClick={() => setOpen(true)} />
      <AlertsDialog title="Insider alerts" open={open} onClose={() => setOpen(false)} alerts={alerts}
                    describe={describeAlert} empty="No alerts on insiders yet.">
        <Form companies={companies} onAdded={alerts.reload} />
      </AlertsDialog>
    </>
  );
}
