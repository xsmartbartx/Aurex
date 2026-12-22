"""OECD connector contract with recorded responses, and the macro comparison across Eurostat and OECD economies."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from core.db import system_session
from core.errors import ValidationFailure
from modules.datalab import access
from modules.datalab.ingestion import run_dataset
from modules.datalab.models import Dataset, Series
from modules.processing import series as calc

NEW_CPI, OLD_CPI, UNEMP, GDP = (
    "DF_PRICES_C2018_ALL",
    "DF_PRICES_ALL",
    "DF_IALFS_UNE_M",
    "DF_QNA_EXPENDITURE_GROWTH_OECD",
)
AREAS = ("USA", "GBR", "JPN", "CAN", "CHE", "SWE", "NOR", "KOR")
RECORDED = {
    NEW_CPI: [
        ("JPN", "2023-01", "4.3", "A"),
        ("JPN", "2023-12", "2.6", "A"),
        ("JPN", "2024-01", "2.2", "A"),
        ("JPN", "2024-02", "2.8", "P"),
    ],
    # Japan is in both flows until it leaves the older one; the United States is only in the older one.
    OLD_CPI: [("JPN", "2024-01", "9.9", "A"), ("USA", "2023-01", "6.4", "A"), ("USA", "2024-01", "3.1", "A")],
    UNEMP: [("USA", "2024-01", "3.7", "A"), ("JPN", "2024-01", "2.4", "U"), ("KOR", "2024-01", "NaN", "M")],
    GDP: [("USA", "2023-Q3", "2.9", "A"), ("USA", "2023-Q4", "3.1", "A"), ("USA", "2022-Q4", "0.7", "A")],
}


def recorded(overrides: dict[str, list[tuple]] | None = None, seen: list[httpx.Request] | None = None):
    data = {**RECORDED, **(overrides or {})}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "sdmx.oecd.org"
        if seen is not None:
            seen.append(request)
        flow = request.url.path.split("/")[-2].split("@")[1].split(",")[0]
        lines = ["DATAFLOW,REF_AREA,FREQ,TIME_PERIOD,OBS_VALUE,OBS_STATUS"]
        lines += [f"OECD:{flow}(1.0),{a},x,{t},{v},{s}" for a, t, v, s in data[flow]]
        return httpx.Response(200, text="\n".join(lines) + "\n")

    return handler


def every_area() -> dict[str, list[tuple]]:
    """RECORDED plus one older value for every economy, so every series has data."""
    old = {
        flow: rows + [(a, "2020-Q1" if flow == GDP else "2020-01", "1.0", "A") for a in AREAS]
        for flow, rows in RECORDED.items()
    }
    old[UNEMP] = [row for row in old[UNEMP] if row[0] != "CHE"]
    return old


def points(scope, code: str, **kwargs):
    with system_session() as session:
        return access.series_data(session, scope, code, **kwargs)


@pytest.fixture(autouse=True)
def _fresh(empty_dataset):
    empty_dataset("oecd-macro")


def test_flows_are_merged_and_values_carry_status_and_publication_estimates(transport, account):
    seen: list[httpx.Request] = []
    transport(recorded(seen=seen))
    run = run_dataset("oecd-macro")
    # 4 + 3 prices, one of them in both flows; 3 rates, one not available; 3 quarters.
    assert run.status == "success" and run.stored["observations"] == 6 + 2 + 3

    assert len(seen) == 4  # one request per flow: the API allows few per hour
    assert "csv" in seen[0].headers["accept"] and seen[0].url.params["startPeriod"] == "2000-01-01"
    asked = [set(r.url.path.rsplit("/", 1)[-1].replace("Q..", "").split(".")[0].split("+")) for r in seen]
    assert asked[0] == set(AREAS) and asked[2] == set(AREAS) - {"CHE"}

    with system_session() as session:
        codes = set(session.scalars(select(Series.code).where(Series.code.like("OECD:%"))))
    assert len(codes) == 23 and "OECD:UNEMP:CH" not in codes

    scope = account.scope()
    japan = points(scope, "OECD:CPI:JP")
    assert [(p.t.date().isoformat(), p.v, p.q) for p in japan.points] == [
        ("2023-01-31", 4.3, "validated"),
        ("2023-12-31", 2.6, "validated"),
        ("2024-01-31", 2.2, "validated"),  # the COICOP 2018 flow wins over the older one
        ("2024-02-29", 2.8, "estimated"),
    ]
    assert japan.points[2].known_at == datetime(2024, 1, 31, tzinfo=UTC) + timedelta(days=60)
    assert "OECD" in japan.provenance.attribution and japan.provenance.license_class == "public"
    assert [p.v for p in points(scope, "OECD:CPI:US").points] == [6.4, 3.1]
    unemployment = points(scope, "OECD:UNEMP:JP").points[0]
    assert unemployment.q == "suspect"
    assert unemployment.known_at == datetime(2024, 1, 31, tzinfo=UTC) + timedelta(days=90)


def test_the_oecd_is_cited_in_its_required_format(transport, account):
    transport(recorded())
    run_dataset("oecd-macro")
    with system_session() as session:
        read = session.scalar(select(Dataset.last_success_at).where(Dataset.code == "oecd-macro"))
    day = f"{read.day} {read:%B} {read.year}"

    macro = account.get("/markets/macro", params={"date": "2024-06-01"}).json()["sources"]
    listed = {d["code"]: d["license"] for d in account.get("/datalab/datasets").json()["items"]}
    shown = [
        next(s["attribution"] for s in macro if s["dataset"] == "oecd-macro"),
        points(account.scope(), "OECD:CPI:JP").provenance.attribution,
        listed["oecd-macro"]["attribution"],
    ]
    export = account.get("/markets/series/OECD:CPI:JP/export", params={"range": "MAX"}).text
    assert len(set(shown)) == 1
    citation = shown[0]
    # OECD (year), (dataset name), (data source) DOI or URL (accessed on (date)), then the notice on adaptations.
    assert citation.startswith(f'OECD ({read.year}), "Consumer price indices (CPIs, HICPs), COICOP 2018"')
    assert f"OECD Data Explorer, https://data-explorer.oecd.org (accessed on {day}), CC BY 4.0." in citation
    assert "Adapted by AUREX; not an official view of the OECD" in citation
    assert f"(accessed on {day})" in export
    assert "{" not in "".join(lic["attribution"] for lic in listed.values())  # every placeholder is filled in

    assert access.cite("({year}, accessed on {accessed})", None) == "(year, accessed on date of import)"
    assert access.cite("Source: Eurostat.", read) == "Source: Eurostat."


def test_later_runs_fetch_a_window_and_an_added_economy_its_full_history(transport):
    transport(recorded(every_area()))
    run_dataset("oecd-macro")
    seen: list[httpx.Request] = []
    transport(recorded(every_area(), seen=seen))
    assert run_dataset("oecd-macro").stored["observations"] == 0  # nothing new
    with system_session() as session:
        dataset = session.scalar(select(Dataset).where(Dataset.code == "oecd-macro"))
        window = (dataset.latest_ref_time - timedelta(days=800)).date().isoformat()
        assert {r.url.params["startPeriod"] for r in seen} == {window}  # Switzerland's missing rate is no new series
        original = dataset.config
        dataset.config = {**original, "areas": {**original["areas"], "AUS": ["AU", "Australia"]}}
    try:
        seen.clear()
        run_dataset("oecd-macro")
        assert {r.url.params["startPeriod"] for r in seen} == {"2000-01-01"}
    finally:
        with system_session() as session:
            session.scalar(select(Dataset).where(Dataset.code == "oecd-macro")).config = original


@pytest.mark.parametrize(
    "override",
    [
        {UNEMP: [("XXX", "2024-01", "1.0", "A")]},  # an area that was not requested
        {UNEMP: [("USA", "2024-01", "1.0", "A"), ("USA", "2024-01", "2.0", "A")]},  # an ambiguous key
        {UNEMP: [("USA", "2024-01", "n/a", "A")]},
    ],
)
def test_unexpected_values_fail_the_run(transport, override):
    transport(recorded(override))
    failed = run_dataset("oecd-macro")
    assert failed.status == "failed" and failed.error_code == "validation_failed"


def test_an_error_page_fails_the_run(transport):
    transport(lambda request: httpx.Response(200, text="<html>maintenance</html>"))
    assert run_dataset("oecd-macro").error_code == "validation_failed"


def test_level_changes_compare_periods_and_never_substitute_an_older_one():
    months = [(date(2023, 2, 28), 5.0), (date(2024, 1, 31), 3.0), (date(2024, 2, 29), 2.5)]
    assert calc.level_changes(months, "M") == {
        "date": date(2024, 2, 29),
        "value": 2.5,
        "change": -0.5,
        "change_1y": -2.5,
    }
    gap = [(date(2023, 12, 31), 3.0), (date(2024, 2, 29), 2.5)]  # January is missing
    assert calc.level_changes(gap, "M")["change"] is None and calc.level_changes(gap, "M")["change_1y"] is None
    for quarter, before in [((3, 31), (2023, 12, 31)), ((6, 30), (2024, 3, 31)), ((9, 30), (2024, 6, 30))]:
        found = calc.level_changes([(date(*before), 1.0), (date(2024, *quarter), 1.4)], "Q")
        assert found["change"] == 0.4
    assert calc.level_changes([], "M") is None
    with pytest.raises(ValidationFailure):
        calc.level_changes(months, "D")


def test_comparison_across_sources(transport, account):
    transport(recorded())
    run_dataset("oecd-macro")
    body = account.get("/markets/macro", params={"date": "2024-06-01"}).json()
    assert [i["key"] for i in body["indicators"]] == ["inflation", "unemployment", "gdp"]
    areas = {a["key"]: a for a in body["areas"]}
    assert len(areas) == 16 and areas["CH"]["values"]["unemployment"] is None

    japan = areas["JP"]["values"]["inflation"]
    assert japan == {
        "date": "2024-02-29",
        "value": 2.8,
        "change": 0.6,
        "change_1y": None,  # February 2023 is not in the data
        "quality": "estimated",
        "series": "OECD:CPI:JP",
        "symbol": "JP.CPI",
    }
    assert areas["US"]["values"]["gdp"]["change"] == 0.2 and areas["US"]["values"]["gdp"]["change_1y"] == 2.4
    assert "oecd-macro" in [s["dataset"] for s in body["sources"]]

    # On 15 April 2024 the February price index was not published yet (known 60 days after the month).
    before = account.get("/markets/macro", params={"date": "2024-04-15"}).json()
    value = next(a for a in before["areas"] if a["key"] == "JP")["values"]["inflation"]
    assert value["date"] == "2024-01-31" and value["change_1y"] == -2.1
    # The symbol opens the same series in Markets, where alerts are set.
    assert account.get("/markets/instruments/JP.CPI").json()["series"][0]["code"] == "OECD:CPI:JP"

    tomorrow = (datetime.now(UTC).date() + timedelta(days=1)).isoformat()
    assert account.get("/markets/macro", params={"date": tomorrow}).status_code == 422


def test_history_for_a_chart(transport, account):
    transport(recorded())
    run_dataset("oecd-macro")
    query = {"area": ["jp", "US", "CH"], "date": "2024-06-01", "years": 1}
    body = account.get("/markets/macro/inflation", params=query).json()
    assert [(s["area"], len(s["points"])) for s in body["series"]] == [("JP", 3), ("US", 1)]
    assert body["missing"] == [{"area": "CH", "name": "Switzerland"}]
    assert body["series"][0]["points"][0] == {"t": "2023-12-31", "v": 2.6}

    assert account.get("/markets/macro/wages", params={"area": "US"}).status_code == 404
    for bad in ({"area": "ZZ"}, {"area": ["US", "EA", "UK", "JP", "CA", "KR", "CH"]}, {"area": "US", "years": 99}, {}):
        assert account.get("/markets/macro/inflation", params=bad).status_code == 422
