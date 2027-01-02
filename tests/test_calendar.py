"""Release calendars and Treasury auctions with recorded responses: times in the publisher's own zone, events that move
or are called off, a renamed release that must not vanish in silence, and results against the auctions before them."""

import json
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from core.db import system_session
from core.errors import ValidationFailure
from modules.datalab.catalog import BLS_RELEASES
from modules.datalab.ingestion import run_dataset
from modules.datalab.models import CalendarEvent, Dataset
from modules.integration import auctions, calendars
from modules.processing.auctions import recent_average

CODES = ("fed-calendar", "bea-calendar", "census-calendar", "ecb-calendar", "eurostat-calendar", "us-treasury-auctions")
EASTERN = ZoneInfo("America/New_York")


@pytest.fixture(autouse=True)
def _fresh(empty_dataset):
    for code in CODES:
        empty_dataset(code)


def days_from_now(days: int) -> date:
    return datetime.now(EASTERN).date() + timedelta(days=days)


def stored(code: str) -> dict[str, CalendarEvent]:
    with system_session() as session:
        rows = session.scalars(select(CalendarEvent).join(Dataset).where(Dataset.code == code))
        return {row.key: row for row in rows}


def serve(transport, body: str) -> None:
    transport(lambda request: httpx.Response(200, text=body))


# --- Publishers -----------------------------------------------------------------------------------


def fomc_page(*years: tuple[int, list[tuple[str, str]]]) -> str:
    out = []
    for year, meetings in years:
        out.append(f'<h4><a id="1">{year} FOMC Meetings</a></h4>')
        for month, days in meetings:
            out.append(
                f'<div class="row fomc-meeting" ">\n<div class="fomc-meeting__month col-xs-5"><strong>{month}</strong>'
                f'</div>\n<div class="fomc-meeting__date col-xs-4">{days}</div></div>'
            )
    return "\n".join(out)


def test_rate_decisions_are_on_the_last_day_of_a_meeting():
    page = fomc_page(
        (2027, [("January", "26-27"), ("March", "16-17*"), ("August", "22 (notation vote)")]),
        (2024, [("Apr/May", "30-1"), ("June", "11-12*")]),
    )
    found = {
        e.key: (e.scheduled_at.astimezone(UTC).isoformat()[:16], e.meta["note"]) for e in calendars._meetings(page)
    }
    press = "Followed by a press conference"
    assert found == {
        "fomc:January 2027 meeting": ("2027-01-27T19:00", press),
        "fomc:March 2027 meeting": ("2027-03-17T18:00", f"{press}, with new economic projections"),  # summer time
        "fomc:May 2024 meeting": ("2024-05-01T18:00", press),
        "fomc:June 2024 meeting": ("2024-06-12T18:00", f"{press}, with new economic projections"),
    }


def test_the_fed_calendar_keeps_what_moves_markets(transport):
    entries = [
        {"month": "2027-01", "days": "15", "time": "9:15 a.m.", "type": "Stat",
         "title": "G.17 - Industrial Production and Capacity Utilization"},
        {"month": "2027-02", "days": "17", "time": "2:00 p.m.", "title": "FOMC Minutes",
         "description": "&lt;p&gt;Meeting of January 26-27&lt;/p&gt;"},
        {"month": "2027-01", "days": "6, 13", "time": "1:00 p.m.", "title": "Speech - Chair Jane Doe",
         "description": "Economic Outlook"},
        {"month": "2027-01", "days": "7", "time": "12:00 p.m.", "title": "Speech - Vice Chair John Doe"},
        {"month": "2027-01", "days": "8, 15, 22, 29", "time": "4:15 p.m.", "title": "H.8 - Assets and Liabilities"},
        {"title": "To be announced"},
    ]  # fmt: skip

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("calendar.json"):
            return httpx.Response(200, content=b"\xef\xbb\xbf" + json.dumps({"events": entries}).encode())
        return httpx.Response(200, text=fomc_page((2027, [("January", "26-27")])))

    transport(handler)
    run = run_dataset("fed-calendar")
    assert run.status == "success", run.error_code
    found = {(e.title, e.scheduled_at.astimezone(EASTERN).isoformat()[:16]): e for e in stored("fed-calendar").values()}
    assert set(found) == {
        ("Fed interest rate decision", "2027-01-27T14:00"),
        ("U.S. industrial production", "2027-01-15T09:15"),
        ("FOMC minutes", "2027-02-17T14:00"),
        ("Fed Chair: Economic Outlook", "2027-01-06T13:00"),
        ("Fed Chair: Economic Outlook", "2027-01-13T13:00"),
    }
    assert found["FOMC minutes", "2027-02-17T14:00"].meta["note"] == "Meeting of January 26-27"
    assert found["Fed interest rate decision", "2027-01-27T14:00"].meta["major"] is True


def ical(*events: tuple[str, str], extra: str = "") -> str:
    blocks = [
        f"BEGIN:VEVENT\r\nSUMMARY:{name}\r\nDTSTART;VALUE=DATE-TIME:{at}\r\n{extra}UID:x\r\nEND:VEVENT\r\n"
        for name, at in events
    ]
    return "BEGIN:VCALENDAR\r\n" + "".join(blocks) + "END:VCALENDAR\r\n"


BEA = (
    ("GDP (Advance Estimate)\\, 4th Quarter and Year 2026", "20270128T133000Z"),
    # Long lines are folded: the break and one space belong to the format, not to the name.
    ("GDP (Third Estimate)\\, Industries\\, Corporate Profits\\, State GDP\\, and State P\r\n ersonal Income\\, "
     "4th Quarter and Year 2026", "20270331T123000Z"),
    ("Personal Income and Outlays\\, December 2026", "20270128T133000Z"),
    ("GDP by County and Personal Income by County\\, 2026", "20271201T133000Z"),
)  # fmt: skip


def test_bea_releases_with_their_period(transport):
    serve(transport, ical(*BEA))
    assert run_dataset("bea-calendar").status == "success"
    found = {e.title: (e.meta["period"], e.scheduled_at) for e in stored("bea-calendar").values()}
    assert found == {
        "U.S. GDP, advance estimate": ("4th Quarter and Year 2026", datetime(2027, 1, 28, 13, 30, tzinfo=UTC)),
        "U.S. GDP, third estimate": ("4th Quarter and Year 2026", datetime(2027, 3, 31, 12, 30, tzinfo=UTC)),
        "U.S. personal income, spending and PCE prices": ("December 2026", datetime(2027, 1, 28, 13, 30, tzinfo=UTC)),
    }


def test_a_renamed_major_release_fails_the_run_and_keeps_what_is_stored(transport):
    serve(transport, ical(*BEA))
    assert run_dataset("bea-calendar").status == "success"
    before = set(stored("bea-calendar"))
    serve(transport, ical(("Household Income and Spending\\, January 2027", "20270225T133000Z"), *BEA[:2]))
    run = run_dataset("bea-calendar")
    assert run.status == "failed" and run.error_code == "validation_failed"
    with system_session() as session:
        detail = session.scalar(select(Dataset.status_detail).where(Dataset.code == "bea-calendar"))
    assert "U.S. personal income" in detail
    assert set(stored("bea-calendar")) == before


def test_a_release_that_moves_or_is_called_off(transport):
    def at(days: int) -> str:
        return f"{days_from_now(days):%Y%m%d}T133000Z"

    gdp, income = "GDP (Advance Estimate)\\, 1st Quarter 2031", "Personal Income and Outlays\\, "
    serve(transport, ical((gdp, at(20)), (f"{income}May 2031", at(-10)), (f"{income}June 2031", at(20)),
                          (f"{income}July 2031", at(50))))  # fmt: skip
    assert run_dataset("bea-calendar").status == "success"
    assert len(stored("bea-calendar")) == 4
    # GDP comes a week later, the release for July is off, and the one of the past is no longer listed.
    serve(transport, ical((gdp, at(27)), (f"{income}June 2031", at(20))))
    assert run_dataset("bea-calendar").status == "success"
    found = stored("bea-calendar")
    assert set(found) == {"us-gdp-advance:1st Quarter 2031", "us-pce:May 2031", "us-pce:June 2031"}
    assert found["us-gdp-advance:1st Quarter 2031"].scheduled_at.date() == days_from_now(27)


def test_census_schedule(transport):
    def line(name: str, day: str, clock: str, period: str) -> str:
        return (
            f'<tr height="20">\n<td><a href="/x">{name}</a></td>\n<td sorttable_customkey="1">{day}</td>\n'
            f"<td>{clock}</td><td>{period}</td><td class='hiden'>A</td></tr>"
        )

    header = "<tr><th>Indicator</th><th>Release Date</th></tr>"
    retail = line("Advance Monthly Sales for Retail and Food Services", "July 16, 2027", "8:30 AM", "June 2027")
    trade = line("U.S. International Trade in Goods and Services", "July 7, 2027", "8:30 AM", "May 2027")
    serve(transport, f"<table>{header}{retail}{trade}</table>")
    assert run_dataset("census-calendar").status == "success"
    (event,) = stored("census-calendar").values()  # trade is a joint release and comes from the BEA
    assert (event.title, event.meta["period"]) == ("U.S. retail sales", "June 2027")
    assert event.scheduled_at == datetime(2027, 7, 16, 12, 30, tzinfo=UTC)
    serve(transport, f"<table>{header}{retail.replace('July 16, 2027', 'mid-July')}</table>")
    assert run_dataset("census-calendar").status == "failed"


def test_ecb_decisions_only(transport):
    council = "Governing Council of the ECB: "
    meetings = [
        ("03/02/2027", f"{council}monetary policy meeting in Frankfurt (Day 1)"),
        ("04/02/2027", f"{council}monetary policy meeting in Frankfurt (Day 2), followed by press conference"),
        ("24/02/2027", f"{council}non-monetary policy meeting (virtual)"),
        ("10/06/2027", f"{council}monetary policy meeting in Frankfurt (Day 2), followed by press conference"),
    ]
    serve(transport, "<dl>" + "".join(f"<dt> \n{d}\n</dt>\n<dd> {t}<br>\n</dd>\t" for d, t in meetings) + "</dl>")
    assert run_dataset("ecb-calendar").status == "success"
    found = sorted(e.scheduled_at for e in stored("ecb-calendar").values())
    assert found == [datetime(2027, 2, 4, 13, 15, tzinfo=UTC), datetime(2027, 6, 10, 12, 15, tzinfo=UTC)]


def test_eurostat_news_releases(transport):
    release = "X-CATEGORY:Data release\\,Euro indicators release\r\n"
    euro = ical(
        ("Flash estimate inflation euro area", "20270106"),
        ("Preliminary flash estimate GDP - EU and euro area", "20270730"),
        ("Food price inflation", "20270209"),
        extra=release,
    )
    other = ical(("Unemployment", "20270107"), extra="X-CATEGORY:Statistics Explained\r\n")
    serve(transport, euro + other)
    assert run_dataset("eurostat-calendar").status == "success"
    found = {e.title: e.scheduled_at for e in stored("eurostat-calendar").values()}
    assert found == {
        "Euro area inflation, flash": datetime(2027, 1, 6, 10, 0, tzinfo=UTC),
        "Euro area GDP, first estimate": datetime(2027, 7, 30, 9, 0, tzinfo=UTC),
    }


# --- The yearly schedule of labor statistics ------------------------------------------------------


def test_the_copied_schedule_names_working_days():
    for item in BLS_RELEASES:
        assert set(item) <= {"slug", "title", "major", "latest", "every", "revised", "days"}
        for year, days in item["days"].items():
            assert len(days) == 12, (item["slug"], year)
            for month, day in enumerate(days, 1):
                assert day is None or date(int(year), month, day).weekday() < 5, (item["slug"], year, month)
    by_slug = {item["slug"]: item["days"] for item in BLS_RELEASES}
    # The jobs report comes out on a Friday, earlier when that is a holiday.
    assert sum(date(2027, m, d).weekday() == 4 for m, d in enumerate(by_slug["us-jobs"]["2027"], 1)) == 12


def test_periods_and_the_end_of_the_schedule():
    year = datetime.now(UTC).year + 1
    none = [None] * 12
    monthly = {"slug": "us-cpi", "title": "CPI", "days": {str(year): [13, 11, *none[2:]]}}
    quarterly = {"slug": "us-eci", "title": "ECI", "every": 3, "days": {str(year): [29, *none[1:3], 30, *none[4:]]}}
    twice = {
        "slug": "us-productivity",
        "title": "Productivity",
        "every": 3,
        "revised": True,
        "days": {str(year): [None, 4, 4, None, 6, 3, *none[6:]]},
    }
    batch = calendars.fetch_bls({"releases": [monthly, quarterly, twice]}, None)
    assert [e.meta["period"] for e in batch.events] == [
        f"December {year - 1}", f"January {year}",
        f"4th Quarter {year - 1}", f"1st Quarter {year}",
        f"4th Quarter {year - 1}, preliminary", f"4th Quarter {year - 1}, revised",
        f"1st Quarter {year}, preliminary", f"1st Quarter {year}, revised",
    ]  # fmt: skip
    assert len({e.key for e in batch.events}) == 8
    assert {e.scheduled_at.timetz().isoformat()[:5] for e in batch.events} == {"08:30"}
    with pytest.raises(ValidationFailure, match="add the next year"):
        calendars.fetch_bls({"releases": [{**monthly, "days": {"2020": [14, 13, *none[2:]]}}]}, None)


# --- Auctions -------------------------------------------------------------------------------------


def auction(cusip: str, day: date, term: str = "10-Year", kind: str = "Note", *, cover: float | None = None, **changed):
    """A row as TreasuryDirect sends it. With ``cover`` the auction is over and has a result."""
    row = {
        "cusip": cusip, "type": kind, "securityTerm": term, "reopening": "No", "offeringAmount": "40000000000",
        "competitiveAuctionCloseDate": f"{day}T00:00:00", "competitiveAuctionCloseTime": "01:00 PM",
        "issueDate": f"{day + timedelta(days=5)}T00:00:00", "maturityDate": "2036-11-15T00:00:00",
        "inflationProtected": "No", "floatingRate": "No", "bidToCoverRatio": "", "highYield": "",
    }  # fmt: skip
    if cover is not None:
        row |= {
            "bidToCoverRatio": f"{cover:.2f}", "highYield": "4.250",
            "subtotalCompetitiveParAwardedInsideOfOfferingAmount": "40000000000",
            "indirectBiddersCompetitiveParAwarded": "28000000000", "directBiddersCompetitiveParAwarded": "8000000000",
            "primaryDealersCompetitiveParAwarded": "4000000000", "fimaCompetitiveParAwarded": "0",
        }  # fmt: skip
    return row | changed


def treasury(transport, announced: list[dict], planned: list[dict] = (), seen: list | None = None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("upcoming"):
            return httpx.Response(200, json=list(planned))
        start, end = request.url.params["startDate"], request.url.params["endDate"]
        if seen is not None:
            seen.append((start, end))
        return httpx.Response(200, json=[r for r in announced if start <= r[auctions.DAY][:10] <= end])

    transport(handler)


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"type": "Note", "securityTerm": "9-Year 10-Month"}, ("note", "note-10y", "10-Year Note")),
        ({"type": "Bond", "securityTerm": "29-Year 11-Month"}, ("bond", "bond-30y", "30-Year Bond")),
        ({"type": "Note", "securityTerm": "2-Year"}, ("note", "note-2y", "2-Year Note")),
        ({"type": "Note", "securityTerm": "4-Year 6-Month", "inflationProtected": "Yes"},
         ("tips", "tips-5y", "5-Year TIPS")),
        ({"type": "FRN", "securityTerm": "1-Year 10-Month", "floatingRate": "Yes"}, ("frn", "frn-2y", "2-Year FRN")),
        # A 26-week bill sold again with 13 weeks left competes with other 13-week bills.
        ({"type": "Bill", "securityTerm": "13-Week", "originalSecurityTerm": "26-Week"},
         ("bill", "bill-13w", "13-Week Bill")),
        ({"type": "CMB", "securityTerm": "42-Day", "cashManagementBill": "Yes"},
         ("cmb", "cmb", "42-Day cash management bill")),
    ],
)  # fmt: skip
def test_kinds_of_security(row, expected):
    assert auctions._security(row) == expected


@pytest.mark.parametrize("term, kind", [("40-Year", "Note"), ("2-Year", "Swap"), ("", "Bill")])
def test_an_unknown_security_stops_the_run(term, kind):
    with pytest.raises(ValidationFailure):
        auctions._security({"type": kind, "securityTerm": term})


def test_shares_that_do_not_add_up_are_left_out():
    good = auctions._result(auction("A", days_from_now(-1), cover=2.5))
    assert (good["rate"], good["rate_kind"], good["bid_to_cover"]) == (4.25, "yield", 2.5)
    assert (good["indirect"], good["direct"], good["dealers"]) == (70.0, 20.0, 10.0)
    bad = auctions._result(
        auction("A", days_from_now(-1), cover=2.5, indirectBiddersCompetitiveParAwarded="20000000000")
    )
    assert bad["bid_to_cover"] == 2.5 and bad["indirect"] is bad["direct"] is bad["dealers"] is None
    with pytest.raises(ValidationFailure):
        auctions._result(auction("A", days_from_now(-1), cover=2.5, highYield="425"))


def test_auctions_from_plan_to_result(transport, account):
    past = [auction(f"OLD{i}", days_from_now(-30 * (8 - i)), cover=2.0 + i / 10) for i in range(8)]
    soon, later = days_from_now(3), days_from_now(9)
    plan = auction("NEW", soon, "9-Year 10-Month", reopening="Yes", offeringAmount="", competitiveAuctionCloseTime="")
    moving = auction("MOVE", later, "3-Year", offeringAmount="")
    seen: list = []
    treasury(transport, past, [plan, moving], seen)
    assert run_dataset("us-treasury-auctions").status == "success"
    assert seen[0][0] == "2010-01-01" and all(a[1] < b[0] for a, b in zip(seen, seen[1:], strict=False))

    items = account.get("/markets/calendar?kind=auction&days_ahead=30&days_back=0").json()["items"]
    assert [(i["title"], i["meta"]["reopening"], i["meta"]["offering"], i["meta"]["usual_time"]) for i in items] == [
        ("10-Year Note auction", True, None, True),
        ("3-Year Note auction", False, None, False),
    ]

    # The Treasury announces the size, moves the other auction by a day, and only the last weeks are read again.
    seen.clear()
    announced = auction("NEW", soon, "9-Year 10-Month", reopening="Yes", offeringAmount="39000000000")
    treasury(transport, [*past, announced], [auction("MOVE", later + timedelta(days=1), "3-Year")], seen)
    assert run_dataset("us-treasury-auctions").status == "success"
    assert len(seen) == 1 and seen[0][0] > str(days_from_now(-70))
    found = stored("us-treasury-auctions")
    assert len(found) == 10 and f"MOVE:{later}" not in found
    assert found[f"NEW:{soon}"].meta["offering"] == 39e9 and found[f"NEW:{soon}"].meta["usual_time"] is False


def test_results_are_compared_with_the_six_before(transport, account):
    notes = [auction(f"N{i}", days_from_now(-30 * (8 - i)), cover=2.0 + i / 10) for i in range(8)]
    bills = [
        auction(f"B{i}", days_from_now(-7 * (3 - i)), "13-Week", "Bill", cover=3, highYield="", highRate="4.100",
                investmentRate="4.200")
        for i in range(3)
    ]  # fmt: skip
    treasury(transport, notes + bills)
    assert run_dataset("us-treasury-auctions").status == "success"

    data = account.get("/markets/auctions?days=75").json()
    assert data["compared_with"] == 6 and [s["key"] for s in data["securities"]] == ["bill-13w", "note-10y"]
    found = {r["cusip"]: r for r in data["results"]}
    assert set(found) == {"N6", "N7", "B0", "B1", "B2"} and data["results"][0]["cusip"] == "B2"
    assert found["N7"]["bid_to_cover"] == 2.7
    assert found["N7"]["bid_to_cover_usual"] == pytest.approx(2.35)  # 2.1 to 2.6, without the auction itself
    assert found["N6"]["bid_to_cover_usual"] == pytest.approx(2.25)
    assert found["B2"]["bid_to_cover_usual"] is None and found["B2"]["rate_kind"] == "discount"
    assert data["sources"][0]["dataset"] == "us-treasury-auctions"

    history = account.get("/markets/auctions/note-10y?years=1").json()
    assert history["name"] == "10-Year Note" and [p["bid_to_cover"] for p in history["points"]] == [
        2.0, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7,
    ]  # fmt: skip
    assert account.get("/markets/auctions/note-4y").status_code == 404
    assert account.get("/markets/auctions/note-10y?years=99").status_code == 422


def test_average_of_the_values_before():
    assert recent_average([1, 2, 3, 4], 2) == [None, None, 1.5, 2.5]
    assert recent_average([1, None, 3, 4, 5], 2) == [None, None, None, None, 3.5]
    assert recent_average([]) == []


# --- The agenda -----------------------------------------------------------------------------------


def test_the_agenda_filters_and_shows_the_latest_value_once(transport, account):
    council = "Governing Council of the ECB: monetary policy meeting (Day 2), followed by press conference"
    meetings = "".join(f"<dt>{days_from_now(d):%d/%m/%Y}</dt><dd>{council}</dd>" for d in (-5, 10, 60))
    serve(transport, f"<dl>{meetings}</dl>")
    assert run_dataset("ecb-calendar").status == "success"
    serve(transport, ical((BEA[0][0], f"{days_from_now(12):%Y%m%d}T133000Z"),
                          ("Personal Income and Outlays\\, May 2031", f"{days_from_now(12):%Y%m%d}T133000Z"),
                          ("U.S. International Trade in Goods and Services\\, May 2031",
                           f"{days_from_now(14):%Y%m%d}T133000Z")))  # fmt: skip
    assert run_dataset("bea-calendar").status == "success"

    everything = account.get("/markets/calendar?days_back=365&days_ahead=90").json()
    times = [i["scheduled_at"] for i in everything["items"]]
    assert times == sorted(times) and not everything["truncated"]
    assert {"filing", "policy", "release"} <= {i["kind"] for i in everything["items"]}  # filings of demo companies
    ecb = [i for i in everything["items"] if i["dataset"] == "ecb-calendar"]
    assert [i["latest"] is not None for i in ecb] == [False, True, False]  # only the next decision
    assert ecb[1]["latest"]["name"] == "Deposit facility rate" and ecb[1]["latest"]["value"] == 2.5
    until = {s["provenance"]["dataset"]: s["until"] for s in everything["sources"]}
    assert until["ecb-calendar"][:10] == str(days_from_now(60)) and until["fed-calendar"] is None
    counts = {d["code"]: d["counts"] for d in account.get("/datalab/datasets").json()["items"]}
    assert counts["ecb-calendar"]["events"] == 3 and counts["demo"]["events"] == 0  # its filings are documents

    def titles(query: str) -> list[str]:
        return [i["title"] for i in account.get(f"/markets/calendar?days_back=0&days_ahead=90{query}").json()["items"]]

    assert titles("&region=US&major=true") == [
        "U.S. GDP, advance estimate", "U.S. personal income, spending and PCE prices",
    ]  # fmt: skip
    assert titles("&region=EA") == ["ECB interest rate decision"] * 2
    assert "U.S. international trade" in titles("&kind=release")
    assert account.get("/markets/calendar?kind=party").status_code == 422
    assert account.get("/markets/calendar?region=XX").status_code == 422
