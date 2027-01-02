"use client";

import { Bell, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { api, describeError } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { Button, cx, Empty, ErrorNote, Modal, Skeleton } from "./ui";

export const ALERT_SELECT = "h-8 min-w-0 rounded border border-line-strong bg-ink px-2 text-[12.5px] text-fg";

type Rule = { id: string; kind: string; active: boolean; last_triggered_at: string | null };

/** The member's alerts of one kind: on insiders, on filings or on the calendar. */
export function useAlerts<T extends Rule>(kind: T["kind"]) {
  const { can } = useSession();
  const allowed = can("markets.alerts");
  const { data, error, reload } = useApi<{ items: Rule[] }>(allowed ? "/markets/alerts" : null);
  return { allowed, error, reload, items: data?.items.filter((item): item is T => item.kind === kind) };
}
export type Alerts<T extends Rule> = ReturnType<typeof useAlerts<T>>;

export function AlertsButton<T extends Rule>({ label, alerts, onClick }: { label: string; alerts: Alerts<T>; onClick: () => void }) {
  const active = alerts.items?.filter((alert) => alert.active).length ?? 0;
  return (
    <Button size="sm" onClick={onClick} aria-haspopup="dialog">
      <Bell size={13} className="mr-1 inline" />{label}{active > 0 && <span className="num ml-1 text-gold">{active}</span>}
    </Button>
  );
}

/** A form for a new alert, and below it the alerts already set, to pause or delete. */
export function AlertsDialog<T extends Rule>({ title, open, onClose, alerts, describe, empty, children }: {
  title: string; open: boolean; onClose: () => void; alerts: Alerts<T>; describe: (alert: T) => string; empty: string;
  children: ReactNode;
}) {
  const { me } = useSession();
  const { allowed, error, items, reload } = alerts;
  const [failed, setFailed] = useState<string | null>(null);
  const change = (request: Promise<unknown>) => {
    setFailed(null);
    request.then(reload, (reason) => setFailed(describeError(reason)));
  };
  return (
    <Modal open={open} onClose={onClose} title={title} width="max-w-xl">
      {!allowed ? (
        <Empty title={`Alerts are not part of the ${me.tenant.plan_name} plan`}>Alerts start with the Pro plan.</Empty>
      ) : (
        <>
          {children}
          {failed && <p role="alert" className="mt-2 text-[12px] text-down">{failed}</p>}
          <div className="mt-3 max-h-72 overflow-auto border-t border-line">
            {error ? <ErrorNote error={error} onRetry={reload} /> : !items ? <Skeleton rows={2} /> : items.length === 0 ? (
              <p className="py-3 text-[12px] text-faint">{empty}</p>
            ) : (
              <ul className="divide-y divide-line">
                {items.map((alert) => (
                  <li key={alert.id} className="flex items-center gap-3 py-2 text-[12.5px]">
                    <span className={cx("min-w-0", alert.active ? "text-fg" : "text-faint line-through")}>{describe(alert)}</span>
                    <span className="ml-auto shrink-0 text-[11px] text-faint">
                      {alert.last_triggered_at ? `last sent ${fmtDate(alert.last_triggered_at)}` : "not sent yet"}
                    </span>
                    <button type="button" className="shrink-0 text-[11.5px] text-dim hover:text-fg"
                            onClick={() => change(api.patch(`/markets/alerts/${alert.id}`, { active: !alert.active }))}>
                      {alert.active ? "Pause" : "Resume"}
                    </button>
                    <button type="button" aria-label={`Delete alert: ${describe(alert)}`} className="shrink-0 text-faint hover:text-down"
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
  );
}
