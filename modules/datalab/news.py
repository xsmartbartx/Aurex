"""What alerts look at: what an import brought that they have not seen yet, and the events that come next."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from core.types import utcnow
from modules.datalab.access import (
    FOLLOWED_KINDS,
    company_filing,
    company_filing_columns,
    event_topic,
    insider_columns,
    insider_line,
)
from modules.datalab.models import CalendarEvent, CompanyFiling, Dataset, Entity, InsiderFiling, InsiderTransaction

# The first import of a company brings a year of filings. Only these many days of them are news.
NEWS_DAYS = 14


@dataclass(frozen=True)
class InsiderNews:
    """New insider filings of one company, with the lines around them that tell a repeated block from a new one."""

    entity_id: UUID
    company: str
    demonstration: bool
    arrived: dict[str, datetime]  # accession number -> when it was imported
    lines: list[dict[str, Any]]


def take_insider_news(session: Session) -> list[InsiderNews]:
    """Insider filings imported since the last call. Each one is handed out once: it is marked in the caller's
    transaction, so a failure before the notifications are stored leaves it for the next call."""
    taken = session.execute(
        update(InsiderFiling)
        .where(InsiderFiling.alerts_checked_at.is_(None))
        .values(alerts_checked_at=func.now())
        .returning(
            InsiderFiling.entity_id,
            InsiderFiling.accession,
            InsiderFiling.ingested_at,
            InsiderFiling.filed_on,
            InsiderFiling.about_company,
        )
    ).all()
    oldest = utcnow().date() - timedelta(days=NEWS_DAYS)
    arrived: dict[UUID, dict[str, datetime]] = {}
    for row in taken:
        if row.about_company and row.filed_on >= oldest:
            arrived.setdefault(row.entity_id, {})[row.accession] = row.ingested_at
    news = []
    for entity in session.scalars(select(Entity).where(Entity.id.in_(arrived)).order_by(Entity.name)):
        new = arrived[entity.id]
        of_company = (InsiderFiling.entity_id == entity.id, InsiderFiling.about_company.is_(True))
        lines = select(*insider_columns()).join(InsiderTransaction, InsiderTransaction.filing_id == InsiderFiling.id)
        first = (
            select(func.min(InsiderTransaction.traded_on))
            .join(InsiderFiling, InsiderTransaction.filing_id == InsiderFiling.id)
            .where(*of_company, InsiderFiling.accession.in_(new))
            .scalar_subquery()
        )
        rows = session.execute(lines.where(*of_company, InsiderTransaction.traded_on >= first))
        news.append(
            InsiderNews(
                entity_id=entity.id,
                company=entity.ticker or entity.name,
                demonstration=bool(entity.meta.get("demonstration")),
                arrived=new,
                lines=[insider_line(row) for row in rows],
            )
        )
    return news


@dataclass(frozen=True)
class FilingNews:
    """New filings of one company, the latest first."""

    entity_id: UUID
    company: str
    demonstration: bool
    arrived: dict[str, datetime]  # accession number -> when it was imported
    filings: list[dict[str, Any]]


def take_filing_news(session: Session) -> list[FilingNews]:
    """Company filings imported since the last call, each handed out once, as for insiders."""
    taken = session.execute(
        update(CompanyFiling)
        .where(CompanyFiling.alerts_checked_at.is_(None))
        .values(alerts_checked_at=func.now())
        .returning(CompanyFiling.entity_id, CompanyFiling.ingested_at, *company_filing_columns())
    ).all()
    oldest = utcnow().date() - timedelta(days=NEWS_DAYS)
    found: dict[UUID, list[tuple[datetime, dict[str, Any]]]] = {}
    for entity_id, ingested_at, *values in taken:
        filing = company_filing(values)
        if filing["filed_on"] >= oldest:
            found.setdefault(entity_id, []).append((ingested_at, filing))
    return [
        FilingNews(
            entity_id=entity.id,
            company=entity.ticker or entity.name,
            demonstration=bool(entity.meta.get("demonstration")),
            arrived={filing["accession"]: at for at, filing in found[entity.id]},
            filings=sorted((f for _, f in found[entity.id]), key=lambda f: f["filed_at"], reverse=True),
        )
        for entity in session.scalars(select(Entity).where(Entity.id.in_(found)).order_by(Entity.name))
    ]


@dataclass(frozen=True)
class EventNews:
    """An event of the calendar that is about to happen."""

    id: UUID
    topic: str | None
    title: str
    at: datetime
    major: bool
    region: str | None
    period: str
    offering: float | None  # size of an auction
    usual_time: bool  # the publisher has not said the time yet


def upcoming_events(session: Session, start: datetime, end: datetime) -> list[EventNews]:
    """Decisions, releases and auctions after ``start`` and until ``end``, oldest first, for every tenant."""
    rows = session.scalars(
        select(CalendarEvent)
        .join(Dataset, CalendarEvent.dataset_id == Dataset.id)
        .where(
            Dataset.tenant_id.is_(None),
            CalendarEvent.kind.in_(FOLLOWED_KINDS),
            CalendarEvent.scheduled_at > start,
            CalendarEvent.scheduled_at <= end,
        )
        .order_by(CalendarEvent.scheduled_at, CalendarEvent.title)
    )
    return [
        EventNews(
            id=row.id,
            topic=event_topic(row.kind, row.key, row.meta),
            title=row.title,
            at=row.scheduled_at,
            major=bool(row.meta.get("major")),
            region=row.meta.get("region"),
            period=row.meta.get("period") or "",
            offering=row.meta.get("offering"),
            usual_time=bool(row.meta.get("usual_time")),
        )
        for row in rows
    ]
