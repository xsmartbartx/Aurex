"""Companies side by side, from the figures in their own filings.

Every filing date is stored, so a past day shows what an investor could have read then, without the restatements
filed later.
"""

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from core.errors import NotFound, ValidationFailure
from core.types import Scope, utcnow
from modules.datalab import access
from modules.processing import ENGINE_VERSION
from modules.processing import fundamentals as fnd

BASES = ("latest", "annual")
MAX_COMPANIES = 100
MAX_CHART_COMPANIES = 6
MAX_YEARS = 15

# key, name, group, definition
METRICS: tuple[tuple[str, str, str, str], ...] = (
    ("revenue", "Revenue", "growth", "Revenue as reported."),
    ("revenue_growth", "Revenue growth", "growth", "Revenue against the 12 months before."),
    ("revenue_cagr_3y", "3-year growth", "growth", "Average annual revenue growth over three fiscal years."),
    ("net_income", "Net income", "growth", "Net income attributable to the company, as reported."),
    ("eps_diluted", "Diluted EPS", "growth", "Diluted earnings per share, as reported for a fiscal year."),
    ("gross_margin", "Gross margin", "profitability", "Gross profit / revenue."),
    ("operating_margin", "Operating margin", "profitability", "Operating income / revenue."),
    ("net_margin", "Net margin", "profitability", "Net income / revenue."),
    ("return_on_equity", "Return on equity", "profitability", "Net income / equity at the end of the period."),
    ("return_on_assets", "Return on assets", "profitability", "Net income / total assets at the end of the period."),
    ("rd_to_revenue", "R&D to revenue", "profitability", "Research and development expense / revenue."),
    ("operating_cash_flow", "Operating cash flow", "cash", "Net cash from operating activities, as reported."),
    ("free_cash_flow", "Free cash flow", "cash", "Operating cash flow - capital expenditure."),
    ("fcf_margin", "FCF margin", "cash", "Free cash flow / revenue."),
    ("capex_to_revenue", "Capex to revenue", "cash", "Capital expenditure / revenue."),
    ("shareholder_returns", "Dividends + buybacks", "cash", "Dividends paid + shares repurchased."),
    (
        "total_debt",
        "Total debt",
        "balance",
        "Long-term debt + its current portion, without other short-term borrowing.",
    ),
    ("net_debt", "Net debt", "balance", "Total debt - cash and equivalents. Negative means more cash than debt."),
    ("debt_to_equity", "Debt to equity", "balance", "Total debt / equity."),
    ("interest_coverage", "Interest coverage", "balance", "Operating income / interest expense."),
    ("current_ratio", "Current ratio", "balance", "Current assets / current liabilities."),
)
ANNUAL_ONLY = {"revenue_cagr_3y", "eps_diluted"}  # they need whole fiscal years
GROUPS = (("growth", "Growth"), ("profitability", "Profitability"), ("cash", "Cash"), ("balance", "Balance sheet"))


def _day(on: date | None) -> date:
    today = utcnow().date()
    if on is not None and on > today:
        raise ValidationFailure("The date cannot be in the future")
    return on or today


def _company(entity: Any, source: Any) -> dict[str, Any]:
    return {
        "id": entity.id,
        "name": entity.name,
        "ticker": entity.ticker,
        "industry": entity.sector or entity.industry,
        "demonstration": source.license_class == "demonstration",
    }


def compare(session: Session, scope: Scope, *, basis: str = "latest", on: date | None = None) -> dict[str, Any]:
    """Every tracked company with its key figures: over the latest 12 months or the latest fiscal year filed by a
    day, and the change against the year before."""
    if basis not in BASES:
        raise ValidationFailure("Unknown basis", details={"allowed": list(BASES)})
    day = _day(on)
    metrics = [m for m in METRICS if basis == "annual" or m[0] not in ANNUAL_ONLY]
    entities = access.find_entities(session, scope, tracked=True, limit=MAX_COMPANIES)
    facts = access.facts_by_entity(session, scope, [e.id for e in entities], as_of=day)
    companies, sources = [], {}
    for entity in entities:
        rows, source = facts.get(entity.id, ([], None))
        periods = fnd.last_twelve_months(rows) if basis == "latest" else fnd.annual_statements(rows, max_years=4)
        if not periods:
            continue
        values = fnd.measures(periods)[0]
        sources.setdefault(source.dataset, source)
        companies.append(
            {
                **_company(entity, source),
                "period_end": periods[0]["period_end"],
                "fiscal_year": periods[0]["fiscal_year"],
                "filed_at": next(i["filed_at"] for k in ("net_income", "revenue") if (i := periods[0]["items"].get(k))),
                "values": {key: values.get(key) for key, *_ in metrics},
            }
        )
    return {
        "date": day,
        "basis": basis,
        "engine_version": ENGINE_VERSION,
        "groups": [{"key": key, "name": name} for key, name in GROUPS],
        "metrics": [{"key": k, "name": n, "group": g, "definition": d} for k, n, g, d in metrics],
        "companies": companies,
        "sources": list(sources.values()),
    }


def history(
    session: Session,
    scope: Scope,
    metric: str,
    companies: Sequence[UUID],
    *,
    years: int = 10,
    on: date | None = None,
) -> dict[str, Any]:
    """One figure by fiscal year for a few companies, as filed by a day, for a chart."""
    found = next((m for m in METRICS if m[0] == metric), None)
    if found is None:
        raise NotFound("Unknown metric", details={"allowed": [m[0] for m in METRICS]})
    chosen = list(dict.fromkeys(companies))
    if not 1 <= len(chosen) <= MAX_CHART_COMPANIES:
        raise ValidationFailure(f"Choose 1 to {MAX_CHART_COMPANIES} companies")
    if not 1 <= years <= MAX_YEARS:
        raise ValidationFailure(f"Choose 1 to {MAX_YEARS} years")
    day = _day(on)
    entities = [access.get_entity(session, scope, entity_id) for entity_id in chosen]
    facts = access.facts_by_entity(session, scope, chosen, as_of=day)
    series, missing, sources = [], [], {}
    for entity in entities:
        rows, source = facts.get(entity.id, ([], None))
        periods = fnd.annual_statements(rows, max_years=years + 3)  # three more for the 3-year growth
        reported = [
            (period, table[metric])
            for period, table in list(zip(periods, fnd.measures(periods), strict=True))[:years]
            if metric in table
        ]
        if not reported:
            missing.append({"id": entity.id, "name": entity.name})
            continue
        sources.setdefault(source.dataset, source)
        points = [
            {"t": period["period_end"], "v": m["value"], "fiscal_year": period["fiscal_year"]} for period, m in reported
        ]
        series.append({**_company(entity, source), "unit": reported[0][1]["unit"], "points": points[::-1]})
    return {
        "metric": metric,
        "name": found[1],
        "definition": found[3],
        "date": day,
        "series": series,
        "missing": missing,
        "sources": list(sources.values()),
    }
