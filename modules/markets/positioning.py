"""Futures positioning from the CFTC's Commitments of Traders: who holds which side of 32 futures markets."""

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from core.errors import NotFound, ValidationFailure
from core.types import Scope
from modules.datalab import access
from modules.datalab.catalog import CFTC_CONTRACTS
from modules.markets.service import _known_on
from modules.processing import ENGINE_VERSION
from modules.processing import positioning as calc

GROUPS = {
    "currencies": "Currencies",
    "indices": "Stock indices",
    "rates": "Interest rates",
    "energy": "Energy",
    "metals": "Metals",
    "agriculture": "Agriculture",
    "crypto": "Crypto",
}
SIDES = ("SPEC_LONG", "SPEC_SHORT", "HEDGE_LONG", "HEDGE_SHORT")
LATE_DAYS = 80  # how old the last report may be: after the shutdown of 2025 it was 50 days old when it came out
MAX_YEARS = 30


def _code(contract: dict[str, Any], measure: str) -> str:
    return f"CFTC:{contract['key']}:{measure}"


def _net(sides: dict[str, float]) -> dict[str, float]:
    """Net positions of the three groups. Every contract has two sides, so they add up to zero."""
    speculators = sides["SPEC_LONG"] - sides["SPEC_SHORT"]
    hedgers = sides["HEDGE_LONG"] - sides["HEDGE_SHORT"]
    return {"speculators": speculators, "hedgers": hedgers, "small": 0.0 - speculators - hedgers}


def _by_day(
    points: dict[str, list[tuple[date, datetime, float]]], contract: dict[str, Any], measures: Sequence[str]
) -> list[tuple[date, dict[str, float]]]:
    """The days on which every one of ``measures`` is known, with their values."""
    found = [{day: value for day, _, value in points.get(_code(contract, m), [])} for m in measures]
    days = sorted(set.intersection(*(set(f) for f in found)))
    return [(day, {m: f[day] for m, f in zip(measures, found, strict=True)}) for day in days]


def overview(session: Session, scope: Scope, *, on: date | None = None) -> dict[str, Any]:
    """The latest report published by a day for every market: the net position of large speculators, its share of open
    interest, its changes and where it stands in its last three years."""
    day, as_of = _known_on(on)
    history, sources = access.known_values(
        session,
        scope,
        [_code(c, m) for c in CFTC_CONTRACTS for m in ("NET", "OI")],
        start=day - timedelta(days=calc.RANGE_DAYS + LATE_DAYS),
        end=day,
        as_of=as_of,
    )
    sides, _ = access.known_values(
        session,
        scope,
        [_code(c, m) for c in CFTC_CONTRACTS for m in SIDES],
        start=day - timedelta(days=LATE_DAYS),
        end=day,
        as_of=as_of,
    )
    markets = []
    for contract in CFTC_CONTRACTS:
        row: dict[str, Any] = {
            "key": contract["key"],
            "name": contract["name"],
            "group": contract["group"],
            "size": contract["size"],
            "symbol": f"COT.{contract['key']}",  # the stored series that alerts and charts use
        }
        net, interest = history.get(_code(contract, "NET"), []), history.get(_code(contract, "OI"), [])
        latest = _by_day(sides, contract, SIDES)
        found = calc.standing([(d, v) for d, _, v in net], [(d, v) for d, _, v in interest])
        if found and interest and latest and latest[-1][0] == found["date"] == interest[-1][0]:
            held = latest[-1][1]
            row |= found | {
                "published": net[-1][1],
                "open_interest": interest[-1][2],
                "long": held["SPEC_LONG"],
                "short": held["SPEC_SHORT"],
                "nets": _net(held),
            }
            row["available"] = True
        else:
            row["available"] = False
        markets.append(row)
    return {
        "date": day,
        "as_of": as_of,
        "engine_version": ENGINE_VERSION,
        "groups": [{"key": key, "name": name} for key, name in GROUPS.items()],
        "markets": markets,
        "sources": sources,
    }


def history(session: Session, scope: Scope, key: str, *, years: int = 3, on: date | None = None) -> dict[str, Any]:
    """Net positions of large speculators, hedgers and small traders in one market, as published by a day."""
    contract = next((c for c in CFTC_CONTRACTS if c["key"] == key.strip().upper()), None)
    if contract is None:
        raise NotFound("Unknown market", details={"allowed": [c["key"] for c in CFTC_CONTRACTS]})
    if not 1 <= years <= MAX_YEARS:
        raise ValidationFailure(f"Choose 1 to {MAX_YEARS} years")
    day, as_of = _known_on(on)
    measures = (*SIDES, "OI")
    points, sources = access.known_values(
        session,
        scope,
        [_code(contract, m) for m in measures],
        start=day - timedelta(days=round(years * 365.25)),
        end=day,
        as_of=as_of,
    )
    return {
        "key": contract["key"],
        "name": contract["name"],
        "size": contract["size"],
        "symbol": f"COT.{contract['key']}",
        "date": day,
        "as_of": as_of,
        "points": [{"t": when, **_net(v), "open_interest": v["OI"]} for when, v in _by_day(points, contract, measures)],
        "sources": sources,
    }
