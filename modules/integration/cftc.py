"""U.S. Commodity Futures Trading Commission connector: Commitments of Traders, futures only (Socrata API, JSON).

Terms: government information in the public domain; the CFTC asks to be acknowledged and its seal is not used.
The report states, for each futures market, how many contracts large speculators (non-commercial traders), hedgers
(commercial traders) and small traders held at the close of a day.

That day was a Tuesday, with publication on Friday, until December 2026; since then there are two reports a week.
Nothing here assumes a rhythm: days come from the rows. The API also says when a row was written, which is when the
report was published. That holds from September 2022; for older reports the time is a late estimate.
"""

import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from core.canonical import Batch, InstrumentIn, ObservationIn, SeriesIn
from core.errors import ValidationFailure
from core.types import InstrumentType, QualityStatus
from modules.integration.http import fetch

URL = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"  # legacy report, futures only
PAGE = 10_000
RELEASE = time(20, 30, tzinfo=UTC)  # 3:30 p.m. Eastern in winter, an hour earlier in summer
# A row written later than this after its day was reloaded in bulk or corrected, not first published then.
# The longest real delay in the API's history is 50 days (the shutdown of October and November 2025).
LATEST_RELEASE = timedelta(days=60)

DAY, WRITTEN, MARKET = "report_date_as_yyyy_mm_dd", ":updated_at", "cftc_contract_market_code"
OPEN_INTEREST = "open_interest_all"
SPEC_LONG, SPEC_SHORT, SPREAD = (  # "postions" is the API's spelling
    "noncomm_positions_long_all",
    "noncomm_positions_short_all",
    "noncomm_postions_spread_all",
)
HEDGE_LONG, HEDGE_SHORT = "comm_positions_long_all", "comm_positions_short_all"
SMALL_LONG, SMALL_SHORT = "nonrept_positions_long_all", "nonrept_positions_short_all"
FIGURES = (OPEN_INTEREST, SPEC_LONG, SPEC_SHORT, SPREAD, HEDGE_LONG, HEDGE_SHORT, SMALL_LONG, SMALL_SHORT)

# Stored per market. NET is long minus short of the large speculators, the figure alerts and charts use.
MEASURES = {
    "NET": "net position of large speculators",
    "OI": "open interest",
    "SPEC_LONG": "long positions of large speculators",
    "SPEC_SHORT": "short positions of large speculators",
    "HEDGE_LONG": "long positions of hedgers",
    "HEDGE_SHORT": "short positions of hedgers",
}

# Reports held back by the shutdown of October 2013. The CFTC announced a day for the first one only (release 6745-13)
# and issued the others as they got ready: on the days its archive gives as "Updated". That is the day of publication
# in every report since September 2022, late ones included, except in a week with a holiday, which these were not.
LATE_IN_2013 = {
    date(2013, 10, 1): date(2013, 10, 25),
    date(2013, 10, 8): date(2013, 10, 28),
    date(2013, 10, 15): date(2013, 10, 30),
    date(2013, 10, 22): date(2013, 11, 1),
    date(2013, 10, 29): date(2013, 11, 6),
}


def series_code(key: str, measure: str) -> str:
    return f"CFTC:{key}:{measure}"


def published(day: date, written: datetime | None) -> datetime:
    """When the report for ``day`` came out: the API's own time, or an estimate that is not too early."""
    if written is not None and timedelta(0) <= written.date() - day <= LATEST_RELEASE:
        return written
    # Reports held back by the shutdown of 2018-2019 came out on Fridays and Tuesdays from 1 February 2019
    # (CFTC release 7864-19). The first was for Monday 24 December, the others for each Tuesday or New Year's Eve.
    if date(2018, 12, 24) <= day <= date(2019, 2, 26):
        order = round((day - date(2018, 12, 25)).days / 7)
        return datetime.combine(date(2019, 2, 1) + timedelta(days=7 * (order // 2) + 4 * (order % 2)), RELEASE)
    if day in LATE_IN_2013:
        return datetime.combine(LATE_IN_2013[day], RELEASE)
    return datetime.combine(day + timedelta(days=6), RELEASE)  # Friday, or Monday when the week has a holiday


def _page(markets: list[str], since: date, offset: int) -> list[dict[str, Any]]:
    chosen = ",".join(f"'{code}'" for code in markets)
    params = {
        "$select": ",".join((MARKET, DAY, WRITTEN, *FIGURES)),
        "$where": f"{MARKET} in({chosen}) AND {DAY} >= '{since.isoformat()}T00:00:00.000'",
        "$order": f"{DAY},{MARKET}",
        "$limit": str(PAGE),
        "$offset": str(offset),
    }
    try:
        rows = json.loads(fetch(URL, params=params, timeout=120.0))
    except ValueError as exc:
        raise ValidationFailure("Unexpected response format from the CFTC") from exc
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValidationFailure("Unexpected response format from the CFTC")
    return rows


def _figures(row: dict[str, Any]) -> dict[str, Decimal]:
    try:
        values = {name: Decimal(row[name]) for name in FIGURES}
    except (KeyError, TypeError, InvalidOperation) as exc:
        raise ValidationFailure("Missing or non-numeric figure in CFTC data", details={"day": row.get(DAY)}) from exc
    if any(not v.is_finite() or v < 0 for v in values.values()):
        raise ValidationFailure("Impossible figure in CFTC data", details={"day": row.get(DAY)})
    return values


def _adds_up(v: dict[str, Decimal]) -> bool:
    """Every contract has a holder on each side: both sides equal the open interest."""
    long = v[SPEC_LONG] + v[SPREAD] + v[HEDGE_LONG] + v[SMALL_LONG]
    short = v[SPEC_SHORT] + v[SPREAD] + v[HEDGE_SHORT] + v[SMALL_SHORT]
    return long == short == v[OPEN_INTEREST]


def fetch_positions(config: dict[str, Any], since: date | None) -> Batch:
    """Positions in the configured ``contracts``. Each has a key, the CFTC market code, a name and, when the market
    code meant something else before, the first day to read."""
    contracts: list[dict[str, Any]] = config["contracts"]
    by_market = {c["market"]: c for c in contracts}
    batch = Batch()
    for contract in contracts:
        key, name = contract["key"], contract["name"]
        batch.instruments.append(
            InstrumentIn(
                symbol=f"COT.{key}",
                name=f"{name} futures: net speculative position",
                type=InstrumentType.POSITIONING,
                venue="CFTC",
                external_ids={"cftc": contract["market"]},
            )
        )
        for measure, label in MEASURES.items():
            batch.series.append(
                SeriesIn(
                    code=series_code(key, measure),
                    name=f"{name} futures: {label}",
                    kind="position",
                    unit="contracts",
                    frequency="W",
                    instrument_symbol=f"COT.{key}" if measure == "NET" else None,
                )
            )

    loaded = config.get("loaded_series")
    if loaded is not None and not {series_code(c["key"], "NET") for c in contracts} <= loaded:
        since = None  # a market added later loads its full history
    start = since or date.fromisoformat(config["start"])
    offset, seen = 0, 0
    while True:
        rows = _page(list(by_market), start, offset)
        for row in rows:
            contract = by_market.get(str(row.get(MARKET, "")).strip())
            try:
                day = date.fromisoformat(row[DAY][:10])
                written = datetime.fromisoformat(row[WRITTEN]) if row.get(WRITTEN) else None
            except (KeyError, TypeError, ValueError) as exc:
                raise ValidationFailure("Invalid date in CFTC data") from exc
            if contract is None or (written is not None and written.tzinfo is None):
                raise ValidationFailure("Unexpected row in CFTC data", details={"day": day.isoformat()})
            seen += 1
            if day < date.fromisoformat(contract.get("start", config["start"])):
                continue
            v = _figures(row)
            stored = {
                "NET": v[SPEC_LONG] - v[SPEC_SHORT],
                "OI": v[OPEN_INTEREST],
                "SPEC_LONG": v[SPEC_LONG],
                "SPEC_SHORT": v[SPEC_SHORT],
                "HEDGE_LONG": v[HEDGE_LONG],
                "HEDGE_SHORT": v[HEDGE_SHORT],
            }
            quality = None if _adds_up(v) else QualityStatus.SUSPECT
            for measure, value in stored.items():
                batch.observations.append(
                    ObservationIn(
                        series_code=series_code(contract["key"], measure),
                        ref_time=datetime.combine(day, time(0, tzinfo=UTC)),
                        value=value,
                        known_at=published(day, written),
                        quality=quality,
                    )
                )
        offset += PAGE
        if len(rows) < PAGE:
            break
    if not seen:
        raise ValidationFailure("The CFTC returned no report")
    return batch
