"""Yield curves: the endpoint, the engine helpers behind it, and loading series added to existing datasets."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from core.db import system_session
from core.errors import ValidationFailure
from modules.datalab import catalog
from modules.datalab.ingestion import run_dataset
from modules.datalab.models import Dataset
from modules.integration import ecb
from modules.processing import series as calc

TENORS = ("1 Mo", "3 Mo", "6 Mo", "1 Yr", "2 Yr", "3 Yr", "5 Yr", "7 Yr", "10 Yr", "20 Yr", "30 Yr")


def treasury_csv(days: int = 800) -> tuple[str, list[tuple[date, float, float]]]:
    """Business days up to yesterday. The 2-year is flat at 4.5; the 10-year rises by 0.001 a day."""
    end = datetime.now(UTC).date() - timedelta(days=1)
    rows, kept = [], []
    for i in range(days, -1, -1):
        day = end - timedelta(days=i)
        if day.weekday() >= 5:
            continue
        ten = round(4.0 + 0.001 * (days - i), 3)
        kept.append((day, 4.5, ten))
        values = [4.4, 4.45, 4.5, 4.5, 4.5, 4.4, 4.3, 4.2, ten, ten + 0.3, ten + 0.4]
        rows.append(day.strftime("%m/%d/%Y") + "," + ",".join(f"{v:.3f}" for v in values))
    header = "Date," + ",".join(f'"{t}"' for t in TENORS)
    return "\n".join([header, *reversed(rows)]) + "\n", kept


def test_engine_helpers():
    assert calc.tenor_years("3M") == 0.25 and calc.tenor_years("30Y") == 30.0
    with pytest.raises(ValidationFailure):
        calc.tenor_years("10X")
    points = [(date(2026, 1, 2), 1.0), (date(2026, 1, 5), 2.0)]
    assert calc.value_on(points, date(2026, 1, 4)) == (date(2026, 1, 2), 1.0)  # the last one on or before
    assert calc.value_on(points, date(2026, 1, 1)) is None
    assert calc.value_on(points, date(2026, 2, 1)) is None  # older than the tolerance
    assert calc.spread([(date(2026, 1, 2), 4.0), (date(2026, 1, 5), 4.2)], [(date(2026, 1, 5), 4.5)]) == [
        (date(2026, 1, 5), -0.3)
    ]


def test_curves_today_and_earlier_with_the_spread(transport, account, empty_dataset):
    empty_dataset("us-treasury-yields")
    body, kept = treasury_csv()
    transport(lambda request: httpx.Response(200, text=body))
    assert run_dataset("us-treasury-yields").status == "success"

    response = account.get("/markets/curves")
    assert response.status_code == 200
    curves = {c["key"]: c for c in response.json()["curves"]}
    us = curves["us"]
    assert us["available"] and [p["tenor"] for p in us["points"]][:3] == ["1M", "3M", "6M"]
    assert [p["years"] for p in us["points"]] == sorted(p["years"] for p in us["points"])
    latest_day, _, latest_ten = kept[-1]
    assert us["dates"][0]["label"] == "Latest" and us["dates"][0]["date"] == latest_day.isoformat()
    ten = next(p for p in us["points"] if p["tenor"] == "10Y")
    year_ago = calc.value_on([(d, t) for d, _, t in kept], date.today() - timedelta(days=365))
    assert ten["values"][0] == pytest.approx(latest_ten) and ten["values"][2] == pytest.approx(year_ago[1])
    # 10-year minus 2-year, an engine calculation, over two years.
    assert us["spread"]["latest"] == pytest.approx(latest_ten - 4.5) and us["spread"]["engine_version"]
    assert us["spread"]["points"][0]["t"] >= (date.today() - timedelta(days=760)).isoformat()
    assert "U.S. Department of the Treasury" in us["provenance"]["attribution"]

    # The euro area curve from the ECB, including the points added to the catalog.
    ea = curves["ea"]
    assert ea["available"] and {"3M", "1Y", "5Y", "30Y"} <= {p["tenor"] for p in ea["points"]}

    # A past day, as known then; never a future one.
    past = latest_day - timedelta(days=100)
    then = account.get("/markets/curves", params={"date": past.isoformat()}).json()
    us_then = next(c for c in then["curves"] if c["key"] == "us")
    assert then["as_of"] and us_then["dates"][0]["date"] <= past.isoformat()
    future = (date.today() + timedelta(days=2)).isoformat()
    assert account.get("/markets/curves", params={"date": future}).status_code == 422


def test_the_catalog_owns_the_series_lists():
    with system_session() as session:
        row = session.scalar(select(Dataset).where(Dataset.code == "ecb-rates"))
        listed = len(row.config["series"])
        row.config = {**row.config, "series": row.config["series"][:2], "operator_note": "kept"}
    with system_session() as session:
        catalog.seed(session)
    with system_session() as session:
        config = session.scalar(select(Dataset.config).where(Dataset.code == "ecb-rates"))
    assert len(config["series"]) == listed and config["operator_note"] == "kept"


def test_a_series_added_to_a_dataset_loads_its_full_history(transport):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, text="KEY,FREQ,TIME_PERIOD,OBS_VALUE\n")

    transport(handler)
    item = {"flow": "YC", "kind": "yield", "unit": "percent", "frequency": "B", "name": "x"}
    config = {
        "start": "2005-01-01",
        "loaded_series": {"ECB:OLD"},
        "series": [
            {**item, "key": "OLD", "code": "ECB:OLD", "symbol": "OLD"},
            {**item, "key": "NEW", "code": "ECB:NEW", "symbol": "NEW"},
        ],
    }
    ecb.fetch_series(config, date(2026, 12, 1))
    assert [(r.url.path.rsplit("/", 1)[-1], r.url.params["startPeriod"]) for r in seen] == [
        ("OLD", "2026-12-01"),
        ("NEW", "2005-01-01"),
    ]
