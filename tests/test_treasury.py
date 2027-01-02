"""U.S. Treasury yield curve connector with recorded responses: columns by name, publication time, revisions."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from core.db import system_session
from core.errors import ProviderError
from modules.datalab import access
from modules.datalab.ingestion import run_dataset
from modules.datalab.models import Instrument, Series
from modules.integration import treasury

# Columns are read by name: this sample has an unconfigured 4-month column, in the middle.
RECORDED = (
    'Date,"1 Mo","3 Mo","4 Mo","6 Mo","1 Yr","2 Yr","3 Yr","5 Yr","7 Yr","10 Yr","20 Yr","30 Yr"\n'
    "03/04/2024,5.53,5.47,5.40,5.35,5.03,4.60,4.39,4.18,4.18,4.18,4.50,4.31\n"
    "03/01/2024,5.53,5.46,5.39,5.33,5.02,4.53,4.31,4.12,4.13,4.13,4.46,4.27\n"
    "02/29/2024,,5.45,5.38,5.32,5.00,4.64,4.42,4.24,4.25,4.25,4.58,4.38\n"
)
WITHOUT_20Y = 'Date,"10 Yr"\n03/04/2024,4.18\n'


@pytest.fixture(autouse=True)
def _fresh(empty_dataset):
    empty_dataset("us-treasury-yields")


def serve(body: str, seen: list[httpx.Request] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, text=body)

    return handler


def test_yield_curve_by_column_name_with_publication_time(transport, account):
    seen: list[httpx.Request] = []
    transport(serve(RECORDED, seen))
    run = run_dataset("us-treasury-yields")
    # 11 configured columns on 3 days, one empty 1-month cell; the 4-month column is not configured.
    assert run.status == "success" and run.stored["observations"] == 32 and run.stored["series"] == 11
    assert len(seen) == 1 and seen[0].url.path.endswith("/all/all")
    assert seen[0].url.params["field_tdr_date_value"] == "all" and seen[0].url.params["_format"] == "csv"

    scope = account.scope()
    with system_session() as session:
        ten = access.series_data(session, scope, "UST:PAR:10Y")
        one = access.series_data(session, scope, "UST:PAR:1M")
        twenty = access.series_data(session, scope, "UST:PAR:20Y")
        instrument = session.scalar(select(Instrument).where(Instrument.symbol == "UST10Y"))
        assert instrument.type == "rate" and instrument.currency == "USD"
        assert not session.scalar(select(Series).where(Series.code == "UST:PAR:4M"))
    assert [(p.t.date().isoformat(), p.v) for p in ten.points] == [
        ("2024-02-29", 4.25),
        ("2024-03-01", 4.13),
        ("2024-03-04", 4.18),
    ]
    assert ten.points[0].known_at == datetime(2024, 2, 29, 23, 0, tzinfo=UTC)  # after the 6 p.m. ET release
    assert [p.t.date().isoformat() for p in one.points] == ["2024-03-01", "2024-03-04"]  # empty cell skipped
    assert [p.v for p in twenty.points] == [4.58, 4.46, 4.5]
    assert ten.series.name == "U.S. Treasury par yield, 10-year" and ten.series.unit == "percent"
    assert "U.S. Department of the Treasury" in ten.provenance.attribution
    assert ten.provenance.freshness_class == "end_of_day"


def test_later_runs_fetch_recent_years_and_keep_revisions(transport, account):
    transport(serve(RECORDED))
    run_dataset("us-treasury-yields")
    seen: list[httpx.Request] = []
    transport(serve(RECORDED, seen))
    assert run_dataset("us-treasury-yields").stored["observations"] == 0
    # The overlap window starts in 2024: every year from then to now, one request each.
    years = [r.url.path.rsplit("/", 2)[-2] for r in seen]
    assert years == [str(y) for y in range(2024, datetime.now(UTC).year + 1)]

    transport(serve(RECORDED.replace("4.18,4.50,4.31", "4.19,4.50,4.31")))  # the 10-year on 03/04 revised
    assert run_dataset("us-treasury-yields").stored["observations"] == 1
    scope = account.scope()
    with system_session() as session:
        now = access.series_data(session, scope, "UST:PAR:10Y").points
        before = access.series_data(
            session, scope, "UST:PAR:10Y", as_of=datetime.now(UTC) - timedelta(minutes=5)
        ).points
    assert [(p.v, p.version) for p in now][-1] == (4.19, 2)
    assert before[-1].v == 4.18


def test_a_maturity_without_data_is_read_from_the_start(transport):
    transport(serve(WITHOUT_20Y))
    run_dataset("us-treasury-yields")
    seen: list[httpx.Request] = []
    transport(serve(WITHOUT_20Y, seen))
    run_dataset("us-treasury-yields")
    assert [r.url.path.rsplit("/", 2)[-2] for r in seen] == ["all"]  # the 20-year has no data yet


def test_the_file_of_a_new_year_may_be_late_by_a_few_days(transport, monkeypatch):
    """It appears with the rates of the first business day. Until then the last days of the old year still load."""
    published = {"2026"}

    def handler(request: httpx.Request) -> httpx.Response:
        year = request.url.path.rsplit("/", 2)[-2]
        return httpx.Response(200, text='Date,"10 Yr"\n12/31/2026,5.21\n') if year in published else httpx.Response(404)

    def read(today: date, since: date) -> list[date]:
        monkeypatch.setattr(treasury, "utcnow", lambda: datetime.combine(today, datetime.min.time(), UTC))
        batch = treasury.fetch_yields({"tenors": {"10 Yr": "10Y"}}, since)
        return [o.ref_time.date() for o in batch.observations]

    transport(handler)
    for today in (date(2027, 1, 1), date(2027, 1, 6)):
        assert read(today, date(2026, 12, 17)) == [date(2026, 12, 31)]
    for today, since in (
        (date(2027, 1, 7), date(2026, 12, 17)),  # too long for a holiday
        (date(2027, 1, 2), date(2025, 12, 30)),  # a year that is over
        (date(2027, 1, 5), date(2027, 1, 1)),  # nothing else was read
    ):
        with pytest.raises(ProviderError) as refused:
            read(today, since)
        assert refused.value.code == "provider_not_found"


def test_unexpected_responses_fail_the_run(transport):
    for body in (
        "<html>maintenance</html>",
        'Date,"Other"\n03/04/2024,1.0\n',  # none of the configured maturities
        'Date,"10 Yr"\n2024-03-04,4.18\n',  # a date in another format
        'Date,"10 Yr"\n03/04/2024,N/A\n',
    ):
        transport(serve(body))
        assert run_dataset("us-treasury-yields").error_code == "validation_failed", body
    transport(serve(RECORDED))
    assert run_dataset("us-treasury-yields").status == "success"
