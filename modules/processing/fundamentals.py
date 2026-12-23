"""Fundamental analysis from reported facts. Every ratio names the facts it was computed from."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from core.concepts import CONCEPTS, DURATION_ITEMS, LABELS
from modules.processing import Calculation

ANNUAL_DAYS = (340, 380)
SAME_DAY = 10  # days; fiscal years of 52 or 53 weeks end on a slightly different day each year
NOT_ADDITIVE = {"eps_diluted", "shares_diluted"}  # quarters of these do not add up to a year


def _is_annual(start: date | None, end: date) -> bool:
    return start is not None and ANNUAL_DAYS[0] <= (end - start).days <= ANNUAL_DAYS[1]


def _by_concept(facts: Sequence[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for fact in facts:
        grouped.setdefault(fact["concept"], []).append(fact)
    return grouped


def fiscal_year(end: date) -> int:
    """The calendar year a fiscal year is named after. One that ends in the first days of January (a year of 52 or
    53 weeks) belongs to the year before."""
    return (end - timedelta(days=7)).year


def annual_statements(facts: Sequence[dict[str, Any]], *, max_years: int = 8) -> list[dict[str, Any]]:
    """Arrange reported facts into fiscal years, newest first.

    A fiscal year is any 12-month period for which revenue or net income was reported outside a quarterly report:
    some companies also give the last 12 months in every 10-Q, and those are not fiscal years. For each line
    item the first available concept in the preference list is used; the fact reference is kept.
    """
    by_concept = _by_concept(facts)
    periods: dict[date, date] = {}
    for item in ("revenue", "net_income"):
        for concept in CONCEPTS[item]:
            for fact in by_concept.get(concept, []):
                quarterly_report = (fact.get("form") or "").startswith("10-Q")
                if not quarterly_report and _is_annual(fact.get("period_start"), fact["period_end"]):
                    periods.setdefault(fact["period_end"], fact["period_start"])
    years = []
    for end in sorted(periods, reverse=True)[:max_years]:
        start = periods[end]
        items: dict[str, dict[str, Any]] = {}
        for item, concepts in CONCEPTS.items():
            for concept in concepts:
                match = next(
                    (
                        f
                        for f in by_concept.get(concept, [])
                        if f["period_end"] == end
                        and (
                            (
                                item in DURATION_ITEMS
                                and _is_annual(f.get("period_start"), end)
                                and abs((f["period_start"] - start).days) <= 10
                            )
                            or (item not in DURATION_ITEMS and f.get("period_start") is None)
                        )
                    ),
                    None,
                )
                if match:
                    items[item] = {
                        "value": Decimal(match["value"]),
                        "unit": match["unit"],
                        "concept": concept,
                        "label": LABELS[item],
                        "fact_id": match["id"],
                        "accession": match["accession"],
                        "filed_at": match["filed_at"],
                    }
                    break
        years.append({"period_end": end, "period_start": start, "fiscal_year": fiscal_year(end), "items": items})
    return years


def _year_before(day: date) -> date:
    return day.replace(year=day.year - 1, day=28 if (day.month, day.day) == (2, 29) else day.day)


def _flow(facts: Sequence[dict[str, Any]], start: date, end: date) -> dict[str, Any] | None:
    """The amount reported for a period, allowing for fiscal calendars that move by a few days."""
    best, distance = None, None
    for fact in facts:
        begin = fact.get("period_start")
        if begin is None:
            continue
        off = (abs((begin - start).days), abs((fact["period_end"] - end).days))
        if max(off) <= SAME_DAY and (distance is None or sum(off) < distance):
            best, distance = fact, sum(off)
    return best


def _to_date_end(by_concept: dict[str, list[dict[str, Any]]], year: dict[str, Any]) -> date | None:
    """End of the latest part of the next fiscal year already reported, counted from that year's start."""
    begin = year["period_end"] + timedelta(days=1)
    ends = [
        fact["period_end"]
        for item in ("revenue", "net_income")
        for concept in CONCEPTS[item]
        for fact in by_concept.get(concept, [])
        if fact.get("period_start") is not None
        and abs((fact["period_start"] - begin).days) <= SAME_DAY
        and (fact["period_end"] - begin).days < ANNUAL_DAYS[0]
    ]
    return max(ends, default=None)


def _twelve_months(
    by_concept: dict[str, list[dict[str, Any]]], year: dict[str, Any], end: date
) -> dict[str, Any] | None:
    """The 12 months to ``end``: a fiscal year, plus the part of the next one reported so far, less the same part of
    that fiscal year. A line item needs all three amounts under one concept; otherwise it is left out."""
    begin = year["period_end"] + timedelta(days=1)
    items: dict[str, dict[str, Any]] = {}
    for item, concepts in CONCEPTS.items():
        if item in NOT_ADDITIVE:
            continue
        for concept in concepts:
            facts = by_concept.get(concept, [])
            if item in DURATION_ITEMS:
                parts = [
                    _flow(facts, year["period_start"], year["period_end"]),
                    _flow(facts, begin, end),
                    _flow(facts, year["period_start"], _year_before(end)),
                ]
                if any(p is None for p in parts) or len({p["unit"] for p in parts}) != 1:
                    continue
                full, now, before = (Decimal(p["value"]) for p in parts)
                value = full + now - before
            else:
                parts = [f for f in facts if f.get("period_start") is None and abs((f["period_end"] - end).days) <= 3][
                    :1
                ]
                if not parts:
                    continue
                value = Decimal(parts[0]["value"])
            latest = max(parts, key=lambda p: p["filed_at"])
            items[item] = {
                "value": value,
                "unit": latest["unit"],
                "concept": concept,
                "label": LABELS[item],
                "fact_id": [p["id"] for p in parts] if len(parts) > 1 else parts[0]["id"],
                "accession": latest["accession"],
                "filed_at": latest["filed_at"],
            }
            break
    if not {"revenue", "net_income"} & set(items):
        return None
    return {
        "period_end": end,
        "period_start": _year_before(end) + timedelta(days=1),
        "fiscal_year": None,
        "items": items,
        "gaps": set(year["items"]) - set(items) - NOT_ADDITIVE,  # in the fiscal year, but not to date
    }


def last_twelve_months(facts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The latest 12 months reported and the 12 months before them, so companies with different fiscal years can be
    compared over nearly the same time. Right after an annual report they are the fiscal year itself."""
    years = annual_statements(facts, max_years=3)
    if not years:
        return []
    by_concept = _by_concept(facts)
    end = _to_date_end(by_concept, years[0])
    latest = _twelve_months(by_concept, years[0], end) if end else None
    if latest is None:
        return years[:2]
    before = None
    if len(years) > 1 and years[1]["fiscal_year"] == years[0]["fiscal_year"] - 1:
        before = _twelve_months(by_concept, years[1], _year_before(end))
    return [latest, before] if before else [latest]


def _ratio(
    name: str,
    numerator: Decimal | None,
    denominator: Decimal | None,
    *,
    unit: str,
    inputs: dict[str, Any],
    scale: int = 1,
) -> Calculation | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return Calculation(definition=name, inputs=inputs, output=float(numerator / denominator * scale), unit=unit)


def ratios(year: dict[str, Any], previous: dict[str, Any] | None = None) -> dict[str, Calculation]:
    """Ratios for one fiscal year. Missing inputs produce no ratio (a gap), never an estimate."""
    items = year["items"]
    prev = previous["items"] if previous else {}

    def val(name: str, source: dict = items) -> Decimal | None:
        return source[name]["value"] if name in source else None

    def positive(name: str) -> Decimal | None:
        """A ratio to negative equity has no meaning, so it becomes a gap."""
        value = val(name)
        return value if value is not None and value > 0 else None

    def refs(*names: str, source: dict = items, suffix: str = "") -> dict[str, Any]:
        return {
            f"{n}{suffix}": {
                "fact_id": source[n]["fact_id"],
                "value": float(source[n]["value"]),
                "period_end": year["period_end"].isoformat() if not suffix else previous["period_end"].isoformat(),
            }
            for n in names
            if n in source
        }

    out: dict[str, Calculation | None] = {}
    revenue, net, operating = val("revenue"), val("net_income"), val("operating_income")
    out["gross_margin"] = _ratio(
        "gross_profit / revenue",
        val("gross_profit"),
        revenue,
        unit="percent",
        inputs=refs("gross_profit", "revenue"),
        scale=100,
    )
    out["operating_margin"] = _ratio(
        "operating_income / revenue",
        operating,
        revenue,
        unit="percent",
        inputs=refs("operating_income", "revenue"),
        scale=100,
    )
    out["net_margin"] = _ratio(
        "net_income / revenue", net, revenue, unit="percent", inputs=refs("net_income", "revenue"), scale=100
    )
    if revenue is not None and val("revenue", prev):
        growth = (revenue / val("revenue", prev) - 1) * 100
        out["revenue_growth"] = Calculation(
            "revenue / previous_revenue - 1",
            {**refs("revenue"), **refs("revenue", source=prev, suffix="_previous")},
            float(growth),
            "percent",
        )
    ocf, capex = val("operating_cash_flow"), val("capex")
    if ocf is not None and capex is not None:
        fcf = ocf - capex
        out["free_cash_flow"] = Calculation(
            "operating_cash_flow - capex",
            refs("operating_cash_flow", "capex"),
            float(fcf),
            items["operating_cash_flow"]["unit"],
        )
        out["fcf_margin"] = _ratio(
            "(operating_cash_flow - capex) / revenue",
            fcf,
            revenue,
            unit="percent",
            inputs=refs("operating_cash_flow", "capex", "revenue"),
            scale=100,
        )
    # A sum without a part the company does report would be understated, so it becomes a gap.
    gaps = year.get("gaps", set())
    debt_parts = [n for n in ("debt_long_term", "debt_current") if n in items]
    if [items[n]["concept"] for n in debt_parts] == ["LongTermDebt", "LongTermDebtCurrent"]:
        debt_parts = ["debt_long_term"]  # the first includes the second
    if "debt_long_term" in items and "debt_current" not in gaps:
        parts = " + ".join(debt_parts)
        debt = sum((items[n]["value"] for n in debt_parts), Decimal(0))
        out["total_debt"] = Calculation(
            parts,
            refs(*debt_parts),
            float(debt),
            items[debt_parts[0]]["unit"],
            notes=() if len(debt_parts) == 2 else ("one debt component not reported",),
        )
        out["debt_to_equity"] = _ratio(
            f"({parts}) / equity", debt, positive("equity"), unit="ratio", inputs=refs(*debt_parts, "equity")
        )
        if val("cash") is not None:
            out["net_debt"] = Calculation(
                f"{parts} - cash", refs(*debt_parts, "cash"), float(debt - val("cash")), items["cash"]["unit"]
            )
    out["interest_coverage"] = _ratio(
        "operating_income / interest_expense",
        operating,
        val("interest_expense"),
        unit="ratio",
        inputs=refs("operating_income", "interest_expense"),
    )
    out["return_on_equity"] = _ratio(
        "net_income / equity", net, positive("equity"), unit="percent", inputs=refs("net_income", "equity"), scale=100
    )
    out["return_on_assets"] = _ratio(
        "net_income / assets", net, val("assets"), unit="percent", inputs=refs("net_income", "assets"), scale=100
    )
    out["rd_to_revenue"] = _ratio(
        "rd_expense / revenue",
        val("rd_expense"),
        revenue,
        unit="percent",
        inputs=refs("rd_expense", "revenue"),
        scale=100,
    )
    out["capex_to_revenue"] = _ratio(
        "capex / revenue", capex, revenue, unit="percent", inputs=refs("capex", "revenue"), scale=100
    )
    returned = [n for n in ("dividends_paid", "buybacks") if n in items]
    if returned and not gaps & {"dividends_paid", "buybacks"}:
        out["shareholder_returns"] = Calculation(
            " + ".join(returned),
            refs(*returned),
            float(sum((items[n]["value"] for n in returned), Decimal(0))),
            items[returned[0]]["unit"],
            notes=() if len(returned) == 2 else ("only one of dividends and repurchases is reported",),
        )
    out["current_ratio"] = _ratio(
        "assets_current / liabilities_current",
        val("assets_current"),
        val("liabilities_current"),
        unit="ratio",
        inputs=refs("assets_current", "liabilities_current"),
    )
    return {k: v for k, v in out.items() if v is not None}


def _growth(now: Decimal, before: Decimal | None) -> float | None:
    """Percentage growth. From or to a negative amount there is none to state."""
    return float((now / before - 1) * 100) if before is not None and before > 0 and now >= 0 else None


def measures(periods: Sequence[dict[str, Any]]) -> list[dict[str, dict[str, Any]]]:
    """Line items and ratios of each period in one table, with the change against the period before it: in points
    for a percentage, as a difference for a multiple, as growth for an amount. ``periods`` run newest first."""
    tables: list[dict[str, dict[str, Any]]] = []
    for index, period in enumerate(periods):
        previous = periods[index + 1] if index + 1 < len(periods) else None
        if previous and period["fiscal_year"] and previous["fiscal_year"] != period["fiscal_year"] - 1:
            previous = None
        table = {name: {"value": float(i["value"]), "unit": i["unit"]} for name, i in period["items"].items()}
        table |= {
            name: {"value": r.output, "unit": r.unit, "definition": r.definition}
            for name, r in ratios(period, previous).items()
        }
        base = periods[index + 3] if index + 3 < len(periods) else None
        if base and period["fiscal_year"] and base["fiscal_year"] == period["fiscal_year"] - 3:
            now, then = (p["items"].get("revenue", {}).get("value") for p in (period, base))
            if now is not None and then is not None and now > 0 and then > 0:
                rate = (float(now / then) ** (1 / 3) - 1) * 100
                table["revenue_cagr_3y"] = {"value": rate, "unit": "percent"}
        tables.append(table)
    for index, table in enumerate(tables):
        adjacent = index + 1 < len(tables) and (
            not periods[index]["fiscal_year"] or periods[index + 1]["fiscal_year"] == periods[index]["fiscal_year"] - 1
        )
        for name, measure in table.items():
            before = tables[index + 1].get(name) if adjacent else None
            measure["change"] = None
            if name == "net_debt":
                continue  # it moves around zero, so its growth says nothing
            if before is None or any(before.get(k) != measure.get(k) for k in ("unit", "definition")):
                continue  # for example debt with its current portion against debt without it
            if measure["unit"] in ("percent", "ratio"):
                measure["change"] = measure["value"] - before["value"]
            else:
                measure["change"] = _growth(Decimal(str(measure["value"])), Decimal(str(before["value"])))
    return tables


def analyze(facts: Sequence[dict[str, Any]], *, max_years: int = 6) -> dict[str, Any]:
    """Statements and ratios per fiscal year, plus the list of line items that were not reported."""
    years = annual_statements(facts, max_years=max_years + 1)
    result = []
    for index, year in enumerate(years[:max_years]):
        previous = years[index + 1] if index + 1 < len(years) else None
        if previous and previous["fiscal_year"] != year["fiscal_year"] - 1:
            previous = None  # a missing year in between: growth over two years is not annual growth
        result.append({**year, "ratios": ratios(year, previous)})
    latest = result[0]["items"] if result else {}
    return {"years": result, "missing": sorted(set(CONCEPTS) - set(latest)) if result else sorted(CONCEPTS)}
