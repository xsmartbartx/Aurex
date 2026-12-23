"""Financial engine against independently computed reference values."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from core.errors import ValidationFailure
from modules.processing import fundamentals as fnd
from modules.processing import series as calc

PRICES = [100.0, 102.0, 101.0, 105.0, 103.0, 108.0, 110.0, 107.0, 111.0, 115.0]


def test_returns_and_total_return():
    returns = calc.simple_returns(PRICES)
    assert returns[0] == pytest.approx(0.02)
    assert calc.total_return(PRICES) == pytest.approx(0.15)
    # Aggregation invariant: compounding period returns reproduces the total return.
    compounded = 1.0
    for r in returns:
        compounded *= 1 + r
    assert compounded - 1 == pytest.approx(calc.total_return(PRICES))


def test_moving_averages_reference_values():
    assert calc.sma(PRICES, 3)[:4] == [None, None, pytest.approx(101.0), pytest.approx(308 / 3)]
    ema = calc.ema(PRICES, 3)
    assert ema[2] == pytest.approx(101.0)
    assert ema[3] == pytest.approx(0.5 * 105 + 0.5 * 101)


def test_rsi_bounds_and_monotonic_series():
    assert calc.rsi([float(i) for i in range(1, 30)], 14)[-1] == 100.0
    values = calc.rsi(PRICES + PRICES[::-1], 5)
    assert all(v is None or 0 <= v <= 100 for v in values)


def test_volatility_reference():
    # Returns of [100, 110, 99]: +10%, -10%; sample standard deviation = 0.141421...
    assert calc.annualized_volatility([100, 110, 99], "A") == pytest.approx(0.1414213562, rel=1e-6)


def test_max_drawdown_reference():
    result = calc.max_drawdown([100, 120, 90, 95, 130, 117])
    assert result["depth"] == pytest.approx(-0.25)
    assert (result["peak"], result["trough"]) == (1, 2)
    assert calc.drawdown_series([100, 120, 90])[-1] == pytest.approx(-0.25)


def test_cagr_reference():
    assert calc.cagr([100, 121], [date(2020, 1, 1), date(2022, 1, 1)]) == pytest.approx(0.1, abs=2e-4)


def test_correlation_uses_common_dates_only():
    a = [(date(2024, 1, d), float(v)) for d, v in zip(range(1, 7), [10, 11, 12, 11, 13, 14], strict=True)]
    b = [(d, v * 2) for d, v in a]
    c = [(d, 100 - v) for d, v in a[:-1]]  # one date missing
    result = calc.correlation_matrix({"A": a, "B": b, "C": c})
    assert result["observations"] == 4
    assert result["matrix"][0][1] == pytest.approx(1.0)
    assert result["matrix"][0][2] < 0


def test_resample_weekly_ohlc():
    points = [
        {"t": datetime(2024, 1, d), "v": float(v), "o": None, "h": None, "l": None, "vol": 10.0}
        for d, v in [(1, 10), (2, 12), (3, 9), (8, 11), (9, 14)]
    ]
    bars = calc.resample(points, "1W")
    assert len(bars) == 2
    assert (bars[0]["o"], bars[0]["h"], bars[0]["l"], bars[0]["v"], bars[0]["vol"]) == (10, 12, 9, 9, 30)
    assert bars[1]["t"] == datetime(2024, 1, 9)


def test_indicator_rejects_unknown_definition():
    with pytest.raises(ValidationFailure):
        calc.indicator("exec", PRICES, 5)
    with pytest.raises(ValidationFailure):
        calc.indicator("sma", PRICES, 100000)


def _fact(i, concept, value, start, end, filed="2025-02-01", accession="A-1", form="10-K"):
    return {
        "id": i,
        "concept": concept,
        "unit": "USD",
        "value": Decimal(value),
        "period_start": date.fromisoformat(start) if start else None,
        "period_end": date.fromisoformat(end),
        "accession": accession,
        "form": form,
        "filed_at": date.fromisoformat(filed),
    }


FACTS = [
    _fact(1, "Revenues", "1000", "2024-01-01", "2024-12-31"),
    _fact(2, "Revenues", "800", "2023-01-01", "2023-12-31"),
    _fact(3, "NetIncomeLoss", "150", "2024-01-01", "2024-12-31"),
    _fact(4, "OperatingIncomeLoss", "200", "2024-01-01", "2024-12-31"),
    _fact(5, "InterestExpense", "25", "2024-01-01", "2024-12-31"),
    _fact(6, "NetCashProvidedByUsedInOperatingActivities", "260", "2024-01-01", "2024-12-31"),
    _fact(7, "PaymentsToAcquirePropertyPlantAndEquipment", "60", "2024-01-01", "2024-12-31"),
    _fact(8, "StockholdersEquity", "500", None, "2024-12-31"),
    _fact(9, "LongTermDebtNoncurrent", "300", None, "2024-12-31"),
    _fact(10, "LongTermDebtCurrent", "100", None, "2024-12-31"),
    _fact(11, "CashAndCashEquivalentsAtCarryingValue", "90", None, "2024-12-31"),
    _fact(12, "Revenues", "260", "2024-10-01", "2024-12-31"),  # a quarter must not be read as a year
]


def test_fundamental_ratios_reference_values():
    analysis = fnd.analyze(FACTS)
    year = analysis["years"][0]
    assert year["fiscal_year"] == 2024 and year["items"]["revenue"]["value"] == Decimal("1000")
    ratios = year["ratios"]
    assert ratios["revenue_growth"].output == pytest.approx(25.0)
    assert ratios["net_margin"].output == pytest.approx(15.0)
    assert ratios["operating_margin"].output == pytest.approx(20.0)
    assert ratios["free_cash_flow"].output == pytest.approx(200.0)
    assert ratios["debt_to_equity"].output == pytest.approx(0.8)
    assert ratios["net_debt"].output == pytest.approx(310.0)
    assert ratios["interest_coverage"].output == pytest.approx(8.0)
    assert ratios["return_on_equity"].output == pytest.approx(30.0)


def test_every_ratio_names_its_inputs_and_gaps_are_reported():
    analysis = fnd.analyze(FACTS)
    for ratio in analysis["years"][0]["ratios"].values():
        assert ratio.inputs and all("fact_id" in ref for ref in ratio.inputs.values())
        assert ratio.version
    assert "gross_profit" in analysis["missing"]  # not reported, so no gross margin is invented
    assert "gross_margin" not in analysis["years"][0]["ratios"]


# A company with a calendar year that has reported the first nine months of 2025.
NINE_MONTHS = [
    _fact(1, "Revenues", "1000", "2024-01-01", "2024-12-31"),
    _fact(2, "Revenues", "800", "2023-01-01", "2023-12-31", filed="2024-02-01"),
    _fact(3, "Revenues", "900", "2025-01-01", "2025-09-30", filed="2025-10-30", form="10-Q"),
    _fact(4, "Revenues", "700", "2024-01-01", "2024-09-30", filed="2025-10-30", form="10-Q"),
    _fact(5, "Revenues", "500", "2023-01-01", "2023-09-30", filed="2024-10-30", form="10-Q"),
    _fact(6, "Revenues", "310", "2025-07-01", "2025-09-30", filed="2025-10-30", form="10-Q"),
    _fact(7, "NetIncomeLoss", "150", "2024-01-01", "2024-12-31"),
    _fact(8, "NetIncomeLoss", "120", "2025-01-01", "2025-09-30", filed="2025-10-30", form="10-Q"),
    _fact(9, "NetIncomeLoss", "90", "2024-01-01", "2024-09-30", filed="2025-10-30", form="10-Q"),
    _fact(10, "EarningsPerShareDiluted", "1.5", "2024-01-01", "2024-12-31"),
    _fact(11, "StockholdersEquity", "600", None, "2025-09-30", filed="2025-10-30", form="10-Q"),
    _fact(12, "LongTermDebtNoncurrent", "300", None, "2024-12-31"),
    _fact(13, "LongTermDebtCurrent", "100", None, "2024-12-31"),
    _fact(14, "LongTermDebtNoncurrent", "320", None, "2025-09-30", filed="2025-10-30", form="10-Q"),
    _fact(15, "PaymentsOfDividends", "20", "2024-01-01", "2024-12-31"),
    _fact(16, "PaymentsForRepurchaseOfCommonStock", "30", "2024-01-01", "2024-12-31"),
    _fact(17, "PaymentsForRepurchaseOfCommonStock", "25", "2025-01-01", "2025-09-30", filed="2025-10-30", form="10-Q"),
    _fact(18, "PaymentsForRepurchaseOfCommonStock", "15", "2024-01-01", "2024-09-30", filed="2025-10-30", form="10-Q"),
]


def test_last_twelve_months_adds_the_year_to_date_and_takes_off_the_same_part_of_the_year_before():
    latest, before = fnd.last_twelve_months(NINE_MONTHS)
    assert (latest["period_start"], latest["period_end"]) == (date(2024, 10, 1), date(2025, 9, 30))
    assert latest["fiscal_year"] is None
    assert latest["items"]["revenue"]["value"] == Decimal(1200)  # 1000 + 900 - 700
    assert latest["items"]["revenue"]["fact_id"] == [1, 3, 4]
    assert latest["items"]["net_income"]["value"] == Decimal(180)  # 150 + 120 - 90
    assert latest["items"]["equity"]["value"] == Decimal(600)  # a balance is taken as it stands
    assert before["items"]["revenue"]["value"] == Decimal(1000)  # 800 + 700 - 500
    assert "eps_diluted" not in latest["items"]  # earnings per share of quarters do not add up
    table = fnd.measures([latest, before])[0]
    assert table["revenue_growth"]["value"] == pytest.approx(20.0)
    assert table["net_margin"] == {**table["net_margin"], "value": pytest.approx(15.0), "change": None}


def test_a_sum_with_an_unreported_part_is_a_gap():
    latest = fnd.last_twelve_months(NINE_MONTHS)[0]
    assert latest["gaps"] >= {"debt_current", "dividends_paid"}  # in the annual report, not in the quarterly one
    table = fnd.measures([latest])[0]
    assert table["debt_long_term"]["value"] == 320 and table["buybacks"]["value"] == 40
    assert not {"total_debt", "net_debt", "debt_to_equity", "shareholder_returns"} & set(table)


def test_after_an_annual_report_the_last_twelve_months_are_the_fiscal_year():
    periods = fnd.last_twelve_months(FACTS)
    assert [p["fiscal_year"] for p in periods] == [2024, 2023]
    assert fnd.last_twelve_months([]) == []


def test_twelve_month_totals_in_a_quarterly_report_are_not_fiscal_years():
    rolling = [
        _fact(20, "Revenues", "1150", "2024-07-01", "2025-06-30", filed="2025-08-01", form="10-Q"),
        _fact(21, "NetIncomeLoss", "170", "2024-07-01", "2025-06-30", filed="2025-08-01", form="10-Q"),
    ]
    assert [y["period_end"] for y in fnd.annual_statements(FACTS + rolling)] == [date(2024, 12, 31), date(2023, 12, 31)]


def test_a_year_that_ends_in_the_first_days_of_january_belongs_to_the_year_before():
    facts = [
        _fact(1, "Revenues", "95", "2022-01-03", "2023-01-01", filed="2023-02-16"),
        _fact(2, "Revenues", "85", "2023-01-02", "2023-12-31", filed="2024-02-16"),
        _fact(3, "Revenues", "88", "2024-01-01", "2024-12-29", filed="2025-02-13"),
    ]
    assert [y["fiscal_year"] for y in fnd.annual_statements(facts)] == [2024, 2023, 2022]
    assert fnd.fiscal_year(date(2026, 1, 25)) == 2026  # a January year end keeps its own year


def test_debt_is_never_the_current_part_alone_nor_counted_twice():
    def debt(*facts):
        rows = [_fact(1, "Revenues", "1000", "2024-01-01", "2024-12-31")]
        rows += [_fact(i, c, v, None, "2024-12-31") for i, (c, v) in enumerate(facts, start=2)]
        ratios = fnd.analyze(rows)["years"][0]["ratios"]
        return ratios["total_debt"].output if "total_debt" in ratios else None

    assert debt(("LongTermDebtCurrent", "6")) is None
    assert debt(("LongTermDebtAndCapitalLeaseObligations", "34"), ("LongTermDebtCurrent", "6")) == 40
    # The total already includes its own current portion, but not the separate item of current debt.
    assert debt(("LongTermDebt", "40"), ("LongTermDebtCurrent", "6")) == 40
    assert debt(("LongTermDebt", "40"), ("DebtCurrent", "6")) == 46
    assert debt(("LongTermDebtNoncurrent", "34")) == 34


def test_ratios_to_negative_equity_and_growth_across_a_missing_year_are_gaps():
    negative = [f for f in FACTS if f["concept"] != "StockholdersEquity"]
    negative.append(_fact(30, "StockholdersEquity", "-500", None, "2024-12-31"))
    ratios = fnd.analyze(negative)["years"][0]["ratios"]
    assert not {"debt_to_equity", "return_on_equity"} & set(ratios) and "total_debt" in ratios

    skipped = [_fact(1, "Revenues", "100", "2022-01-01", "2022-12-31"), FACTS[0]]
    assert "revenue_growth" not in fnd.analyze(skipped)["years"][0]["ratios"]
    assert all(m["change"] is None for m in fnd.measures(fnd.annual_statements(skipped))[0].values())


def test_changes_are_points_for_percentages_and_growth_for_amounts():
    facts = [
        _fact(1, "Revenues", "1331", "2024-01-01", "2024-12-31"),
        _fact(2, "Revenues", "1210", "2023-01-01", "2023-12-31"),
        _fact(3, "Revenues", "1100", "2022-01-01", "2022-12-31"),
        _fact(4, "Revenues", "1000", "2021-01-01", "2021-12-31"),
        _fact(5, "NetIncomeLoss", "266.2", "2024-01-01", "2024-12-31"),
        _fact(6, "NetIncomeLoss", "181.5", "2023-01-01", "2023-12-31"),
        _fact(7, "NetIncomeLoss", "-50", "2022-01-01", "2022-12-31"),
    ]
    latest, before, loss, _ = fnd.measures(fnd.annual_statements(facts))
    assert latest["revenue"]["change"] == pytest.approx(10.0)
    assert latest["net_margin"]["change"] == pytest.approx(5.0)  # from 15% to 20%
    assert latest["revenue_cagr_3y"]["value"] == pytest.approx(10.0)
    assert "revenue_cagr_3y" not in before
    assert before["net_income"]["change"] is None  # growth from a loss has no meaning
    assert loss["net_income"]["change"] is None
