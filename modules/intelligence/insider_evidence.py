"""Insider trades as evidence for the agents: every total, person and trade an answer may cite is a ledger item."""

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from core.types import utcnow
from modules.analysis.engine import RunContext
from modules.datalab import access
from modules.datalab.schemas import EntityOut
from modules.intelligence.insiders import MAX_COMPANIES
from modules.processing import ENGINE_VERSION, insiders

if TYPE_CHECKING:
    from modules.intelligence.tools import Toolbox

SIDES = ("purchases", "sales")
TOP = 3  # companies on each side of a ranking
PEOPLE = 5  # people on each side of one company
LATEST = 5


def collect(box: "Toolbox", run: RunContext, company: str | None, code: str, start: date) -> dict[str, Any]:
    """Purchases and sales by the insiders of one company or, without one, of the tracked companies with the most."""
    end = (box.as_of or utcnow()).date()
    symbol = None
    if company:
        instrument, entity = box.resolve(company)
        symbol = instrument.symbol
        if entity is None:
            run.ledger.gap(f"{symbol} has no issuer whose insiders report trades.")
        entities = [entity] if entity else []
    else:
        tracked = box.tracked_companies(MAX_COMPANIES)
        read = [e for e in tracked if e.insiders_since is not None]
        entities = [e for e in read if not e.meta.get("demonstration")] or read

    sources = _sources(box, run, entities, one=bool(company))
    known = [e for e in entities if e.id in sources]
    lines, _ = access.insider_lines(
        box.session,
        box.scope,
        [e.id for e in known],
        start=start,
        as_of=end,
        imported_by=box.as_of,
        channel=box.channel,
    )
    result: dict[str, Any] = {"from": start.isoformat(), "to": end.isoformat(), "range": code, "companies": []}
    if not known:
        return result
    run.ledger.gap(
        "Insider figures hold reported purchases and sales only. Awards, option exercises, shares withheld for tax "
        "and gifts are left out."
    )
    items = {e.id: insiders.trades(_screened(run, lines.get(e.id, []))) for e in known}
    totals = {e.id: insiders.summary(items[e.id]) for e in known}
    recipe = {"tool": "insider_trades", "input": {"company": symbol, "range": code}}
    if not company:
        recipe["companies"] = [str(e.id) for e in entities]
    if company:
        chosen = known
    else:
        chosen = _ranked(known, totals)
        result |= {
            "companies_read": len(known),
            "companies_reporting": {side: _reporting(run, side, code, totals, sources, recipe) for side in SIDES},
        }
    since = max(e.insiders_since for e in known)
    if since > start:
        whose = f" of {known[0].name}" if company else ""
        run.ledger.gap(f"Insider filings{whose} are read from {since.isoformat()} on; earlier trades may be missing.")
    for entity in chosen:
        evidence = _Evidence(run, entity, code, sources[entity.id], recipe)
        row = {"company": entity.name, "ticker": entity.ticker}
        row |= {side: evidence.total(side, totals[entity.id][side]) for side in SIDES}
        if company:
            row["people"] = evidence.people(items[entity.id])
            row["latest"] = [evidence.trade(t) for t in items[entity.id] if insiders.counted(t)][:LATEST]
        result["companies"].append(row)
    return result


def _sources(box: "Toolbox", run: RunContext, entities: list[EntityOut], *, one: bool) -> dict[Any, dict[str, Any]]:
    """The source of each company's trades. A company whose filings are not read, or not open to this engine, has no
    known trades, which is not the same as none: it is reported as a gap and left out."""
    catalog = {
        dataset.code: (dataset, lic) for dataset, lic in access.allowed(box.session, box.scope, box.channel).values()
    }
    found = {}
    for entity in entities:
        code = "demo" if entity.meta.get("demonstration") else "sec-insiders"
        if entity.insiders_since is None:
            hint = "" if entity.tracked else " Track the company in Intelligence to import them."
            run.ledger.gap(f"Insider filings are not read for {entity.name}.{hint}")
        elif code not in catalog:
            run.ledger.gap(f"The insider trades of {entity.name} are not cleared for use by the current AI engine.")
        else:
            what = f"Insider data for {entity.name}" if one else "Insider data"
            found[entity.id] = box.note_provenance(run, what, access.provenance(*catalog[code]))
    return found


def _screened(run: RunContext, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Names and titles are text from outside. One that reads like an instruction never reaches the model."""
    fields = ("owner_name", "title", "security")
    bad = {text for line in lines for f in fields if (text := line[f]) and run.screen(text)}
    if bad:
        run.ledger.gap(
            "A name or title in an insider filing was withheld because it contains instruction-like content."
        )
    return [line | {f: "(withheld)" for f in fields if line[f] in bad} for line in lines] if bad else lines


def _ranked(entities: list[EntityOut], totals: dict[Any, dict[str, Any]]) -> list[EntityOut]:
    chosen: dict[Any, EntityOut] = {}
    for side in SIDES:
        active = [e for e in entities if totals[e.id][side]["trades"]]
        for entity in sorted(active, key=lambda e: -(totals[e.id][side]["value"] or 0))[:TOP]:
            chosen[entity.id] = entity
    return list(chosen.values())


def _reporting(
    run: RunContext, side: str, code: str, totals: dict[Any, dict[str, Any]], sources: dict[Any, Any], recipe: dict
) -> dict[str, Any]:
    """How many of the companies read have a trade on this side. It is also what "none" rests on."""
    count = sum(1 for total in totals.values() if total[side]["trades"])
    evidence = run.ledger.add(
        "calculation",
        f"Tracked companies with insider {side} over {code}",
        key=("insider-companies", code, side),
        value=float(count),
        unit="companies",
        numbers=[float(len(totals))],
        calculation={
            "definition": f"count of companies with reported {side}",
            "version": ENGINE_VERSION,
            "inputs": {"companies_read": len(totals)},
        },
        source=next(iter(sources.values())),
        recipe=recipe,
    )
    return {"id": evidence.id, "companies": count}


class _Evidence:
    """Adds the figures of one company to the ledger and returns them with their ids."""

    def __init__(
        self, run: RunContext, entity: EntityOut, code: str, source: dict[str, Any], recipe: dict[str, Any]
    ) -> None:
        self.ledger, self.entity, self.code, self.recipe = run.ledger, entity, code, recipe
        self.source = {**source, "entity_id": str(entity.id)}

    def _sum(self, label: str, key: tuple, row: dict[str, Any], side: str, numbers: list[float]) -> str:
        """A total in USD or, when a trade has no price and so there is no total, the number of trades."""
        priced = row["value"] is not None
        return self.ledger.add(
            "calculation",
            f"{label} over {self.code}{'' if priced else ', number of trades'} — {self.entity.name}",
            key=(*key, str(self.entity.id), self.code, side),
            value=float(row["value"] if priced else row["trades"]),
            unit="USD" if priced else "trades",
            numbers=[float(row["trades"]), *numbers],
            calculation={
                "definition": f"sum of shares x price of the reported {side}"
                if priced
                else f"count of reported {side}",
                "version": ENGINE_VERSION,
                "inputs": {"trades": row["trades"], "people": row["people"]},
            },
            source=self.source,
            recipe=self.recipe,
        ).id

    def total(self, side: str, row: dict[str, Any]) -> dict[str, Any]:
        numbers = [float(n) for n in (row["people"], row["planned_share"]) if n is not None]
        return {"id": self._sum(f"Insider {side}", ("insider",), row, side, numbers), "unit": "USD", **row}

    def people(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The insiders with the largest purchases, then those with the largest sales."""
        everyone, out = insiders.by_person(items), []
        for side in SIDES:
            active = [p for p in everyone if p[side]["value"]]
            for person in sorted(active, key=lambda p: -p[side]["value"])[:PEOPLE]:
                about = {"name": person["name"], "role": person["role"], "side": side}
                evidence = self._sum(
                    f"{side.capitalize()} by {person['name']}",
                    ("insider-person", person["owner_key"]),
                    person[side],
                    side,
                    _digits(person["name"], person["role"]),
                )
                out.append({"id": evidence, **about, "unit": "USD", **person[side]})
        return out

    def trade(self, trade: dict[str, Any]) -> dict[str, Any]:
        """One trade as reported, with a link to its filing."""
        traded, filed = trade["traded_on"].isoformat(), trade["filed_on"].isoformat()
        numbers = [n for n in (trade["shares"], trade["price"]) if n is not None]
        evidence = self.ledger.add(
            "fact",
            f"{trade['kind']} by {trade['owner_name']} on {traded} — {self.entity.name}",
            key=("insider-trade", trade["accession"], traded, trade["code"], trade["security"], trade["direct"]),
            value=trade["value"],
            unit="USD" if trade["value"] is not None else "",
            numbers=[*numbers, *_digits(trade["owner_name"], trade["role"], trade["security"])],
            source={**self.source, "accession": trade["accession"], "filed_at": filed, "url": trade["url"]},
        )
        shown = ("role", "security", "shares", "price", "value", "planned")
        return {
            "id": evidence.id,
            "kind": trade["kind"].lower(),
            "name": trade["owner_name"],
            "traded": traded,
            "filed": filed,
            "unit": "USD",
            **{k: trade[k] for k in shown},
        }


def _digits(*texts: str) -> list[float]:
    """Numbers inside names and titles ("10% owner"), so that a statement which repeats them is supported."""
    return [float(n) for text in texts for n in re.findall(r"\d+(?:\.\d+)?", text or "")]
