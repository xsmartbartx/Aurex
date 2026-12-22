"""OECD connector: the Data Explorer API (SDMX, CSV) for economies outside the Eurostat dataset.

Statistics are shown unmodified, with the OECD cited. Figures are revised, which the versioned store records.
The API allows few requests per hour, so every economy of an indicator is read in one request per flow.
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

BASE = "https://sdmx.oecd.org/public/rest/data"
ACCEPT = "application/vnd.sdmx.data+csv; charset=utf-8; version=1.0.0"

# SDMX observation status: E estimated, F forecast, I imputed, P provisional; U low reliability, V unvalidated.
# Others (B break in series, D definition differs) describe the series, not how far the value can be trusted.
_ESTIMATED = frozenset("EFIP")
_SUSPECT = frozenset("UV")


class _Row(Lenient):
    REF_AREA: str
    TIME_PERIOD: str
    OBS_VALUE: str
    OBS_STATUS: str = ""


def _rows(flow: str, dimensions: str, areas: list[str], start: date) -> list[_Row]:
    raw = fetch(
        f"{BASE}/{flow}/{dimensions.format(areas='+'.join(areas))}",
        params={"startPeriod": start.isoformat()},
        headers={"Accept": ACCEPT},
        timeout=120.0,
    )
    text = raw.decode("utf-8-sig", errors="strict")
    if not text.startswith("DATAFLOW,"):
        raise ValidationFailure("Unexpected response format from the OECD")
    rows = [validate(_Row, row, what="OECD observation") for row in csv.DictReader(io.StringIO(text))]
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if row.REF_AREA not in areas:
            raise ValidationFailure(
                "The OECD returned an area that was not requested", details={"area": row.REF_AREA[:20]}
            )
        if (row.REF_AREA, row.TIME_PERIOD) in seen:  # the key matches more than one series: never pick one silently
            raise ValidationFailure("The OECD returned more than one value for a period", details={"flow": flow[:120]})
        seen.add((row.REF_AREA, row.TIME_PERIOD))
    return rows


def _observation(code: str, row: _Row, lag_days: int) -> ObservationIn | None:
    if row.OBS_VALUE in ("", "NaN"):
        return None  # not available; the gap is counted by the quality rules
    try:
        value = Decimal(row.OBS_VALUE)
    except InvalidOperation as exc:
        raise ValidationFailure("Non-numeric value in provider data", details={"series": code}) from exc
    status = row.OBS_STATUS.strip().upper()
    quality = QualityStatus.SUSPECT if status in _SUSPECT else QualityStatus.ESTIMATED if status in _ESTIMATED else None
    ref = datetime.combine(parse_period(row.TIME_PERIOD), time(0, tzinfo=UTC))
    return ObservationIn(
        series_code=code, ref_time=ref, value=value, known_at=ref + timedelta(days=lag_days), quality=quality
    )


def fetch_indicators(config: dict[str, Any], since: date | None) -> Batch:
    """Configured indicators for configured economies.

    Config: ``areas`` maps an OECD area code to ``[symbol prefix, name]``. Each of ``indicators`` has ``flows`` (tried
    together; for a period in more than one, the first flow that has it wins), ``dimensions`` with ``{areas}`` in it,
    ``except`` (areas the OECD has no such series for), ``lag_days`` (estimated days from the period's end to its
    publication), code, symbol, name, unit and frequency. ``{area}`` in a name is replaced.
    """
    first = date.fromisoformat(config.get("start", "2000-01-01"))
    loaded = config.get("loaded_series")
    batch = Batch()
    for item in config["indicators"]:
        areas = {area: spec for area, spec in config["areas"].items() if area not in item.get("except", ())}
        codes = {area: f"OECD:{item['code']}:{prefix}" for area, (prefix, _) in areas.items()}
        for area, (prefix, label) in areas.items():
            symbol, name = f"{prefix}.{item['symbol']}", item["name"].format(area=label)
            batch.instruments.append(
                InstrumentIn(
                    symbol=symbol,
                    name=name,
                    type=InstrumentType.MACRO,
                    venue="OECD",
                    external_ids={"oecd": f"{item['flows'][0]}/{item['dimensions'].format(areas=area)}"},
                )
            )
            batch.series.append(
                SeriesIn(
                    code=codes[area],
                    name=name,
                    kind="macro",
                    unit=item["unit"],
                    frequency=item["frequency"],
                    instrument_symbol=symbol,
                )
            )
        first_load = loaded is not None and not set(codes.values()) <= set(loaded)  # added after the first run
        begin = first if first_load or since is None else since
        merged: dict[tuple[str, str], _Row] = {}
        for flow in item["flows"]:
            for row in _rows(flow, item["dimensions"], list(areas), begin):
                merged.setdefault((row.REF_AREA, row.TIME_PERIOD), row)
        for (area, _), row in sorted(merged.items()):
            if obs := _observation(codes[area], row, item["lag_days"]):
                batch.observations.append(obs)
    return batch
