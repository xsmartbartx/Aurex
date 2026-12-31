"""Insider transactions: which reported lines are trades, and what they add up to.

Only purchases and sales count in the totals. Awards, option exercises, shares withheld for tax and gifts say
nothing about a decision to buy or sell, so they are counted apart.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

PURCHASE, SALE = "P", "S"
# Transaction codes of the SEC (General Instruction 8 of Form 4), in the words of this terminal
CODES = {
    "P": "Purchase",
    "S": "Sale",
    "A": "Award",
    "F": "Withheld for tax or exercise price",
    "M": "Exercise or conversion of a derivative",
    "G": "Gift",
    "D": "Returned to the company",
    "C": "Conversion",
    "X": "Exercise of an option",
    "O": "Exercise of an option",
    "E": "Expiry of a derivative",
    "H": "Expiry of a derivative",
    "I": "Discretionary plan transaction",
    "L": "Small acquisition",
    "W": "Inheritance",
    "Z": "Voting trust",
    "U": "Tender of shares",
    "K": "Equity swap",
    "V": "Reported early",
    "J": "Other",
}


def trades(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lines of the same kind on one day in one filing are one trade, filled in parts: shares add up and the price is
    their average. The latest trades come first.

    A block that several related owners report in filings of their own is listed once per owner, and marked
    ``repeated`` after the first. Without its price in one part, a trade has no value.
    """
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for row in sorted(rows, key=lambda r: (r["filed_at"], r["accession"], r["ordinal"])):
        key = (row["accession"], row["traded_on"], row["code"], row["security"], row["direct"], row["acquired"])
        groups.setdefault(key, []).append(row)
    amended = {(r["owner_key"], r["amends"]) for r in rows if r["amends"]}
    result, blocks = [], {}
    for lines in groups.values():
        first, last = lines[0], lines[-1]
        shares = sum((line["shares"] for line in lines), Decimal(0))
        priced = all(line["price"] is not None for line in lines)
        value = sum((line["shares"] * line["price"] for line in lines), Decimal(0)) if priced else None
        block = (first["traded_on"], first["code"], first["security"], shares, value, last["shares_after"])
        repeated = False
        if first["code"] in (PURCHASE, SALE) and last["shares_after"] is not None:
            repeated = blocks.setdefault(block, first["owner_key"]) != first["owner_key"]
        result.append(
            {
                **{k: first[k] for k in _FILING},
                "role": role(first),
                "traded_on": first["traded_on"],
                "code": first["code"],
                "kind": CODES.get(first["code"], "Other"),
                "security": first["security"],
                "direct": first["direct"],
                "acquired": first["acquired"],
                "lines": len(lines),
                "shares": float(shares),
                "price": float(value / shares) if value is not None and shares else None,
                "value": float(value) if value is not None else None,
                "shares_after": float(last["shares_after"]) if last["shares_after"] is not None else None,
                "amendment": first["form"].endswith("/A"),
                "amended_later": (first["owner_key"], first["filed_on"]) in amended,
                "repeated": repeated,
            }
        )
    return sorted(result, key=lambda t: (t["traded_on"], t["filed_at"]), reverse=True)


_FILING = ("accession", "form", "filed_at", "filed_on", "url", "owner_key", "owner_name", "joint_owners", "planned")


def counted(trade: dict[str, Any]) -> bool:
    """Whether a trade belongs in the totals. An amendment does not say which line it corrects, so it is listed but
    not added; a block reported by several owners counts once."""
    return trade["code"] in (PURCHASE, SALE) and not trade["amendment"] and not trade["repeated"]


def from_filings_of_at_least(
    items: Sequence[dict[str, Any]], code: str, least: Decimal, *, planned: bool = True
) -> list[dict[str, Any]]:
    """Counted trades on one side of the market, from the filings where they add up to at least ``least``.

    ``planned=False`` leaves out trades under a plan set up in advance. A filing with a trade without a price has no
    total, so it passes only when any value will do.
    """
    filings: dict[str, list[dict[str, Any]]] = {}
    for trade in items:
        if counted(trade) and trade["code"] == code and (planned or not trade["planned"]):
            filings.setdefault(trade["accession"], []).append(trade)
    passed = []
    for inside in filings.values():
        total = _side(inside)["value"]
        if least <= 0 or (total is not None and total >= least):
            passed += inside
    return passed


def summary(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    market = [t for t in items if counted(t)]
    sides = {name: _side([t for t in market if t["code"] == code]) for name, code in _SIDES}
    bought, sold = sides["purchases"]["value"], sides["sales"]["value"]
    other: dict[str, int] = {}
    for trade in items:
        if trade["code"] not in (PURCHASE, SALE) and not trade["amendment"]:
            other[trade["kind"]] = other.get(trade["kind"], 0) + 1
    return {
        **sides,
        "net_value": bought - sold if bought is not None and sold is not None else None,
        "other": dict(sorted(other.items(), key=lambda item: -item[1])),
        "amendments": sum(1 for t in items if t["amendment"]),
    }


_SIDES = (("purchases", PURCHASE), ("sales", SALE))


def _side(items: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """One side of the market. A total without the price of one trade is a gap, not an estimate."""
    unpriced = sum(1 for t in items if t["value"] is None)
    value = None if unpriced else sum(t["value"] for t in items)
    planned = None if unpriced else sum(t["value"] for t in items if t["planned"])
    return {
        "trades": len(items),
        "people": len({t["owner_key"] for t in items}),
        "value": value,
        "unpriced": unpriced,
        "planned_share": planned / value * 100 if value else None,
    }


def by_month(
    items: Sequence[dict[str, Any]], start: date, end: date, covered_since: date | None
) -> list[dict[str, Any]]:
    """Value bought and sold in each month from ``start`` to ``end``, the months without a trade included. A month
    before the first covered day is not ``loaded``: it has no figures, which is not the same as no trades."""
    months: dict[tuple[int, int], list[dict[str, Any]]] = {}
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months[(year, month)] = []
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    for trade in filter(counted, items):
        if (at := (trade["traded_on"].year, trade["traded_on"].month)) in months:
            months[at].append(trade)
    result = []
    for (year, month), inside in months.items():
        loaded = covered_since is not None and (year, month) >= (covered_since.year, covered_since.month)
        sides = {
            name: _side([t for t in inside if t["code"] == code])["value"] if loaded else None for name, code in _SIDES
        }
        result.append({"month": date(year, month, 1), "loaded": loaded, **sides})
    return result


def by_person(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each insider with a purchase or a sale, the largest trader first."""
    people: dict[str, list[dict[str, Any]]] = {}
    for trade in filter(counted, items):
        people.setdefault(trade["owner_key"], []).append(trade)
    rows = [
        {
            "owner_key": key,
            "name": theirs[0]["owner_name"],
            "role": theirs[0]["role"],
            "last_trade": max(t["traded_on"] for t in theirs),
            **{name: _side([t for t in theirs if t["code"] == code]) for name, code in _SIDES},
        }
        for key, theirs in people.items()
    ]
    return sorted(rows, key=lambda r: -((r["purchases"]["value"] or 0) + (r["sales"]["value"] or 0)))


def role(row: dict[str, Any]) -> str:
    """What the owner is to the company, in the words of the filing."""
    parts = []
    if row["is_officer"]:
        parts.append(row["title"] or "Officer")
    if row["is_director"]:
        parts.append("Director")
    if row["is_ten_percent_owner"]:
        parts.append("10% owner")
    return ", ".join(parts) or row["title"] or "Insider"
