"""Alerts on company filings: a rule names a topic of ``core.filings``, or any, in one tracked company or in all."""

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core.errors import Conflict, ValidationFailure
from core.filings import TOPICS
from core.types import Scope, utcnow
from modules.datalab import access
from modules.datalab.news import FilingNews
from modules.markets.models import AlertRule
from modules.markets.service import ANY_FILING, FILING_CONDITION, _add_alert, _day, _may_add_alert, notify

SHOWN = 4  # filings named in one notification


def create(session: Session, scope: Scope, *, topic: str, entity_id: UUID | None, note: str = "") -> UUID:
    _may_add_alert(session, scope)
    if topic != ANY_FILING and topic not in TOPICS:
        raise ValidationFailure("Unknown topic", details={"allowed": [ANY_FILING, *TOPICS]})
    if entity_id is not None and access.get_entity(session, scope, entity_id).filings_since is None:
        raise ValidationFailure("Filings are not read for this company")
    same = select(AlertRule.id).where(
        AlertRule.tenant_id == scope.tenant_id,
        AlertRule.user_id == scope.user_id,
        AlertRule.condition == FILING_CONDITION,
        AlertRule.entity_id.is_not_distinct_from(entity_id),
        AlertRule.topic == topic,
    )
    if session.scalar(same.limit(1)):
        raise Conflict("You already have this alert")
    rule = AlertRule(
        tenant_id=scope.tenant_id,
        user_id=scope.user_id,
        entity_id=entity_id,
        condition=FILING_CONDITION,
        topic=topic,
        threshold=Decimal(0),
        note=note,
    )
    return _add_alert(session, scope, rule)


def evaluate(session: Session, news: Sequence[FilingNews]) -> int:
    """Check active rules against newly imported filings: one notification per rule and company.

    A rule sees the filings imported after it was set, and a member is told about a filing once. Runs in a system
    session across tenants. Each filing is handed over once, so there is no cooldown.
    """
    if not news:
        return 0
    now, fired = utcnow(), 0
    rules = session.scalars(
        select(AlertRule).where(
            AlertRule.active.is_(True),
            AlertRule.condition == FILING_CONDITION,
            or_(AlertRule.entity_id.is_(None), AlertRule.entity_id.in_([item.entity_id for item in news])),
        )
    ).all()
    widest_first = sorted(rules, key=lambda r: (r.topic != ANY_FILING, r.entity_id is not None, r.created_at))
    for item in news:
        told: dict[tuple[UUID, UUID], set[str]] = {}
        for rule in widest_first:
            if rule.entity_id is None and item.demonstration:
                continue  # fictional companies are watched only when chosen
            if rule.entity_id not in (None, item.entity_id):
                continue
            hits = [
                f
                for f in item.filings
                if item.arrived[f["accession"]] >= rule.created_at and rule.topic in (ANY_FILING, *f["topics"])
            ]
            if not hits:
                continue
            rule.last_triggered_at = now
            known = told.setdefault((rule.tenant_id, rule.user_id), set())
            new = [f for f in hits if f["accession"] not in known]
            if not new:
                continue
            known |= {f["accession"] for f in new}
            title, body = _message(item.company, new)
            notify(
                session,
                tenant_id=rule.tenant_id,
                user_id=rule.user_id,
                kind="alert",
                title=title[:200],
                body=f"{body} {rule.note}".strip(),
                link=f"/app/filings?company={item.entity_id}",
                meta={"rule_id": str(rule.id), "entity_id": str(item.entity_id)},
            )
            fired += 1
    return fired


def _message(company: str, filings: Sequence[dict[str, Any]]) -> tuple[str, str]:
    if len(filings) == 1:
        (filing,) = filings
        return f"{company}: {_what(filing)}", f"Form {filing['form']}, filed {_day(filing['filed_on'])}."
    names = [f"{_what(f)} (Form {f['form']}, {_day(f['filed_on'])})" for f in filings[:SHOWN]]
    if len(filings) > SHOWN:
        names.append(f"and {len(filings) - SHOWN} more")
    return f"{company}: {len(filings)} new filings", "; ".join(names) + "."


def _what(filing: dict[str, Any]) -> str:
    if filing["holder"] and filing["percent"] is not None:
        return f"{filing['holder']} reports {float(filing['percent']):.4g}% of the shares"
    return filing["what"]
