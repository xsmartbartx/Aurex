"""Reminders before events of the calendar: a rule names a topic and how many minutes ahead to tell its owner.

A rule remembers the events it has told about together with their time. An event that moves is told again, also when
its new time is beyond the notice and comes near only later.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import groupby
from math import ceil
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.errors import Conflict, ValidationFailure
from core.types import Scope, utcnow
from modules.datalab.news import EventNews, upcoming_events
from modules.markets.models import AlertRule
from modules.markets.service import EVENT_CONDITION, _add_alert, _may_add_alert, _usd, check_lead, notify
from modules.markets.topics import BROAD, follows, topics

SHOWN = 4  # events named in one notification
REMEMBERED = timedelta(days=120)  # after the time it told: an event that is put off for longer counts as a new one


def _zone(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):  # unknown, malformed, or a folder of the time zone database
        return None


def create_reminder(
    session: Session, scope: Scope, *, topic: str, minutes: int, timezone: str = "UTC", note: str = ""
) -> UUID:
    """Tell the member ``minutes`` before each event of a topic. Times in the message are in ``timezone``."""
    _may_add_alert(session, scope)
    check_lead(Decimal(minutes))
    if _zone(timezone) is None:
        raise ValidationFailure("Unknown time zone", details={"timezone": timezone[:64]})
    if topic not in {row["key"] for row in topics(session, scope)}:
        raise ValidationFailure("The calendar has no such event", details={"topic": topic[:60]})
    same = select(AlertRule.id).where(
        AlertRule.tenant_id == scope.tenant_id,
        AlertRule.user_id == scope.user_id,
        AlertRule.topic == topic,
        AlertRule.threshold == minutes,
    )
    if session.scalar(same.limit(1)):
        raise Conflict("You already have this reminder")
    rule = AlertRule(
        tenant_id=scope.tenant_id,
        user_id=scope.user_id,
        condition=EVENT_CONDITION,
        topic=topic,
        threshold=Decimal(minutes),
        timezone=timezone,
        note=note,
    )
    return _add_alert(session, scope, rule)


def remind(session: Session, now: datetime | None = None) -> int:
    """Send the reminders that are due: one notification for each rule and moment.

    Runs every half a minute in a system session across tenants. When two rules of one member with the same notice
    find the same event, only the wider one tells about it.
    """
    now = now or utcnow()
    due_rules = select(AlertRule).where(AlertRule.active.is_(True), AlertRule.condition == EVENT_CONDITION)
    rules = session.scalars(due_rules.order_by(AlertRule.created_at).with_for_update(skip_locked=True)).all()
    if not rules:
        return 0
    leads = {rule.id: timedelta(minutes=int(rule.threshold)) for rule in rules}
    events = upcoming_events(session, now, now + max(leads.values()))
    sent = 0
    told: dict[tuple[UUID, UUID, Decimal], set[UUID]] = {}
    for rule in sorted(rules, key=lambda r: list(BROAD).index(r.topic) if r.topic in BROAD else len(BROAD)):
        due = [
            e
            for e in events
            if e.at <= now + leads[rule.id] and follows(rule.topic, event_topic=e.topic, major=e.major, region=e.region)
        ]
        before, marks = rule.reminded, {str(e.id): e.at.astimezone(UTC).isoformat() for e in due}
        new = [e for e in due if before.get(str(e.id)) != marks[str(e.id)]]
        recent = {key: at for key, at in before.items() if datetime.fromisoformat(at) > now - REMEMBERED}
        if (kept := recent | marks) != before:
            rule.reminded = kept
        if not new:
            continue
        rule.last_triggered_at = now
        known = told.setdefault((rule.tenant_id, rule.user_id, rule.threshold), set())
        unknown = [e for e in new if e.id not in known]
        known |= {e.id for e in new}
        for at, together in groupby(unknown, key=lambda e: e.at):
            group = list(together)
            title, body = _message(group, at, now, rule.timezone, moved=any(str(e.id) in before for e in group))
            notify(
                session,
                tenant_id=rule.tenant_id,
                user_id=rule.user_id,
                kind="alert",
                title=title,
                body=f"{body} {rule.note}".strip(),
                link="/app/calendar",
                meta={"rule_id": str(rule.id), "events": [str(e.id) for e in group]},
            )
            sent += 1
    return sent


def _message(
    events: Sequence[EventNews], at: datetime, now: datetime, timezone: str, *, moved: bool
) -> tuple[str, str]:
    """What is about to happen in one line, and when exactly, in the member's own time."""
    events = sorted(events, key=lambda e: not e.major)
    wait = _wait(at - now)
    more = f", and {len(events) - 1} more" if len(events) > 1 else ""
    title = f"{'New time, ' + wait if moved else wait[0].upper() + wait[1:]}: {events[0].title}{more}"
    local = at.astimezone(_zone(timezone) or UTC)
    about = "about " if any(e.usual_time for e in events) else ""
    when = f"{local:%A} {local.day} {local:%B}, {about}{local:%H:%M} ({timezone})"
    if len(events) == 1:
        detail = _detail(events[0])
        return title, f"{when}. {detail}." if detail else f"{when}."
    names = [f"{e.title}, {detail}" if (detail := _detail(e)) else e.title for e in events[:SHOWN]]
    if len(events) > SHOWN:
        names.append(f"and {len(events) - SHOWN} more")
    return title, f"{when}: {'; '.join(names)}."


def _detail(event: EventNews) -> str:
    return event.period or (_usd(event.offering) if event.offering else "")


def _wait(left: timedelta) -> str:
    minutes = max(1, ceil(left.total_seconds() / 60))
    size, unit = (1, "minute") if minutes < 60 else (60, "hour") if minutes < 48 * 60 else (1440, "day")
    count = round(minutes / size)
    return f"in {count} {unit}{'' if count == 1 else 's'}"
