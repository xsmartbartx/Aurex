"""Eurostat connector contract with recorded responses: areas, flags, publication estimates, revisions."""

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from core.db import system_session
from modules.datalab import access
from modules.datalab.ingestion import run_dataset
from modules.datalab.models import Dataset, Series
from modules.graph import seed as graph_seed
from modules.graph.models import GraphNode

HEADER = "DATAFLOW,LAST UPDATE,freq,geo,TIME_PERIOD,OBS_VALUE,OBS_FLAG,CONF_STATUS"
RECORDED = {
    "prc_hicp_minr": [
        ("PL", "2024-01", "3.9", ""),
        ("PL", "2024-02", "2.8", "e"),
        ("DE", "2024-01", "3.1", ""),
        ("EA21", "2024-01", "2.8", ""),
        ("FR", "2024-01", "", "c"),  # confidential: no value
    ],
    "une_rt_m": [("PL", "2024-01", "2.9", "")],
    "namq_10_gdp": [("PL", "2023-Q4", "1.0", "p"), ("EU27_2020", "2023-Q4", "0.4", "u")],
}


def recorded(overrides: dict[str, list[tuple]] | None = None, seen: list[httpx.Request] | None = None):
    data = {**RECORDED, **(overrides or {})}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        dataset = request.url.path.split("/")[-2]
        lines = [HEADER] + [
            f"ESTAT:{dataset.upper()}(1.0),01/12/26 11:00:00,x,{g},{t},{v},{f}," for g, t, v, f in data[dataset]
        ]
        return httpx.Response(200, text="\n".join(lines) + "\n")

    return handler


def points(scope, code: str, **kwargs):
    with system_session() as session:
        return access.series_data(session, scope, code, **kwargs)


def test_indicators_by_area_with_flags_and_publication_estimates(transport, account):
    seen: list[httpx.Request] = []
    transport(recorded(seen=seen))
    run = run_dataset("eurostat-macro")
    assert run.status == "success" and run.stored["observations"] == 7  # the confidential value is skipped

    # One request per indicator, every area in it, from the configured start.
    assert [r.url.path.rsplit("/", 2)[-2] for r in seen] == ["prc_hicp_minr", "une_rt_m", "namq_10_gdp"]
    key = seen[0].url.path.rsplit("/", 1)[-1]
    assert key.startswith("M.RCH_A.TOTAL.")
    assert set(key.removeprefix("M.RCH_A.TOTAL.").split("+")) == {
        "EA21",
        "EU27_2020",
        "DE",
        "FR",
        "IT",
        "ES",
        "NL",
        "PL",
    }
    assert seen[0].url.params["format"] == "SDMX-CSV" and seen[0].url.params["startPeriod"] == "2000-01-01"
    with system_session() as session:
        codes = set(session.scalars(select(Series.code).where(Series.code.like("ESTAT:%"))))
    assert len(codes) == 24 and {"ESTAT:HICP:PL", "ESTAT:UNEMP:EA", "ESTAT:GDP:EU"} <= codes

    scope = account.scope()
    hicp = points(scope, "ESTAT:HICP:PL")
    assert [(p.t.date().isoformat(), p.v, p.q) for p in hicp.points] == [
        ("2024-01-31", 3.9, "validated"),
        ("2024-02-29", 2.8, "estimated"),
    ]
    # Known 60 days after the month (Eurostat states no time per value), never in the future.
    assert hicp.points[0].known_at == datetime(2024, 3, 31, tzinfo=UTC)
    assert hicp.series.unit == "percent" and hicp.series.name == "Poland HICP inflation, annual rate"
    assert "Eurostat" in hicp.provenance.attribution and hicp.provenance.license_class == "public"

    gdp = points(scope, "ESTAT:GDP:PL").points
    assert [(p.t.date().isoformat(), p.v, p.q) for p in gdp] == [("2023-12-31", 1.0, "estimated")]
    assert gdp[0].known_at == datetime(2023, 12, 31, tzinfo=UTC) + timedelta(days=100)
    assert points(scope, "ESTAT:GDP:EU").points[0].q == "suspect"  # low reliability


AREAS = ("EA21", "EU27_2020", "DE", "FR", "IT", "ES", "NL", "PL")
EVERY_AREA = {  # one older value for every area, so every series has data
    dataset: rows + [(geo, "2023-Q1" if dataset == "namq_10_gdp" else "2023-01", "1.0", "") for geo in AREAS]
    for dataset, rows in RECORDED.items()
}


def test_revisions_are_kept_and_later_runs_fetch_a_window(transport, account):
    transport(recorded(EVERY_AREA))
    run_dataset("eurostat-macro")
    seen: list[httpx.Request] = []
    transport(recorded(EVERY_AREA, seen=seen))
    assert run_dataset("eurostat-macro").stored["observations"] == 0  # nothing new

    with system_session() as session:
        latest = session.scalar(select(Dataset.latest_ref_time).where(Dataset.code == "eurostat-macro"))
    assert seen[0].url.params["startPeriod"] == (latest - timedelta(days=800)).date().isoformat()

    revised = [row for row in EVERY_AREA["prc_hicp_minr"] if row[:2] != ("PL", "2024-02")]
    transport(recorded({**EVERY_AREA, "prc_hicp_minr": [*revised, ("PL", "2024-02", "2.9", "")]}))
    assert run_dataset("eurostat-macro").stored["observations"] == 1
    scope = account.scope()
    now = points(scope, "ESTAT:HICP:PL").points
    before = points(scope, "ESTAT:HICP:PL", as_of=datetime.now(UTC) - timedelta(minutes=5)).points
    assert [(p.v, p.version, p.q) for p in now][-2:] == [(3.9, 1, "validated"), (2.9, 2, "validated")]
    assert [p.v for p in before][-2:] == [3.9, 2.8]  # what was known before the revision


def test_unexpected_responses_fail_the_run(transport):
    transport(lambda request: httpx.Response(200, text="<html>maintenance</html>"))
    failed = run_dataset("eurostat-macro")
    assert failed.status == "failed" and failed.error_code == "validation_failed"

    transport(recorded({"une_rt_m": [("XK", "2024-01", "1.0", "")]}))  # an area that was not requested
    assert run_dataset("eurostat-macro").error_code == "validation_failed"

    transport(recorded({"une_rt_m": [("PL", "2024-01", "n/a", "")]}))
    assert run_dataset("eurostat-macro").error_code == "validation_failed"
    transport(recorded())
    assert run_dataset("eurostat-macro").status == "success"  # the dataset recovers on the next good run


def test_the_graph_uses_live_euro_area_inflation(transport):
    transport(recorded())
    run_dataset("eurostat-macro")
    with system_session() as session:
        graph_seed.refresh(session)
        node = session.scalar(select(GraphNode).where(GraphNode.key == "indicator:hicp", GraphNode.tenant_id.is_(None)))
        assert session.get(Series, node.series_id).code == "ESTAT:HICP:EA"
