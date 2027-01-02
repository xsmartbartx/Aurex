"""U.S. Treasury auctions: announced ones and results (TreasuryDirect web API, JSON).

Terms: a work of the U.S. Government, in the public domain. A security has one row per auction; a reopening sells more
of an existing security under the same CUSIP, so the key of an auction is its CUSIP and day.

Two lists are read. ``search`` has every auction that was announced, with its results once it is over. ``upcoming``
also has the ones planned for the next week or two, whose size and closing time are still empty.
"""

import json
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.canonical import Batch, EventIn
from core.errors import ValidationFailure
from modules.integration.http import fetch

API = "https://www.treasurydirect.gov/TA_WS/securities/"
EASTERN = ZoneInfo("America/New_York")
DAY = "competitiveAuctionCloseDate"
ISSUED_TERMS = (2, 3, 5, 7, 10, 20, 30)  # years
# Usual closing times for competitive bids, for an auction that is planned but not yet announced.
USUAL_CLOSE = {"bill": time(11, 30), "cmb": time(11, 30), "frn": time(11, 30)}
NOTES_CLOSE = time(13, 0)
NAMES = {"bill": "Bill", "note": "Note", "bond": "Bond", "tips": "TIPS", "frn": "FRN"}
# What bidders compete on: the yield, for bills the discount rate, for floating rate notes the margin over the index.
RATES = (("yield", "highYield"), ("discount", "highRate"), ("margin", "highDiscountMargin"))
BIDDERS = {
    "indirect": "indirectBiddersCompetitiveParAwarded",
    "direct": "directBiddersCompetitiveParAwarded",
    "dealers": "primaryDealersCompetitiveParAwarded",
}


def _rows(path: str, params: dict[str, str]) -> list[dict[str, Any]]:
    try:
        rows = json.loads(fetch(API + path, params={**params, "format": "json"}, timeout=120.0))
    except ValueError as exc:
        raise ValidationFailure("Unexpected response format from TreasuryDirect") from exc
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValidationFailure("Unexpected response format from TreasuryDirect")
    return rows


def _number(row: dict[str, Any], name: str) -> float | None:
    text = row.get(name)
    if text in (None, ""):
        return None
    try:
        return float(text)
    except (TypeError, ValueError) as exc:
        raise ValidationFailure("Non-numeric figure in auction data", details={"field": name}) from exc


def _day(row: dict[str, Any], name: str) -> date | None:
    text = row.get(name)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except (TypeError, ValueError) as exc:
        raise ValidationFailure("Invalid date in auction data", details={"field": name}) from exc


def _security(row: dict[str, Any]) -> tuple[str, str, str]:
    """Group, key and name of the kind of security: ("note", "note-10y", "10-Year Note").

    A reopened 10-year note has 9 years and 10 or 11 months left; it is the same kind of security as a new one. Bills
    go by the time they have left, because a 13-week bill is often a 26-week bill sold again.
    """
    group = str(row.get("type", "")).lower()
    if row.get("cashManagementBill") == "Yes":
        group = "cmb"
    elif row.get("inflationProtected") == "Yes":
        group = "tips"
    elif row.get("floatingRate") == "Yes":
        group = "frn"
    term = str(row.get("securityTerm", ""))
    if group == "cmb":
        return group, "cmb", f"{term} cash management bill"
    if group not in NAMES:
        raise ValidationFailure("Unknown security type in auction data", details={"type": group[:40]})
    parts = {unit.lower(): int(n) for n, unit in re.findall(r"(\d+)-(Year|Month|Week|Day)", term)}
    if group == "bill":
        weeks = parts.get("week") or round(parts.get("day", 0) / 7) or 52 * parts.get("year", 0)
        if not weeks:
            raise ValidationFailure("Unknown term in auction data", details={"term": term[:40]})
        return group, f"bill-{weeks}w", f"{weeks}-Week Bill"
    left = parts.get("year", 0) + parts.get("month", 0) / 12
    years = next((y for y in ISSUED_TERMS if y >= left > 0), None)
    if years is None:
        raise ValidationFailure("Unknown term in auction data", details={"term": term[:40]})
    return group, f"{group}-{years}y", f"{years}-Year {NAMES[group]}"


def _close(row: dict[str, Any], group: str) -> tuple[time, bool]:
    """When bidding ends, and whether the Treasury has said so."""
    text = row.get("competitiveAuctionCloseTime")
    if not text:
        return USUAL_CLOSE.get(group, NOTES_CLOSE), False
    try:
        return datetime.strptime(text, "%I:%M %p").time(), True
    except (TypeError, ValueError) as exc:
        raise ValidationFailure("Invalid closing time in auction data") from exc


def _result(row: dict[str, Any]) -> dict[str, Any] | None:
    """Rate, demand and who bought. None until the result is out."""
    cover = _number(row, "bidToCoverRatio")
    if cover is None:
        return None
    kind, rate = next(((kind, r) for kind, name in RATES if (r := _number(row, name)) is not None), ("", None))
    if rate is None or not 0 < cover < 100 or not -5 < rate < 30:
        raise ValidationFailure("Impossible result in auction data", details={"cusip": str(row.get("cusip"))[:12]})
    # Shares of what competitive bidders got. They add up to 100, or are left out.
    sold = _number(row, "subtotalCompetitiveParAwardedInsideOfOfferingAmount")
    taken = {name: _number(row, source) for name, source in BIDDERS.items()}
    shares: dict[str, float | None] = dict.fromkeys(BIDDERS)
    if sold and None not in taken.values():
        rest = _number(row, "fimaCompetitiveParAwarded") or 0.0
        if abs(sum(taken.values()) + rest - sold) <= sold / 1000:  # type: ignore[arg-type]
            shares = {name: round(value / sold * 100, 2) for name, value in taken.items()}  # type: ignore[operator]
    return {
        "rate_kind": kind,
        "rate": rate,
        "investment_rate": _number(row, "investmentRate"),  # a bill's rate as a yield, to compare with notes
        "bid_to_cover": cover,
        **shares,
    }


def _event(row: dict[str, Any]) -> EventIn:
    cusip, day = str(row.get("cusip") or ""), _day(row, DAY)
    if not cusip or day is None:
        raise ValidationFailure("An auction without a CUSIP or a day")
    group, security, name = _security(row)
    close, announced = _close(row, group)
    reopening = row.get("reopening") == "Yes"
    dates = {key: _day(row, source) for key, source in (("issued", "issueDate"), ("matures", "maturityDate"))}
    return EventIn(
        key=f"{cusip}:{day.isoformat()}",
        kind="auction",
        title=f"{name} auction",
        scheduled_at=datetime.combine(day, close, EASTERN),
        meta={
            "region": "US",
            "major": group in ("note", "bond"),
            "group": group,
            "security": security,
            "name": name,
            "cusip": cusip,
            "term": str(row.get("securityTerm", ""))[:40],
            "reopening": reopening and group not in ("bill", "cmb"),  # most bills are; it says nothing there
            "offering": _number(row, "offeringAmount"),
            "usual_time": not announced,
            **{key: value.isoformat() if value else None for key, value in dates.items()},
            "result": _result(row),
            "url": "https://www.treasurydirect.gov/auctions/announcements-data-results/",
        },
    )


def fetch_auctions(config: dict[str, Any], since: date | None) -> Batch:
    """Auctions from ``start``, later only the last weeks, a year at a time, and the planned ones."""
    today = datetime.now(EASTERN).date()
    start = since or date.fromisoformat(config["start"])
    end = today + timedelta(days=90)
    rows: dict[tuple[Any, Any], dict[str, Any]] = {}
    planned = _rows("upcoming", {})
    while start <= end:
        until = min(end, start + timedelta(days=364))
        window = {"startDate": start.isoformat(), "endDate": until.isoformat(), "dateFieldName": DAY}
        found = _rows("search", window)
        rows |= {(row.get("cusip"), row.get(DAY)): row for row in found}
        start = until + timedelta(days=1)
    if not rows:
        raise ValidationFailure("TreasuryDirect returned no auctions")
    for row in planned:
        rows.setdefault((row.get("cusip"), row.get(DAY)), row)
    midnight = datetime.combine(today, time(0), EASTERN).astimezone(UTC)
    return Batch(events=[_event(row) for row in rows.values()], events_from=midnight)
