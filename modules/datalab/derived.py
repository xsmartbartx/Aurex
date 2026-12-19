"""Derived series: values AUREX calculates from loaded series, stored like any other series.

A derived dataset reads its inputs from the store, so it runs after the datasets it depends on. Each value is
known once both inputs were known; a revised input yields a new version, as for provider data.
"""

from datetime import UTC, date, datetime, time
from typing import Any

from sqlalchemy import select

from core.canonical import Batch, InstrumentIn, ObservationIn, SeriesIn
from core.db import system_session
from core.types import InstrumentType
from modules.datalab.access import _current_points
from modules.datalab.models import Series
from modules.processing import series as calc

FAR_FUTURE = datetime(9999, 1, 1, tzinfo=UTC)


def fetch_curve_spreads(config: dict[str, Any], since: date | None) -> Batch:
    """Yield spreads (long minus short maturity) in percentage points. Each of ``spreads`` has code, symbol, name,
    currency and the codes of its ``long`` and ``short`` series. A spread whose inputs are not loaded is skipped."""
    loaded = config.get("loaded_series")
    batch = Batch()
    with system_session() as session:
        ids = dict(session.execute(select(Series.code, Series.id)).all())
        for spec in config["spreads"]:
            if spec["long"] not in ids or spec["short"] not in ids:
                continue
            first_load = loaded is not None and spec["code"] not in loaded  # its inputs arrived since the last run
            lo = datetime.combine((None if first_load else since) or date(1900, 1, 1), time(0, tzinfo=UTC))
            inputs = [
                {o.ref_time: o for o in session.scalars(_current_points(ids[code], lo, FAR_FUTURE, None))}
                for code in (spec["long"], spec["short"])
            ]
            long, short = inputs
            batch.instruments.append(
                InstrumentIn(
                    symbol=spec["symbol"],
                    name=spec["name"],
                    type=InstrumentType.RATE,
                    currency=spec["currency"],
                    venue="AUREX calculation",
                    external_ids={"aurex": f"{spec['long']}-{spec['short']}"},
                )
            )
            batch.series.append(
                SeriesIn(
                    code=spec["code"],
                    name=spec["name"],
                    kind="yield",
                    unit="percentage points",
                    currency=spec["currency"],
                    frequency="B",
                    instrument_symbol=spec["symbol"],
                )
            )
            pairs = calc.spread(
                [(t, o.value) for t, o in sorted(long.items())], [(t, o.value) for t, o in sorted(short.items())]
            )
            for ref_time, value in pairs:
                batch.observations.append(
                    ObservationIn(
                        series_code=spec["code"],
                        ref_time=ref_time,
                        value=value,
                        known_at=max(long[ref_time].known_at, short[ref_time].known_at),
                    )
                )
    return batch
