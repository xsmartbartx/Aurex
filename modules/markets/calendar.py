"""What is coming up: interest rate decisions, releases of official statistics and U.S. Treasury auctions with results.

Dates are the publishers' own and can move. Next to the next release of a figure that AUREX stores stands its latest
value, so the reader sees what the release will be compared with.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy.orm import Session

from core.errors import AurexError, NotFound, ValidationFailure
from core.types import Scope, utcnow
from modules.datalab import access
from modules.datalab.schemas import EventOut, Provenance
from modules.markets.service import MACRO_AREAS, MACRO_INDICATORS, MACRO_LOOKBACK_DAYS, _macro_code
from modules.processing import ENGINE_VERSION
from modules.processing.auctions import RECENT, recent_average

KINDS = ("policy", "release", "auction", "filing", "earnings")
REGIONS = {"US": "United States", "EA": "Euro area"}
AUCTIONS = "us-treasury-auctions"
SOURCES = (
    "fed-calendar",
    "ecb-calendar",
    "bls-calendar",
    "bea-calendar",
    "census-calendar",
    "eurostat-calendar",
    AUCTIONS,
)
DEPOSIT_RATE = {"key": "deposit-rate", "name": "Deposit facility rate", "frequency": "D", "code": "ECB:DFR"}
MAX_EVENTS = 1000
MAX_YEARS = 30
# Long enough for six earlier auctions of the rarest security, the 30-year TIPS, which is sold twice a year.
COMPARE_DAYS = 1250


def latest_value(
    session: Session,
    scope: Scope,
    ref: str,
    *,
    as_of: datetime | None = None,
    channel: access.Channel | None = None,
) -> tuple[dict[str, Any], Provenance] | None:
    """The last known value of an "indicator:area", or None when AUREX does not store it or the plan leaves it out."""
    key, _, area = ref.partition(":")
    item: dict[str, Any] = DEPOSIT_RATE
    if key == DEPOSIT_RATE["key"]:
        code = DEPOSIT_RATE["code"]
    else:
        item = next(i for i in MACRO_INDICATORS if i["key"] == key)
        code = _macro_code(item, area, next(source for prefix, _, source in MACRO_AREAS if prefix == area))
    try:
        start = (as_of or utcnow()).date() - timedelta(days=MACRO_LOOKBACK_DAYS)
        data = access.series_data(session, scope, code, start=start, as_of=as_of, channel=channel)
    except AurexError:
        return None
    if not data.points:
        return None
    last = data.points[-1]
    value = {"name": item["name"], "value": last.v, "date": last.t.date(), "frequency": item["frequency"]}
    return value, data.provenance


def agenda(
    session: Session,
    scope: Scope,
    *,
    days_back: int = 30,
    days_ahead: int = 30,
    kinds: Sequence[str] = (),
    regions: Sequence[str] = (),
    major: bool = False,
) -> dict[str, Any]:
    """Events of the last and the next days, oldest first."""
    if unknown := set(kinds) - set(KINDS):
        raise ValidationFailure("Unknown kind of event", details={"unknown": sorted(unknown), "allowed": list(KINDS)})
    if unknown := set(regions) - set(REGIONS):
        raise ValidationFailure("Unknown region", details={"unknown": sorted(unknown), "allowed": list(REGIONS)})
    now = utcnow()
    events = access.calendar(
        session,
        scope,
        start=now - timedelta(days=days_back),
        end=now + timedelta(days=days_ahead),
        kinds=kinds,
        regions=regions,
        major=major,
        limit=MAX_EVENTS + 1,
    )
    items, compared = [], set()
    for event in events[:MAX_EVENTS]:
        item = event.model_dump()
        ref = event.meta.get("latest")
        item["latest"] = None
        if ref and event.scheduled_at > now and (event.title, ref) not in compared:
            compared.add((event.title, ref))  # only the next release continues from the latest value
            latest = latest_value(session, scope, ref)
            item["latest"] = latest[0] if latest else None
        items.append(item)
    return {
        "as_of": now,
        "items": items,
        "truncated": len(events) > MAX_EVENTS,
        "sources": [
            {"provenance": source.provenance, "until": source.until}
            for source in access.calendar_sources(session, scope, SOURCES)
        ],
    }


# --- Treasury auctions ----------------------------------------------------------------------------

_COMPARED = ("bid_to_cover", "indirect")


def _results(events: Sequence[EventOut]) -> list[dict[str, Any]]:
    """Finished auctions, oldest first, each against the six before it of the same kind of security."""
    by_security: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for event in events:
        result = event.meta.get("result")
        if event.kind != "auction" or not result:
            continue
        by_security[event.meta["security"]].append(
            {
                "id": event.id,
                "at": event.scheduled_at,
                **{k: event.meta[k] for k in ("security", "name", "group", "cusip", "term", "reopening", "offering")},
                "matures": event.meta["matures"],
                **result,
            }
        )
    for security, rows in by_security.items():
        for name in _COMPARED:
            # Cash management bills run from days to months, so the ones before say little about the next.
            usual = [None] * len(rows) if security == "cmb" else recent_average([row[name] for row in rows])
            for row, average in zip(rows, usual, strict=True):
                row[f"{name}_usual"] = average
    return sorted((row for rows in by_security.values() for row in rows), key=lambda row: row["at"])


def auctions(session: Session, scope: Scope, *, days: int = 60, now: datetime | None = None) -> dict[str, Any]:
    """Results of the last days, newest first, and the securities that have a history."""
    now = now or utcnow()
    since = now - timedelta(days=days)
    start = since - timedelta(days=COMPARE_DAYS)
    results = _results(access.calendar(session, scope, start=start, end=now, kinds=["auction"], limit=5000))
    latest = {row["security"]: row for row in results}
    return {
        "as_of": now,
        "engine_version": ENGINE_VERSION,
        "compared_with": RECENT,
        "results": [row for row in reversed(results) if row["at"] >= since],
        "securities": [
            {"key": key, "name": "Cash management bills" if key == "cmb" else row["name"], "group": row["group"]}
            for key, row in sorted(latest.items(), key=lambda pair: _order(pair[0]))
        ],
        "sources": [source.provenance for source in access.calendar_sources(session, scope, [AUCTIONS])],
    }


def _order(security: str) -> tuple[int, int]:
    """Bills, notes, bonds, TIPS, floating rate notes; the short ones first."""
    group, _, term = security.partition("-")
    return ("bill", "note", "bond", "tips", "frn", "cmb").index(group), int(term[:-1] or 0) if term else 0


def auction_history(session: Session, scope: Scope, security: str, *, years: int = 5) -> dict[str, Any]:
    """Every auction of one kind of security in the last years, oldest first."""
    if not 1 <= years <= MAX_YEARS:
        raise ValidationFailure(f"Choose 1 to {MAX_YEARS} years")
    today = utcnow().date()
    start = datetime.combine(today - timedelta(days=round(years * 365.25)), time(0), UTC)
    found = access.calendar(
        session,
        scope,
        start=start - timedelta(days=COMPARE_DAYS),
        end=utcnow(),
        kinds=["auction"],
        security=security,
        limit=5000,
    )
    rows = _results(found)
    if not rows:
        raise NotFound("No auctions of this security", details={"security": security})
    return {
        "security": security,
        "name": "Cash management bills" if security == "cmb" else rows[-1]["name"],
        "rate_kind": rows[-1]["rate_kind"],
        "engine_version": ENGINE_VERSION,
        "points": [_point(row) for row in rows if row["at"] >= start],
        "sources": [source.provenance for source in access.calendar_sources(session, scope, [AUCTIONS])],
    }


def _point(row: dict[str, Any]) -> dict[str, Any]:
    day: date = row["at"].date()
    return {"t": day, **{k: row[k] for k in ("rate", "bid_to_cover", "indirect", "offering", "reopening")}}
