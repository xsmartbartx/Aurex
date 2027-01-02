"""What tracked companies report to the SEC, by event, and who reports a large stake in them.

A filing counts from the day it was filed, so a past date shows what was known then.
"""

from collections import Counter
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from core.errors import ValidationFailure
from core.filings import TOPICS
from core.types import Scope, utcnow
from modules.datalab import access
from modules.datalab.schemas import EntityOut
from modules.intelligence.insiders import MAX_COMPANIES
from modules.processing import filings as engine

MAX_LISTED = 300
RESULTS_AHEAD = 60  # days in which a company that published results a year ago is listed
DAYS_BACK = 1100  # as far as filings are read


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
        "covered_since": entity.filings_since,
        "covered": entity.filings_since is not None and entity.filings_since <= start,
    }


def _check_topic(topic: str | None) -> None:
    if topic is not None and topic not in TOPICS:
        raise ValidationFailure("Unknown topic", details={"allowed": list(TOPICS)})


def _results(rows: list[dict[str, Any]], end: date) -> dict[str, Any]:
    """When a company published results last, and when a year ago at this time. Neither is a forecast."""
    return {
        "last": next((f["filed_on"] for f in rows), None),
        "a_year_ago": engine.results_a_year_ago(rows, end, ahead=RESULTS_AHEAD),
    }


def _topic_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(topic for row in rows for topic in row["topics"]))


def overview(
    session: Session, scope: Scope, *, days: int, topic: str | None = None, on: date | None = None
) -> dict[str, Any]:
    """Filings of every tracked company in the period, the latest first, and how many each has of each topic."""
    _check_topic(topic)
    start, end = _period(days, on)
    entities = [
        e
        for e in access.find_entities(session, scope, tracked=True, limit=MAX_COMPANIES)
        if e.filings_since is not None
    ]
    ids = [e.id for e in entities]
    found, sources = access.company_filings(session, scope, ids, start=start, as_of=end)
    results, _ = access.company_filings(
        session, scope, ids, start=end - timedelta(days=400), as_of=end, topic="results"
    )
    companies, listed = [], []
    for entity in entities:
        rows = found.get(entity.id, [])
        about = _company(entity, start)
        companies.append(
            {
                **about,
                "filings": len(rows),
                "topics": _topic_counts(rows),
                "last_filed": rows[0]["filed_on"] if rows else None,
                "results": _results(results.get(entity.id, []), end),
            }
        )
        named = {k: about[k] for k in ("id", "name", "ticker", "demonstration")}
        listed += [{**row, "company": named} for row in rows if topic is None or topic in row["topics"]]
    listed.sort(key=lambda f: f["filed_at"], reverse=True)
    return {
        "date": end,
        "since": start,
        "days": days,
        "topics": [{"key": key, "name": name} for key, name in TOPICS.items()],
        "companies": companies,
        "filings": listed[:MAX_LISTED],
        "filings_total": len(listed),
        "sources": sources,
    }


def company(
    session: Session, scope: Scope, entity_id: UUID, *, days: int, topic: str | None = None, on: date | None = None
) -> dict[str, Any]:
    """One company's filings in the period, its large owners and the days of its results."""
    _check_topic(topic)
    start, end = _period(days, on)
    entity = access.get_entity(session, scope, entity_id)
    whole, sources = access.company_filings(
        session, scope, [entity.id], start=min(start, end - timedelta(days=DAYS_BACK)), as_of=end
    )
    every = whole.get(entity.id, [])
    rows = [f for f in every if f["filed_on"] >= start]
    listed = [f for f in rows if topic is None or topic in f["topics"]]
    results = [f for f in every if "results" in f["topics"]]
    return {
        "company": _company(entity, start),
        "date": end,
        "since": start,
        "days": days,
        "topics": [{"key": key, "name": name} for key, name in TOPICS.items()],
        "counts": _topic_counts(rows),
        "filings": listed[:MAX_LISTED],
        "filings_total": len(listed),
        "owners": engine.owners(every),
        "results": _results(results, end) | {"days": [f["filed_on"] for f in results][:12]},
        "sources": sources,
    }
