"""Curve spreads as stored series, computed after each yield import, and alerts that fire once on a crossing."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select, update

from core.db import system_session
from modules.datalab.models import Dataset, Observation, Series
from modules.markets.models import AlertRule
from modules.markets.service import triggered
from pipelines.worker import ingest_dataset

HEADER = 'Date,"3 Mo","2 Yr","10 Yr"'


def days(count: int, end_offset: int = 1) -> list[str]:
    """``count`` weekdays ending ``end_offset`` days ago, oldest first, as MM/DD/YYYY."""
    out, day = [], datetime.now(UTC).date() - timedelta(days=end_offset)
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.strftime("%m/%d/%Y"))
        day -= timedelta(days=1)
    return list(reversed(out))


def treasury(rows: list[tuple[str, float, float, float]]) -> str:
    return "\n".join([HEADER, *(f"{d},{m3},{y2},{y10}" for d, m3, y2, y10 in reversed(rows))]) + "\n"


@pytest.fixture(autouse=True)
def _fresh(empty_dataset):
    empty_dataset("us-treasury-yields")
    empty_dataset("curve-spreads")


def test_crossing_conditions_fire_only_on_the_crossing():
    zero = Decimal(0)
    assert triggered("crosses_below", zero, Decimal("-0.1"), Decimal("0.2"))
    assert not triggered("crosses_below", zero, Decimal("-0.1"), Decimal("-0.3"))  # still inverted
    assert not triggered("crosses_below", zero, Decimal("-0.1"), None)
    assert triggered("crosses_above", zero, Decimal("0.05"), Decimal("0"))
    assert not triggered("crosses_above", zero, Decimal("0.05"), Decimal("0.01"))
    assert triggered("below", zero, Decimal("-0.1"), Decimal("-0.3"))  # the level condition keeps firing


def test_spreads_follow_each_yield_import(transport, account):
    dates = days(3)
    transport(lambda r: httpx.Response(200, text=treasury([(d, 4.0, 4.2, 4.5) for d in dates])))
    assert ingest_dataset({"code": "us-treasury-yields"})["status"] == "success"

    with system_session() as session:
        run = session.scalar(select(Dataset).where(Dataset.code == "curve-spreads"))
        assert run.status == "ok"  # ran right after the yields, without waiting for its schedule
        series = {s.code: s for s in session.scalars(select(Series).where(Series.code.like("SPREAD:%")))}
        assert {"SPREAD:UST:10Y2Y", "SPREAD:UST:10Y3M"} <= set(series)
        assert series["SPREAD:UST:10Y2Y"].latest_value == Decimal("0.3")
        assert series["SPREAD:UST:10Y3M"].latest_value == Decimal("0.5")
        assert series["SPREAD:UST:10Y2Y"].unit == "percentage points"
        # Known once both inputs were known.
        inputs = (
            session.execute(
                select(Observation.known_at)
                .join(Series)
                .where(Series.code == "UST:PAR:10Y")
                .order_by(Observation.ref_time)
            )
            .scalars()
            .all()
        )
        spread_known = (
            session.execute(
                select(Observation.known_at)
                .join(Series)
                .where(Series.code == "SPREAD:UST:10Y2Y")
                .order_by(Observation.ref_time)
            )
            .scalars()
            .all()
        )
        assert spread_known == inputs

    chart = account.get("/markets/series/SPREAD:UST:10Y2Y/chart").json()
    assert [p["v"] for p in chart["points"]] == [0.3, 0.3, 0.3]
    assert "AUREX calculation" in chart["provenance"]["attribution"]
    curves = account.get("/markets/curves").json()["curves"]
    assert next(c for c in curves if c["key"] == "us")["spread"]["symbol"] == "UST10Y2Y"


def test_an_inversion_alert_fires_once(transport, account):
    dates = days(4)
    normal = [(d, 4.0, 4.2, 4.5) for d in dates[:2]]
    transport(lambda r: httpx.Response(200, text=treasury(normal)))
    ingest_dataset({"code": "us-treasury-yields"})
    rule = account.post(
        "/markets/alerts",
        {"instrument": "UST10Y2Y", "condition": "crosses_below", "threshold": 0, "cooldown_minutes": 5},
    )
    assert rule.status_code == 201

    inverted = [*normal, (dates[2], 4.6, 4.7, 4.5)]  # 10-year below 2-year: the curve inverts
    transport(lambda r: httpx.Response(200, text=treasury(inverted)))
    ingest_dataset({"code": "us-treasury-yields"})
    alerts = [n for n in account.get("/markets/notifications").json()["items"] if n["kind"] == "alert"]
    assert len(alerts) == 1 and "U.S. Treasury 10-year minus 2-year" in alerts[0]["title"]

    with system_session() as session:  # past the cooldown, the curve stays inverted: no new alert
        session.execute(update(AlertRule).values(last_triggered_at=datetime.now(UTC) - timedelta(days=2)))
    still = [*inverted, (dates[3], 4.6, 4.8, 4.5)]
    transport(lambda r: httpx.Response(200, text=treasury(still)))
    ingest_dataset({"code": "us-treasury-yields"})
    alerts = [n for n in account.get("/markets/notifications").json()["items"] if n["kind"] == "alert"]
    assert len(alerts) == 1


def test_unknown_conditions_are_refused(account):
    response = account.post("/markets/alerts", {"instrument": "EUR10Y2Y", "condition": "crosses", "threshold": 0})
    assert response.status_code == 422
