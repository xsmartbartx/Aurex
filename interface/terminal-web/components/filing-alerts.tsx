"use client";

import { useState, type FormEvent } from "react";
import { api, describeError } from "@/lib/api";
import { ANY_TOPIC, describeFilingAlert } from "@/lib/filings";
import type { FilingAlert, FilingCompany, FilingTopic } from "@/lib/types";
import { ALERT_SELECT, AlertsButton, AlertsDialog, useAlerts } from "./alerts-dialog";
import { Button, cx } from "./ui";

function Form({ companies, topics, onAdded }: { companies: FilingCompany[]; topics: FilingTopic[]; onAdded: () => void }) {
  const [company, setCompany] = useState("");
  const [topic, setTopic] = useState("warnings");
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      await api.post("/markets/alerts/filings", { topic, company: company || null });
      setMessage({ text: "Alert set. It covers the filings imported from now on.", error: false });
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
        Tell me when
        <select value={company} disabled={busy} onChange={(e) => { setCompany(e.target.value); setMessage(null); }} aria-label="Company" className={cx(ALERT_SELECT, "max-w-44")}>
          <option value="">any tracked company</option>
          {companies.map((c) => <option key={c.id} value={c.id}>{c.ticker ?? c.name}</option>)}
        </select>
        has a new filing about
        <select value={topic} disabled={busy} onChange={(e) => { setTopic(e.target.value); setMessage(null); }} aria-label="Topic" className={cx(ALERT_SELECT, "max-w-full")}>
          <option value={ANY_TOPIC}>anything</option>
          {topics.map((t) => <option key={t.key} value={t.key}>{t.name.toLowerCase()}</option>)}
        </select>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" disabled={busy}>Add alert</Button>
        {message && (
          <span role={message.error ? "alert" : "status"} className={cx("text-[11.5px]", message.error ? "text-down" : "text-up")}>
            {message.text}
          </span>
        )}
      </div>
      <p className="text-[11px] text-faint">
        Filings are imported every 6 hours, and several new ones about a company make one notification.
      </p>
    </form>
  );
}

/** Alerts on company filings: a button that opens the form and the list of the alerts already set. */
export function FilingAlerts({ companies, topics }: { companies: FilingCompany[]; topics: FilingTopic[] }) {
  const alerts = useAlerts<FilingAlert>("filing");
  const [open, setOpen] = useState(false);
  return (
    <>
      <AlertsButton label="Alerts" alerts={alerts} onClick={() => setOpen(true)} />
      <AlertsDialog title="Filing alerts" open={open} onClose={() => setOpen(false)} alerts={alerts}
                    describe={describeFilingAlert} empty="No alerts on filings yet.">
        <Form companies={companies} topics={topics} onAdded={alerts.reload} />
      </AlertsDialog>
    </>
  );
}
