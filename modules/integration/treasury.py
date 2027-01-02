"""U.S. Department of the Treasury connector: daily Treasury par yield curve rates (CSV).

Terms: a work of the U.S. Government, in the public domain (17 U.S.C. 105). Rates are shown unmodified; the
source is cited. The columns published vary by year (the 20-year bond was not issued in 1987-1993, the 30-year
in 2002-2006, the 1.5-month bill only since 2025), so columns are read by name.
"""

import csv
import io
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from core.canonical import Batch, InstrumentIn, ObservationIn, SeriesIn
from core.errors import ProviderError, ValidationFailure
from core.types import InstrumentType, utcnow
from modules.integration.http import fetch

BASE = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv"
# Rates are published after the close, by 6:00 p.m. Eastern time: 23:00 UTC in winter, 22:00 in summer.
PUBLICATION_TIME = time(23, 0, tzinfo=UTC)
# The file of a year appears with the rates of its first business day, which is 4 January at the latest. Until two days
# later its absence is not a fault.
YEAR_FILE_DUE = 6


def _csv(year: str) -> list[dict[str, str]]:
    params = {"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "page": "", "_format": "csv"}
    raw = fetch(f"{BASE}/{year}/all", params=params, timeout=120.0)
    text = raw.decode("utf-8-sig", errors="strict")
    if not text.startswith("Date,"):
        raise ValidationFailure("Unexpected response format from the U.S. Treasury")
    return list(csv.DictReader(io.StringIO(text)))


def _day(value: str) -> date:
    try:
        return datetime.strptime(value, "%m/%d/%Y").date()
    except ValueError as exc:
        raise ValidationFailure("Invalid date in Treasury data", details={"date": value[:12]}) from exc


def fetch_yields(config: dict[str, Any], since: date | None) -> Batch:
    """Par yields for the configured maturities. ``tenors`` maps a published column to a maturity code."""
    tenors: dict[str, str] = config["tenors"]
    batch = Batch()
    for column, tenor in tenors.items():
        symbol, name = f"UST{tenor}", f"U.S. Treasury par yield, {tenor.replace('M', '-month').replace('Y', '-year')}"
        batch.instruments.append(
            InstrumentIn(
                symbol=symbol,
                name=name,
                type=InstrumentType.RATE,
                currency="USD",
                venue="U.S. Treasury",
                external_ids={"treasury": column},
            )
        )
        batch.series.append(
            SeriesIn(
                code=f"UST:PAR:{tenor}",
                name=name,
                kind="yield",
                unit="percent",
                currency="USD",
                frequency="B",
                instrument_symbol=symbol,
            )
        )

    # The whole history in one request on the first run; afterwards the years the overlap window covers.
    loaded = config.get("loaded_series")
    if loaded is not None and not {f"UST:PAR:{t}" for t in tenors.values()} <= loaded:
        since = None  # a maturity added later loads its full history
    today = utcnow().date()
    years = ["all"] if since is None else [str(y) for y in range(since.year, today.year + 1)]
    for year in years:
        try:
            rows = _csv(year)
        except ProviderError as exc:
            new = year == str(today.year) and year != years[0] and today <= date(today.year, 1, YEAR_FILE_DUE)
            if new and exc.code == "provider_not_found":
                continue
            raise
        if rows and not set(tenors) & set(rows[0]):
            raise ValidationFailure("Treasury data has none of the configured maturities")
        for row in rows:
            day = _day(row.get("Date", ""))
            if since and day < since:
                continue
            known = datetime.combine(day, PUBLICATION_TIME)
            for column, tenor in tenors.items():
                raw = (row.get(column) or "").strip()
                if raw == "":
                    continue  # not published that day (or the maturity was not issued then)
                try:
                    value = Decimal(raw)
                except InvalidOperation as exc:
                    raise ValidationFailure("Non-numeric value in Treasury data", details={"column": column}) from exc
                batch.observations.append(
                    ObservationIn(
                        series_code=f"UST:PAR:{tenor}",
                        ref_time=datetime.combine(day, time(0, tzinfo=UTC)),
                        value=value,
                        known_at=known,
                    )
                )
    return batch
