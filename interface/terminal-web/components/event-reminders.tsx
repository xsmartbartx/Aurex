"use client";

import { useState, type FormEvent } from "react";
import { api, describeError } from "@/lib/api";
import { dayIn, dayTitle, describeReminder, distance, LEADS, localZone, timeIn, TOPIC_GROUPS } from "@/lib/calendar";
import { useApi } from "@/lib/hooks";
import type { EventAlert, Topic } from "@/lib/types";
import { ALERT_SELECT, type Alerts, AlertsDialog } from "./alerts-dialog";
import { Button, cx, ErrorNote, Skeleton } from "./ui";

function Next({ topic, zone }: { topic: Topic; zone: string }) {
  if (!topic.next) return <>No date announced yet. The reminder waits for it.</>;
  const [day, today] = [dayIn(topic.next, zone), dayIn(new Date(), zone)];
  return <>Next: <span className="text-dim">{dayTitle(day, today)}, {timeIn(topic.next, zone)}</span>, {distance(day, today)}.</>;
}

function Form({ topics, asked, onAdded }: { topics: Topic[]; asked: string; onAdded: () => void }) {
  const zone = localZone();
  const [picked, setPicked] = useState(asked);
  const [minutes, setMinutes] = useState(60);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const topic = topics.find((t) => t.key === picked) ?? topics[0];
  // The next ones first, except in the long list of statistics, where a name is easier to find by the alphabet.
  const listed = (kind: Topic["kind"]) => {
    const found = topics.filter((t) => t.kind === kind);
    return kind === "release" ? found.sort((a, b) => a.name.localeCompare(b.name)) : found;
  };

  async function add(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      await api.post("/markets/alerts/events", { topic: topic.key, minutes, timezone: zone });
      setMessage({ text: "Reminder set.", error: false });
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
        Remind me
        <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} aria-label="How long before" className={ALERT_SELECT}>
          {LEADS.map((lead) => <option key={lead.minutes} value={lead.minutes}>{lead.label}</option>)}
        </select>
        before
        <select value={topic.key} onChange={(e) => setPicked(e.target.value)} aria-label="Event" className={cx(ALERT_SELECT, "max-w-full")}>
          {TOPIC_GROUPS.map(({ label, kind }) => (
            <optgroup key={label} label={label}>
              {listed(kind).map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
            </optgroup>
          ))}
        </select>
      </div>
      <p className="text-[11.5px] text-faint"><Next topic={topic} zone={zone} /></p>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary" disabled={busy}>Add reminder</Button>
        {message && (
          <span role={message.error ? "alert" : "status"} className={cx("text-[11.5px]", message.error ? "text-down" : "text-up")}>
            {message.text}
          </span>
        )}
      </div>
      <p className="text-[11px] text-faint">
        Reminders appear under the bell at the top, for every such event from now on. When an event moves, you are told again.
      </p>
    </form>
  );
}

/** Reminders before events: open when ``asked`` names a topic, which the form starts with. */
export function EventReminders({ asked, onClose, alerts }: { asked: string | null; onClose: () => void; alerts: Alerts<EventAlert> }) {
  const open = asked !== null;
  const { data, error, reload } = useApi<{ items: Topic[] }>(open && alerts.allowed ? "/markets/calendar/topics" : null);
  return (
    <AlertsDialog title="Calendar reminders" open={open} onClose={onClose} alerts={alerts} describe={describeReminder}
                  empty="No reminders yet.">
      {error ? <ErrorNote error={error} onRetry={reload} /> : !data || asked === null ? <Skeleton rows={3} />
        : <Form key={asked} topics={data.items} asked={asked} onAdded={alerts.reload} />}
    </AlertsDialog>
  );
}
