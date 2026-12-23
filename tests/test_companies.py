"""Company comparison: point-in-time figures, currencies kept apart, access and limits."""

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, select

from core.db import system_session
from core.types import utcnow
from modules.datalab.models import Dataset, Entity, Fact

COMPARE = "/intelligence/companies/compare"


@pytest.fixture
def filer():
    """A company with two annual reports; the second restates the first, and a proxy statement rounds a figure."""
    with system_session() as session:
        dataset = session.scalar(select(Dataset).where(Dataset.code == "sec-companies"))
        entity = Entity(
            key=f"cik:test-{uuid4().hex[:8]}", name="Restated Corp", ticker="RSTD", dataset_id=dataset.id, tracked=True
        )
        session.add(entity)
        session.flush()
        for concept, value, year, filed, form in (
            ("Revenues", 1000, 2023, date(2024, 2, 1), "10-K"),
            ("NetIncomeLoss", 100, 2023, date(2024, 2, 1), "10-K"),
            ("Revenues", 1200, 2024, date(2025, 2, 1), "10-K"),
            ("NetIncomeLoss", 180, 2024, date(2025, 2, 1), "10-K"),
            ("Revenues", 960, 2023, date(2025, 2, 1), "10-K"),
            ("NetIncomeLoss", 200, 2024, date(2025, 4, 1), "DEF 14A"),
            ("NetIncomeLoss", 200, 2024, date(2025, 5, 1), "DEF 14C"),
        ):
            session.add(
                Fact(
                    entity_id=entity.id,
                    dataset_id=dataset.id,
                    concept=concept,
                    unit="USD",
                    value=Decimal(value),
                    period_start=date(year, 1, 1),
                    period_end=date(year, 12, 31),
                    form=form,
                    accession=f"{form}-{filed}",
                    filed_at=filed,
                )
            )
        entity_id = entity.id
    yield entity_id
    with system_session() as session:
        session.execute(delete(Entity).where(Entity.id == entity_id))


def _row(response, entity_id):
    assert response.status_code == 200, response.text
    return next((c for c in response.json()["companies"] if c["id"] == str(entity_id)), None)


def test_comparison_lists_every_tracked_company_with_its_source(make_account):
    data = make_account().get(COMPARE).json()
    assert data["basis"] == "latest" and data["date"] == utcnow().date().isoformat()
    assert data["companies"] and data["engine_version"]
    keys = {m["key"] for m in data["metrics"]}
    assert {m["group"] for m in data["metrics"]} == {g["key"] for g in data["groups"]}
    assert not keys & {"eps_diluted", "revenue_cagr_3y"}  # they need whole fiscal years
    for company in data["companies"]:
        assert set(company["values"]) == keys
    demo = [c for c in data["companies"] if c["ticker"].endswith(".DEMO")]
    assert demo and all(c["demonstration"] for c in demo)
    margin = demo[0]["values"]["net_margin"]
    assert margin["unit"] == "percent" and margin["definition"] == "net_income / revenue"
    assert demo[0]["values"]["rd_to_revenue"] is None  # not reported: a gap, not a zero
    assert any(s["license_class"] == "demonstration" for s in data["sources"])


def test_a_past_day_shows_the_figures_as_filed_then(make_account, filer):
    account = make_account()
    then = _row(account.get(COMPARE, params={"basis": "annual", "date": "2024-06-01"}), filer)
    assert (then["fiscal_year"], then["filed_at"]) == (2023, "2024-02-01")
    assert then["values"]["revenue"]["value"] == 1000
    now = _row(account.get(COMPARE, params={"basis": "annual"}), filer)
    assert (now["fiscal_year"], now["filed_at"]) == (2024, "2025-02-01")
    assert now["values"]["net_income"]["value"] == 180  # not the rounded figure of the proxy statement
    assert now["values"]["revenue_growth"]["value"] == pytest.approx(25.0)  # against the restated 960
    assert _row(account.get(COMPARE, params={"date": "2024-01-31"}), filer) is None  # nothing had been filed


def test_history_by_fiscal_year(make_account, filer):
    account = make_account()
    orca = next(c for c in account.get(COMPARE).json()["companies"] if c["ticker"] == "ORCA.DEMO")
    chosen = [str(filer), orca["id"]]
    data = account.get(f"{COMPARE}/revenue", params={"company": chosen, "years": 5}).json()
    assert [s["id"] for s in data["series"]] == chosen and data["missing"] == []
    assert [(p["fiscal_year"], p["v"]) for p in data["series"][0]["points"]] == [(2023, 960), (2024, 1200)]
    assert len(data["series"][1]["points"]) == 5
    gaps = account.get(f"{COMPARE}/total_debt", params={"company": chosen}).json()
    assert [m["name"] for m in gaps["missing"]] == ["Restated Corp"]
    past = account.get(f"{COMPARE}/revenue", params={"company": chosen[:1], "date": "2024-06-01"}).json()
    assert [p["v"] for p in past["series"][0]["points"]] == [1000]


def test_comparison_refuses_bad_input_and_anonymous_requests(make_account, filer):
    account = make_account()
    tomorrow = (utcnow().date() + timedelta(days=2)).isoformat()
    assert account.get(COMPARE, params={"date": tomorrow}).status_code == 422
    assert account.get(COMPARE, params={"basis": "quarterly"}).status_code == 422
    assert account.get(f"{COMPARE}/price", params={"company": str(filer)}).status_code == 404
    assert account.get(f"{COMPARE}/revenue").status_code == 422
    assert account.get(f"{COMPARE}/revenue", params={"company": str(uuid4())}).status_code == 404
    assert account.get(f"{COMPARE}/revenue", params={"company": str(filer), "years": 40}).status_code == 422
    seven = [str(uuid4()) for _ in range(7)]
    assert account.get(f"{COMPARE}/revenue", params={"company": seven}).status_code == 422
    account.client.cookies.clear()
    assert account.get(COMPARE).status_code == 401
