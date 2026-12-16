"""Eurostat connector: the dissemination API (SDMX 2.1, SDMX-CSV) for European macroeconomic indicators.

Terms: free reuse, including commercial, with the source cited (Commission Decision 2011/833/EU, CC BY 4.0).
Statistics are shown unmodified. Figures are revised, which the versioned store records.
"""

import csv
import io
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from core.canonical import Batch, InstrumentIn, ObservationIn, SeriesIn
from core.errors import ValidationFailure
from core.types import InstrumentType, QualityStatus
from modules.integration.ecb import parse_period
from modules.integration.http import fetch
from modules.validation import Lenient, validate

BASE = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data"

# Eurostat states a release calendar but no publication time per value. These estimates are later than the
# usual releases (HICP about 17 days after the month, unemployment about 30, GDP 45-65 days after the quarter),
# so point-in-time reads never see a value before it was published. Storage caps an estimate at the moment the
# value is stored, so a value fetched as soon as it appears counts as known from then.
PUBLICATION_LAG = {"M": timedelta(days=60), "Q": timedelta(days=100), "A": timedelta(days=200)}

# Eurostat flags that change how far a value can be trusted: u low reliability; e estimated, p provisional and
# s Eurostat estimate. Others (b break in series, d definition differs) describe the series, not the value.
_SUSPECT = frozenset("u")
_ESTIMATED = frozenset("eps")


class _Row(Lenient):
    geo: str
    TIME_PERIOD: str
    OBS_VALUE: str
    OBS_FLAG: str = ""


def _rows(dataset: str, key: str, start: date) -> list[_Row]:
    raw = fetch(
        f"{BASE}/{dataset}/{key}", params={"format": "SDMX-CSV", "startPeriod": start.isoformat()}, timeout=120.0
    )
    text = raw.decode("utf-8-sig", errors="strict")
    if not text.startswith("DATAFLOW,"):
        raise ValidationFailure("Unexpected response format from Eurostat")
    return [validate(_Row, row, what="Eurostat observation") for row in csv.DictReader(io.StringIO(text))]


def _observation(code: str, row: _Row, frequency: str) -> ObservationIn | None:
    if row.OBS_VALUE == "":
        return None  # confidential or not available; the gap is counted by the quality rules
    try:
        value = Decimal(row.OBS_VALUE)
    except InvalidOperation as exc:
        raise ValidationFailure("Non-numeric value in provider data", details={"series": code}) from exc
    flags = set(row.OBS_FLAG.strip().lower())
    quality = QualityStatus.SUSPECT if flags & _SUSPECT else QualityStatus.ESTIMATED if flags & _ESTIMATED else None
    ref = datetime.combine(parse_period(row.TIME_PERIOD), time(0, tzinfo=UTC))
    return ObservationIn(
        series_code=code,
        ref_time=ref,
        value=value,
        known_at=ref + PUBLICATION_LAG.get(frequency, timedelta(days=60)),
        quality=quality,
    )


def fetch_indicators(config: dict[str, Any], since: date | None) -> Batch:
    """Configured indicators for configured areas, one request per indicator.

    Config: ``areas`` maps a Eurostat geo code to ``[symbol prefix, name]``; each of ``indicators`` has dataset,
    dimensions (the key parts before geo), code, symbol, name, unit and frequency. ``{area}`` in a name is replaced.
    """
    areas: dict[str, list[str]] = config["areas"]
    start = since or date.fromisoformat(config.get("start", "2000-01-01"))
    batch = Batch()
    for item in config["indicators"]:
        frequency = item["frequency"]
        for geo, (prefix, area) in areas.items():
            code, symbol, name = (
                f"ESTAT:{item['code']}:{prefix}",
                f"{prefix}.{item['symbol']}",
                item["name"].format(area=area),
            )
            batch.instruments.append(
                InstrumentIn(
                    symbol=symbol,
                    name=name,
                    type=InstrumentType.MACRO,
                    venue="Eurostat",
                    external_ids={"eurostat": f"{item['dataset']}/{item['dimensions']}.{geo}"},
                )
            )
            batch.series.append(
                SeriesIn(
                    code=code, name=name, kind="macro", unit=item["unit"], frequency=frequency, instrument_symbol=symbol
                )
            )
        codes = {f"ESTAT:{item['code']}:{prefix}" for prefix, _ in areas.values()}
        loaded = config.get("loaded_series")
        first_load = loaded is not None and not codes <= loaded  # an indicator or area added later
        begin = date.fromisoformat(config.get("start", "2000-01-01")) if first_load else start
        for row in _rows(item["dataset"], f"{item['dimensions']}.{'+'.join(areas)}", begin):
            if row.geo not in areas:
                raise ValidationFailure(
                    "Eurostat returned an area that was not requested", details={"geo": row.geo[:20]}
                )
            if obs := _observation(f"ESTAT:{item['code']}:{areas[row.geo][0]}", row, frequency):
                batch.observations.append(obs)
    return batch
