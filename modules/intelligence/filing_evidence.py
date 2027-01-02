"""Company filings as evidence for the agents: what was filed when, and who reports a large stake."""

import re
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from core.filings import ITEMS, TOPICS
from core.types import utcnow
from modules.analysis.engine import RunContext
from modules.datalab import access
from modules.datalab.schemas import EntityOut
from modules.intelligence.filings import DAYS_BACK, RESULTS_AHEAD
from modules.intelligence.insiders import MAX_COMPANIES
from modules.processing import ENGINE_VERSION, filings

if TYPE_CHECKING:
    from modules.intelligence.tools import Toolbox

LATEST = 6  # filings of one company
LATEST_OF_ALL = 10
OWNERS = 8


def collect(
    box: "Toolbox", run: RunContext, company: str | None, topic: str | None, item: str | None, code: str, start: date
) -> dict[str, Any]:
    """Filings about one company or every tracked one, the latest first: all, about one topic or with one item."""
    end = (box.as_of or utcnow()).date()
    symbol = None
    if company:
        instrument, entity = box.resolve(company)
        symbol = instrument.symbol
        if entity is None:
            run.ledger.gap(f"{symbol} has no issuer that files reports.")
        entities = [entity] if entity else []
    else:
        tracked = box.tracked_companies(MAX_COMPANIES)
        read = [e for e in tracked if e.filings_since is not None]
        entities = [e for e in read if not e.meta.get("demonstration")] or read
        if unread := [e.name for e in tracked if e.filings_since is None and not e.meta.get("demonstration")]:
            more = f" and {len(unread) - 5} more" if len(unread) > 5 else ""
            run.ledger.gap(f"Filings are not read yet for {', '.join(unread[:5])}{more}.")
    sources = _sources(box, run, entities, one=bool(company))
    known = [e for e in entities if e.id in sources]
    result: dict[str, Any] = {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "range": code,
        "topic": ITEMS[item][1] if item else TOPICS.get(topic or "", "All filings"),
        "companies_read": len(known),
        "filings": [],
    }
    if not known:
        return result

    def load(since: date, about: str | None, item: str | None = None) -> dict[Any, list[dict[str, Any]]]:
        found, _ = access.company_filings(
            box.session,
            box.scope,
            [e.id for e in known],
            start=since,
            as_of=end,
            topic=about,
            item=item,
            imported_by=box.as_of,
            channel=box.channel,
        )
        return found

    found = load(start, topic, item)
    by_id = {e.id: e for e in known}
    evidence = _Evidence(run, sources)
    recipe = {"tool": "company_filings", "input": {"company": symbol, "topic": topic, "item": item, "range": code}}
    if not company:
        recipe["companies"] = [str(e.id) for e in entities]
    result["count"] = evidence.count(known, sum(len(rows) for rows in found.values()), result["topic"], code, recipe)
    latest = sorted(((row, by_id[i]) for i, rows in found.items() for row in rows), key=lambda p: p[0]["filed_at"])
    for row, entity in latest[::-1][: LATEST if company else LATEST_OF_ALL]:
        result["filings"].append(evidence.filing(entity, row))
    since = max(e.filings_since for e in known)
    result["covered_from"] = since.isoformat() if since > start else None
    if since > start:
        whose = f" of {known[0].name}" if company else " of some companies"
        run.ledger.gap(f"Filings{whose} are read from {since.isoformat()} on; earlier ones may be missing.")
    if topic == "results":
        run.ledger.gap("Companies announce the day of their next results themselves. Those dates are not in the data.")
        if company:
            rows = load(end - timedelta(days=400), "results").get(known[0].id, [])  # whatever the range is
            day = filings.results_a_year_ago(rows, end, ahead=RESULTS_AHEAD)
            row = next((r for r in rows if r["filed_on"] == day), None)
            result["a_year_ago"] = evidence.filing(known[0], row) if row else None
    if company and item is None and topic in (None, "owners"):
        reports = load(end - timedelta(days=DAYS_BACK), "owners").get(known[0].id, [])
        stakes = filings.owners(_screened(run, reports))
        result["owners"] = [evidence.stake(known[0], stake) for stake in stakes[:OWNERS]]
        if topic == "owners":
            run.ledger.gap(
                "Large owners are those who report on Schedule 13D or 13G. The forms name the holder as data since "
                "December 2024; an owner whose last form is older is not listed."
            )
    return result


def _sources(box: "Toolbox", run: RunContext, entities: list[EntityOut], *, one: bool) -> dict[Any, dict[str, Any]]:
    """The source of each company's filings. A company whose filings are not read, or not open to this engine, is a
    gap, not a company without filings."""
    catalog = {
        dataset.code: (dataset, lic) for dataset, lic in access.allowed(box.session, box.scope, box.channel).values()
    }
    found = {}
    for entity in entities:
        code = "demo" if entity.meta.get("demonstration") else "sec-filings"
        if entity.filings_since is None:
            hint = "" if entity.tracked else " Track the company in Intelligence to import them."
            run.ledger.gap(f"Filings are not read for {entity.name}.{hint}")
        elif code not in catalog:
            run.ledger.gap(f"The filings of {entity.name} are not cleared for use by the current AI engine.")
        else:
            what = f"Filings of {entity.name}" if one else "Company filings"
            found[entity.id] = box.note_provenance(run, what, access.provenance(*catalog[code]))
    return found


def _screened(run: RunContext, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Names are text from outside. One that reads like an instruction never reaches the model."""
    good = [row for row in rows if not run.screen(f"{row['holder']} {row['share_class']}")]
    if len(good) < len(rows):
        run.ledger.gap("A large owner was withheld because the name contains instruction-like content.")
    return good


class _Evidence:
    def __init__(self, run: RunContext, sources: dict[Any, dict[str, Any]]) -> None:
        self.run, self.ledger, self.sources = run, run.ledger, sources

    def count(self, companies: list[EntityOut], count: int, topic: str, code: str, recipe: dict) -> dict[str, Any]:
        """How many filings there are. It is also what "none" rests on."""
        whose = companies[0].name if len(companies) == 1 else f"{len(companies)} tracked companies"
        item = self.ledger.add(
            "calculation",
            f"{topic}: filings over {code} — {whose}",
            key=("filing-count", whose, topic, code),
            value=float(count),
            unit="filings",
            numbers=[float(len(companies))],
            calculation={
                "definition": "count of filings about the topic",
                "version": ENGINE_VERSION,
                "inputs": {"companies_read": len(companies)},
            },
            source=self.sources[companies[0].id],
            recipe=recipe,
        )
        return {"id": item.id, "filings": count, "of": whose}

    def filing(self, entity: EntityOut, row: dict[str, Any]) -> dict[str, Any]:
        filed, reports = row["filed_on"].isoformat(), row["what"]
        if row["holder"] and row["percent"] is not None and not self.run.screen(row["holder"]):
            reports = f"{row['holder']}, {float(row['percent']):.2f}% of the shares"
        item = self.ledger.add(
            "fact",
            f"Form {row['form']} filed on {filed} — {entity.name}",
            key=("filing", str(entity.id), row["accession"]),
            text=reports,
            numbers=_digits(entity.name, row["form"], reports),
            source={**self.sources[entity.id], "entity_id": str(entity.id), "filed_at": filed, "url": row["url"]},
        )
        return {
            "id": item.id,
            "company": entity.name,
            "form": row["form"],
            "filed": filed,
            "event_date": row["report_date"].isoformat() if row["report_date"] else None,
            "reports": reports,
        }

    def stake(self, entity: EntityOut, stake: dict[str, Any]) -> dict[str, Any]:
        filed = stake["filed_on"].isoformat()
        figures = [stake["shares"], stake["previous_percent"], float(stake["joint_holders"]), filings.LARGE]
        item = self.ledger.add(
            "fact",
            f"Stake of {stake['holder']} in {entity.name}, reported on {filed}",
            key=("stake", str(entity.id), stake["accession"]),
            value=stake["percent"],
            unit="percent",
            numbers=[
                *(n for n in figures if n is not None),
                *_digits(stake["holder"], stake["share_class"], stake["form"], entity.name),
            ],
            source={**self.sources[entity.id], "entity_id": str(entity.id), "filed_at": filed, "url": stake["url"]},
        )
        shown = ("holder", "share_class", "percent", "previous_percent", "shares", "form", "below", "classes", "stakes")
        held = stake["held_on"].isoformat() if stake["held_on"] else None
        return {"id": item.id, **{k: stake[k] for k in shown}, "held_on": held, "filed": filed}


def _digits(*texts: str) -> list[float]:
    """Numbers inside names and forms ("10-Q", "3M"), so that a statement which repeats them is supported."""
    return [float(n) for text in texts for n in re.findall(r"\d+(?:\.\d+)?", text or "")]
