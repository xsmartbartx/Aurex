"""Futures positioning from the CFTC's Commitments of Traders: who holds which side of 32 futures markets."""

from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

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
MEASURES = ("SPEC_LONG", "SPEC_SHORT", "HEDGE_LONG", "HEDGE_SHORT", "OI")
LATE_DAYS = 80  # how old the last report may be: after the shutdown of 2025 it was 50 days old when it came out
MAX_YEARS = 30


def _code(contract: dict[str, Any], measure: str) -> str:
    return f"CFTC:{contract['key']}:{measure}"


class _Report(NamedTuple):
    day: date
    held: dict[str, float]
    published: datetime
    suspect: bool  # its two sides do not add up to the open interest

    @property
    def nets(self) -> dict[str, float | None]:
        """Net positions of the three groups. Every contract has two sides, so they add up to zero, which gives the
        small traders; a report that does not add up does not say what they hold."""
        speculators = self.held["SPEC_LONG"] - self.held["SPEC_SHORT"]
        hedgers = self.held["HEDGE_LONG"] - self.held["HEDGE_SHORT"]
        small = None if self.suspect else 0.0 - speculators - hedgers
        return {"speculators": speculators, "hedgers": hedgers, "small": small}


def _reports(points: dict[str, list[access.KnownValue]], contract: dict[str, Any]) -> list[_Report]:
    """The reports on one market, oldest first: the days on which every measure is known."""
    found = [{p.day: p for p in points.get(_code(contract, m), [])} for m in MEASURES]
    out = []
    for day in sorted(set.intersection(*(set(f) for f in found))):
        parts = {m: f[day] for m, f in zip(MEASURES, found, strict=True)}
        out.append(
            _Report(
                day,
                {m: p.value for m, p in parts.items()},
                min(p.published for p in parts.values()),
                any(p.suspect for p in parts.values()),
            )
        )
    return out


def overview(session: Session, scope: Scope, *, on: date | None = None) -> dict[str, Any]:
    """The latest report published by a day for every market: the net position of large speculators, its share of open
    interest, its changes and where it stands in its last three years."""
    day, as_of = _known_on(on)
    points, sources = access.known_values(
        session,
        scope,
        [_code(c, m) for c in CFTC_CONTRACTS for m in MEASURES],
        start=day - timedelta(days=calc.RANGE_DAYS + LATE_DAYS),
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
            "available": False,
        }
        reports = _reports(points, contract)
        if reports and reports[-1].day >= day - timedelta(days=LATE_DAYS):
            last = reports[-1]
            found = calc.standing(
                [(r.day, r.nets["speculators"]) for r in reports], [(r.day, r.held["OI"]) for r in reports]
            )
            row |= found | {
                "available": True,
                "published": last.published,
                "suspect": last.suspect,
                "open_interest": last.held["OI"],
                "long": last.held["SPEC_LONG"],
                "short": last.held["SPEC_SHORT"],
                "nets": last.nets,
            }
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
    points, sources = access.known_values(
        session,
        scope,
        [_code(contract, m) for m in MEASURES],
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
        "points": [{"t": r.day, **r.nets, "open_interest": r.held["OI"]} for r in _reports(points, contract)],
        "sources": sources,
    }
