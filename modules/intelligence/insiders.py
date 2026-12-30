"""Trades that directors, officers and large owners report in the shares of their own company (SEC Form 4).

A trade counts from the day it was filed, so a past date shows what an investor could have known then.
"""

from datetime import date, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from core.errors import ValidationFailure
from core.types import Scope, utcnow
from modules.datalab import access
from modules.datalab.schemas import EntityOut
from modules.processing import ENGINE_VERSION
from modules.processing import insiders as engine

MAX_COMPANIES = 100
MAX_DAYS = 1830
MAX_TRADES = 300  # listed in one answer; the totals always cover every trade


def _period(days: int, on: date | None) -> tuple[date, date]:
    today = utcnow().date()
    if on is not None and on > today:
        raise ValidationFailure("The date cannot be in the future")
    end = on or today
    return end - timedelta(days=days), end


def _company(entity: EntityOut, start: date) -> dict[str, Any]:
    return {
        "id": entity.id,
        "name": entity.name,
        "ticker": entity.ticker,
        "industry": entity.sector or entity.industry,
        "demonstration": bool(entity.meta.get("demonstration")),
        "covered_since": entity.insiders_since,
        # Filings before the first covered day were not read, so an earlier period is only partly known.
        "covered": entity.insiders_since is not None and entity.insiders_since <= start,
    }


def overview(session: Session, scope: Scope, *, days: int, on: date | None = None) -> dict[str, Any]:
    """Purchases and sales by insiders of every tracked company, and the latest trades among them."""
    start, end = _period(days, on)
    entities = access.find_entities(session, scope, tracked=True, limit=MAX_COMPANIES)
    lines, sources = access.insider_lines(session, scope, [e.id for e in entities], start=start, as_of=end)
    companies, latest = [], []
    for entity in entities:
        if entity.insiders_since is None:
            continue  # not read yet, or not a company that files with the SEC
        items = engine.trades(lines.get(entity.id, []))
        about = _company(entity, start)
        companies.append(
            {
                **about,
                **engine.summary(items),
                "last_filed": max((t["filed_on"] for t in items), default=None),
            }
        )
        named = {k: about[k] for k in ("id", "name", "ticker", "demonstration")}
        latest += [{**trade, "company": named} for trade in items if engine.counted(trade)]
    latest.sort(key=lambda t: (t["traded_on"], t["filed_at"]), reverse=True)
    return {
        "date": end,
        "since": start,
        "days": days,
        "engine_version": ENGINE_VERSION,
        "companies": companies,
        "latest": latest[:MAX_TRADES],
        "sources": sources,
    }


def company(session: Session, scope: Scope, entity_id: UUID, *, days: int, on: date | None = None) -> dict[str, Any]:
    """Every reported transaction of one company's insiders in the period, with totals by month and by person."""
    start, end = _period(days, on)
    entity = access.get_entity(session, scope, entity_id)
    lines, sources = access.insider_lines(session, scope, [entity.id], start=start, as_of=end)
    items = engine.trades(lines.get(entity.id, []))
    return {
        "company": _company(entity, start),
        "date": end,
        "since": start,
        "days": days,
        "engine_version": ENGINE_VERSION,
        "summary": engine.summary(items),
        "months": engine.by_month(items, start, end, entity.insiders_since),
        "people": engine.by_person(items),
        "trades": items[:MAX_TRADES],
        "trades_total": len(items),
        "sources": sources,
    }
