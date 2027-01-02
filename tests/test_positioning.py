"""CFTC futures positions with recorded responses: publication times, the position's own range, reads on a past day,
and a count that is never treated as a price."""

import json
import re
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from core.db import system_session
from modules.datalab import access
from modules.datalab.catalog import CFTC_CONTRACTS
from modules.datalab.ingestion import run_dataset
from modules.datalab.models import Instrument, Observation, Series
from modules.integration import cftc
from modules.intelligence import offline
from modules.processing import positioning as calc
from pipelines.worker import ingest_dataset
from tests.test_intelligence import ask

EURO, GOLD, VIX = "099741", "088691", "1170E1"


def row(market: str, day: str, net: int, *, oi: int = 1000, written: str | None = None, **changed) -> dict:
    """A report in which large speculators are ``net`` contracts long, small traders 20, and hedgers the other side."""
    long, short, spread = 300 + max(net, 0), 300 + max(-net, 0), 50
    figures = {
        cftc.OPEN_INTEREST: oi,
        cftc.SPEC_LONG: long,
        cftc.SPEC_SHORT: short,
        cftc.SPREAD: spread,
        cftc.SMALL_LONG: 70,
        cftc.SMALL_SHORT: 50,
        cftc.HEDGE_LONG: oi - spread - long - 70,
        cftc.HEDGE_SHORT: oi - spread - short - 50,
    }
    body = {cftc.MARKET: market, cftc.DAY: f"{day}T00:00:00.000", **{k: str(v) for k, v in figures.items()}, **changed}
    return body | ({cftc.WRITTEN: written} if written else {})


def serve(rows: list[dict], seen: list[httpx.Request] | None = None):
    """Answers like the API: rows from the day asked for, one page at a time."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        since = re.search(r">= '([\d-]+)T", request.url.params["$where"])[1]
        kept = [r for r in rows if r[cftc.DAY][:10] >= since]
        offset, limit = int(request.url.params["$offset"]), int(request.url.params["$limit"])
        return httpx.Response(200, text=json.dumps(kept[offset : offset + limit]))

    return handler


@pytest.fixture(autouse=True)
def _fresh(empty_dataset):
    empty_dataset("cftc-positions")
    yield
    empty_dataset("cftc-positions")


def known(code: str) -> dict[str, tuple[float, datetime]]:
    with system_session() as session:
        rows = session.execute(
            select(Observation.ref_time, Observation.value, Observation.known_at)
            .join(Series)
            .where(Series.code == code)
            .order_by(Observation.ref_time, Observation.version)
        ).all()
    return {r.ref_time.date().isoformat(): (float(r.value), r.known_at) for r in rows}


def test_publication_times():
    def at(day: str, written: str | None = None) -> str:
        when = datetime.fromisoformat(written) if written else None
        return cftc.published(date.fromisoformat(day), when).strftime("%Y-%m-%d %H:%M")

    # The API's own time: twice a week since December 2026, and late after the shutdown of 2025.
    assert at("2026-12-28", "2026-12-30T20:30:08.591Z") == "2026-12-30 20:30"
    assert at("2025-09-30", "2025-11-19T20:30:45.000Z") == "2025-11-19 20:30"
    # Rows loaded in bulk, long after the report, say nothing about it: an estimate that is not too early.
    assert at("2020-06-02", "2022-09-13T14:25:38.000Z") == "2020-06-08 20:30"
    assert at("2020-06-02") == "2020-06-08 20:30"
    # A time before the day it describes is not used either.
    assert at("2024-06-04", "2024-06-01T00:00:00Z") == "2024-06-10 20:30"
    # The reports held back by the shutdown of 2018-2019: Fridays and Tuesdays from 1 February.
    late = [at(d) for d in ("2018-12-24", "2018-12-31", "2019-01-08", "2019-02-26")]
    assert [d[:10] for d in late] == ["2019-02-01", "2019-02-05", "2019-02-08", "2019-03-05"]
    # In October 2013 the CFTC announced one day, 25 October; its archive has the days of the other late reports.
    late = [at(d)[:10] for d in ("2013-10-01", "2013-10-08", "2013-10-15", "2013-10-22", "2013-10-29", "2013-11-05")]
    assert late == ["2013-10-25", "2013-10-28", "2013-10-30", "2013-11-01", "2013-11-06", "2013-11-11"]


def test_import_stores_what_the_report_says(transport, account):
    seen: list[httpx.Request] = []
    rows = [
        row(EURO, "2026-12-16", -40, written="2026-12-18T20:30:10.379Z"),
        row(EURO, "2026-12-21", 120, written="2026-12-23T20:30:07.627Z"),
        row(GOLD, "2026-12-21", 60, written="2026-12-23T20:30:07.627Z", **{cftc.SMALL_LONG: "71"}),
        row(VIX, "2006-05-02", 10),  # another contract size then: left out
    ]
    transport(serve(rows, seen))
    run = run_dataset("cftc-positions")
    assert run.status == "success" and run.stored["instruments"] == len(CFTC_CONTRACTS) == 32
    assert run.stored["observations"] == 3 * len(cftc.MEASURES)
    assert seen[0].url.host == "publicreporting.cftc.gov" and "2001-01-01" in seen[0].url.params["$where"]

    assert known("CFTC:EUR:NET") == {
        "2026-12-16": (-40.0, datetime(2026, 12, 18, 20, 30, 10, 379000, tzinfo=UTC)),
        "2026-12-21": (120.0, datetime(2026, 12, 23, 20, 30, 7, 627000, tzinfo=UTC)),
    }
    assert known("CFTC:EUR:SPEC_LONG")["2026-12-21"][0] == 420 and known("CFTC:EUR:OI")["2026-12-21"][0] == 1000
    assert not known("CFTC:VIX:NET")
    with system_session() as session:
        euro = access.series_data(session, account.scope(), "CFTC:EUR:NET")
        gold = access.series_data(session, account.scope(), "CFTC:GOLD:NET")
        instrument = session.scalar(select(Instrument).where(Instrument.symbol == "COT.EUR"))
        assert instrument.type == "positioning" and instrument.name == "Euro futures: net speculative position"
    assert {p.q for p in euro.points} == {"validated"}
    assert [p.q for p in gold.points] == ["suspect"]  # its two sides do not add up to the open interest
    assert "U.S. Commodity Futures Trading Commission" in euro.provenance.attribution


def test_later_runs_read_the_recent_reports_and_keep_corrections(transport, account, monkeypatch):
    monkeypatch.setattr(cftc, "PAGE", 2)
    everything = [row(c["market"], "2026-12-08", 5, written="2026-12-11T20:30:10Z") for c in CFTC_CONTRACTS]
    transport(serve(everything))
    assert run_dataset("cftc-positions").stored["observations"] == 32 * len(cftc.MEASURES)  # all 17 pages

    seen: list[httpx.Request] = []
    corrected = [row(EURO, "2026-12-08", 9, written="2026-12-14T15:00:00Z"), *everything[1:]]
    transport(serve(corrected, seen))
    assert run_dataset("cftc-positions").stored["observations"] == 3  # net, long, and the hedgers' side
    assert "2026-08-10" in seen[0].url.params["$where"]
    with system_session() as session:
        before = access.series_data(
            session, account.scope(), "CFTC:EUR:NET", as_of=datetime.now(UTC) - timedelta(minutes=5)
        )
        now = access.series_data(session, account.scope(), "CFTC:EUR:NET")
    assert (before.points[-1].v, now.points[-1].v) == (5, 9)


def test_a_report_that_becomes_suspect_or_sound_is_a_new_version(transport, account):
    sound = row(EURO, "2026-12-21", 40, written="2026-12-23T20:30:07Z")
    broken = sound | {cftc.SMALL_LONG: "71"}  # changes none of the stored figures, only their status

    def read() -> tuple[bool, dict, dict, str]:
        found = account.get("/markets/positioning").json()["markets"]
        euro = next(m for m in found if m["key"] == "EUR")
        point = account.get("/markets/positioning/EUR").json()["points"][-1]
        return euro["suspect"], euro["nets"], point, euro["published"]

    for report, suspect in ((sound, False), (broken, True), (broken, True), (sound, False)):
        transport(serve([report]))
        assert run_dataset("cftc-positions").status == "success"
        marked, nets, point, published = read()
        small = None if suspect else 20  # not worked out from two sides that disagree
        assert marked is suspect and nets == {"speculators": 40, "hedgers": -60, "small": small}
        assert point["small"] == small and point["speculators"] == 40
        assert published.startswith("2026-12-23T20:30:07")  # not the time of the correction
    with system_session() as session:
        versions = session.execute(
            select(Observation.version, Observation.quality, Observation.known_at)
            .join(Series)
            .where(Series.code == "CFTC:EUR:NET")
            .order_by(Observation.version)
        ).all()
    assert [v.quality for v in versions] == ["validated", "suspect", "validated"]  # and none for the repeated import
    assert versions[0].known_at < versions[1].known_at < versions[2].known_at


def test_unexpected_responses_fail_the_run(transport):
    good = row(EURO, "2026-12-21", 10)
    for body in (
        "<html>maintenance</html>",
        '{"error": true}',
        "[]",
        json.dumps([{**good, cftc.SPEC_LONG: "many"}]),
        json.dumps([{**good, cftc.SPEC_LONG: "-5"}]),
        json.dumps([{k: v for k, v in good.items() if k != cftc.OPEN_INTEREST}]),
        json.dumps([{**good, cftc.DAY: "21 December"}]),
        json.dumps([{**good, cftc.MARKET: "999999"}]),
    ):
        transport(lambda r, body=body: httpx.Response(200, text=body))
        assert run_dataset("cftc-positions").error_code == "validation_failed", body
    transport(serve([good]))
    assert run_dataset("cftc-positions").status == "success"


def test_a_position_against_its_own_range():
    start = date(2023, 1, 3)
    weeks = [start + timedelta(days=7 * i) for i in range(209)]  # four years
    # The extreme of the first year is out of the range; the open interest doubles half-way.
    net = [(d, 900.0 if i == 5 else float(i)) for i, d in enumerate(weeks)]
    interest = [(d, 1000.0 if i < 104 else 2000.0) for i, d in enumerate(weeks)]
    found = calc.standing(net, interest)
    assert found["date"] == weeks[-1] and found["net"] == 208 and found["share"] == pytest.approx(10.4)
    assert found["change_week"] == 1 and found["change_month"] == 4
    first = next(i for i, d in enumerate(weeks) if d >= weeks[-1] - timedelta(days=calc.RANGE_DAYS))
    low, high = min(first / 10, 104 / 20), 10.4  # 103 contracts of 1,000 are 10.3%
    assert (found["range_low"], found["range_high"]) == pytest.approx((low, high)) and found["level"] == 100
    assert found["range_since"] == weeks[first]
    # Less than a year, or never a change: no place in a range.
    assert calc.standing(net[:20], interest[:20])["level"] is None
    assert calc.standing([(d, 1.0) for d in weeks], [(d, 10.0) for d in weeks])["level"] is None
    assert calc.standing([], []) is None
    # No open interest to compare with, and a gap instead of an older value.
    alone = calc.standing([(weeks[0], 5.0), (weeks[9], 7.0)], [])
    assert alone["share"] is None and alone["change_week"] is None


def test_the_overview_and_the_history(transport, account):
    today = datetime.now(UTC).date()
    days = [today - timedelta(days=3 + 7 * i) for i in range(200)][::-1]
    rows = [
        row(EURO, d.isoformat(), i - 150, written=f"{(d + timedelta(days=2)).isoformat()}T20:30:00Z")
        for i, d in enumerate(days)
    ]
    transport(serve([*rows, row(GOLD, days[-1].isoformat(), 70)]))
    assert run_dataset("cftc-positions").status == "success"

    body = account.get("/markets/positioning").json()
    markets = {m["key"]: m for m in body["markets"]}
    euro = markets["EUR"]
    assert (
        len(markets) == 32 and body["engine_version"] and [s["dataset"] for s in body["sources"]] == ["cftc-positions"]
    )
    assert euro["available"] and euro["date"] == days[-1].isoformat() and euro["symbol"] == "COT.EUR"
    assert euro["published"].startswith((days[-1] + timedelta(days=2)).isoformat())
    assert (euro["net"], euro["long"], euro["short"], euro["open_interest"]) == (49, 349, 300, 1000)
    assert euro["share"] == pytest.approx(4.9) and euro["change_week"] == 1 and euro["change_month"] == 4
    assert euro["level"] == 100 and euro["nets"] == {"speculators": 49, "hedgers": -69, "small": 20}
    assert markets["GOLD"]["net"] == 70 and markets["GOLD"]["level"] is None
    assert markets["WTI"] == {
        "key": "WTI", "name": "WTI crude oil", "group": "energy", "size": "1,000 barrels", "symbol": "COT.WTI",
        "available": False,
    }  # fmt: skip

    # The day before a report came out shows the one before it.
    on = days[-1] + timedelta(days=1)
    earlier = account.get("/markets/positioning", params={"date": on.isoformat()}).json()
    assert next(m for m in earlier["markets"] if m["key"] == "EUR")["date"] == days[-2].isoformat()

    points = account.get("/markets/positioning/eur", params={"years": 1}).json()["points"]
    assert len(points) in (52, 53) and points[-1] == {
        "t": days[-1].isoformat(), "speculators": 49, "hedgers": -69, "small": 20, "open_interest": 1000,
    }  # fmt: skip
    assert account.get("/markets/positioning/NOPE").status_code == 404
    assert account.get("/markets/positioning/EUR", params={"years": 0}).status_code == 422
    for path in ("positioning", "positioning/EUR", "curves", "macro"):
        for day, status in (("2999-01-01", 422), ("0001-01-01", 422), ("1950-01-01", 200)):
            assert account.get(f"/markets/{path}", params={"date": day}).status_code == status, (path, day)


def test_the_last_report_stays_on_screen_through_a_shutdown(transport, account):
    held = [
        row(EURO, "2025-09-23", 10, written="2025-09-26T19:30:46Z"),
        row(EURO, "2025-09-30", 30, written="2025-11-19T20:30:45Z"),
        row(EURO, "2025-10-07", 50, written="2025-11-21T20:30:47Z"),
    ]
    transport(serve(held))
    run_dataset("cftc-positions")

    def euro(day: str) -> tuple[str, float]:
        markets = account.get("/markets/positioning", params={"date": day}).json()["markets"]
        found = next(m for m in markets if m["key"] == "EUR")
        return found["date"], found["net"]

    assert euro("2025-11-18") == ("2025-09-23", 10)  # 56 days old, and still the last one published
    assert euro("2025-11-20") == ("2025-09-30", 30)
    assert euro("2025-11-21") == ("2025-10-07", 50)


def test_a_count_of_positions_is_not_a_price(transport, make_account):
    today = datetime.now(UTC).date()
    days = [(today - timedelta(days=2 + 7 * i)).isoformat() for i in range(60)]
    transport(serve([row(EURO, d, 100 + i) for i, d in enumerate(days)]))
    assert run_dataset("cftc-positions").status == "success"
    account = make_account(plan="enterprise")
    ids = {
        symbol: account.get(f"/markets/instruments/{symbol}").json()["instrument"]["id"]
        for symbol in ("COT.EUR", "EURUSD")
    }
    refused = [
        account.get("/markets/correlations", params={"instrument": list(ids.values())}),
        account.post("/quant/simulations", {"symbol": "COT.EUR", "horizon": 60, "paths": 300, "seed": 1}),
        account.post("/portfolios", {"name": "Benchmark", "base_currency": "USD", "benchmark": "COT.EUR"}),
    ]
    portfolio = account.post("/portfolios", {"name": "Positions", "base_currency": "USD"}).json()["id"]
    trade = {
        "type": "buy",
        "executed_on": days[0],
        "instrument": "COT.EUR",
        "quantity": 1,
        "price": 1,
        "currency": "USD",
    }
    refused.append(account.post(f"/portfolios/{portfolio}/transactions", trade))
    for response in refused:
        assert response.status_code == 422 and "not a price" in response.text, response.text
    screened = account.post("/markets/screener", {"filters": {}, "sort": "last"}).json()["rows"]
    assert screened and not [r for r in screened if r["instrument"]["symbol"].startswith("COT.")]


def test_questions_name_the_right_futures():
    def named(question: str) -> list[str]:
        return offline._treasury_futures(question.lower())

    assert named("Speculators in 2-year Treasury futures") == ["UST2Y"]
    assert named("2-, 5- and 10-year Treasury notes") == ["UST2Y", "UST5Y", "UST10Y"]
    assert named("the Treasury 10-year") == named("10-year Treasury bonds") == named("ten-year note") == ["UST10Y"]
    assert named("30-year Treasury bond") == named("Treasury bond futures") == ["USTBOND"]
    assert named("Treasury bonds and Ultra Treasury bonds") == ["USTBOND", "USTULTRA"]
    assert named("How are speculators positioned in Treasuries?") == ["UST10Y"]  # the benchmark
    # A period is not a maturity, and a contract that is not in the data is not replaced by another.
    assert named("Show gold positioning over the last 10 years") == named("Gold at a 10-year high") == []
    assert named("Treasury bond positioning over the last 5 years") == ["USTBOND"]
    assert named("3-year Treasury note") == named("Ultra 10-year Treasury note") == []
    # Every market can be asked for by name.
    maturities = {"UST2Y", "UST5Y", "UST10Y", "USTBOND", "USTULTRA"}
    assert {key for _, key in offline._FUTURES} | maturities == {c["key"] for c in CFTC_CONTRACTS}


@pytest.mark.parametrize(
    "question,markets,missing",
    [
        ("positions in oil", ["WTI"], []),
        ("positions in crude oil and soybeans", ["WTI", "SOYBEANS"], []),
        ("positions in heating oil", [], ["heating oil"]),
        ("positions in brent crude and gold", ["GOLD"], ["brent crude"]),
        ("positions in soybean oil, soybean meal and soybeans", ["SOYBEANS"], ["soybean oil", "soybean meal"]),
        ("positions in feeder cattle", [], ["feeder cattle"]),
    ],
)
def test_a_market_without_data_is_not_replaced_by_one_with_a_similar_name(question, markets, missing):
    assert offline._named_futures(question) == (markets, missing)


def test_alerts_and_questions_read_positions(transport, make_account):
    account = make_account(plan="pro")
    transport(serve([row(EURO, "2026-12-21", 40, written="2026-12-23T20:30:07Z")]))
    assert ingest_dataset({"code": "cftc-positions"})["status"] == "success"
    alert = {"instrument": "COT.EUR", "condition": "crosses_below", "threshold": 0, "note": "Turned short."}
    assert account.post("/markets/alerts", alert).status_code == 201
    percent = account.post("/markets/alerts", alert | {"condition": "change_pct_below", "threshold": 10})
    assert percent.status_code == 422 and "number of contracts" in percent.text
    turned = [
        row(EURO, "2026-12-21", 40, written="2026-12-23T20:30:07Z"),
        row(EURO, "2026-12-28", -25, written="2026-12-30T20:30:08Z"),
    ]
    transport(serve(turned))
    assert ingest_dataset({"code": "cftc-positions"})["alerts_fired"] == 1
    assert ingest_dataset({"code": "cftc-positions"})["alerts_fired"] == 0
    assert "Turned short." in account.get("/markets/notifications").json()["items"][0]["body"]

    record = ask(account, "How are speculators positioned in euro futures?", agent="macro")
    claims = " ".join(c["text"] for section in record["answer"]["sections"] for c in section["claims"])
    assert "COT.EUR" in claims and "-25 contracts" in claims and "Change over 1Y (contracts): -65 contracts" in claims
    assert "percentage points" not in claims
    # "Speculative" is in the name of every position, and names none of them.
    record = ask(account, "Speculative positions in Brent crude", agent="macro")
    assert not any("COT." in c["text"] for section in record["answer"]["sections"] for c in section["claims"])
    assert any("'brent crude' could not be matched" in gap for gap in record["answer"]["gaps"])
