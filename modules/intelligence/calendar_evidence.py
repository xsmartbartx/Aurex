"""Events of the calendar and results of Treasury auctions as evidence for the agents."""

import re
from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from core.errors import ValidationFailure
from core.types import utcnow
from modules.analysis.engine import RunContext
from modules.datalab import access
from modules.datalab.schemas import EventOut
from modules.intelligence import calendar_terms
from modules.markets import calendar
from modules.processing import ENGINE_VERSION

if TYPE_CHECKING:
    from modules.intelligence.tools import Toolbox

EACH = 3  # dates of one topic that a question names
LISTED = 12
AUCTIONS = 3  # results of one security
RATE = {"yield": "high yield", "discount": "high discount rate", "margin": "high margin over the index"}
YEARLY = "bls-calendar"


def _now(box: "Toolbox") -> datetime:
    return box.as_of or utcnow()


def _digits(*texts: str | None) -> list[float]:
    """Numbers inside names ("13-Week Bill", "January 26-27"), so that a statement which repeats them is supported."""
    return [float(n) for text in texts for n in re.findall(r"\d+(?:\.\d+)?", text or "")]


def events(box: "Toolbox", run: RunContext, about: str | None, period: str) -> dict[str, Any]:
    """The next events a text names or, without one, the major events of a period."""
    if period not in calendar_terms.PERIODS:
        raise ValidationFailure("Unknown period", details={"allowed": list(calendar_terms.PERIODS)})
    start, end, called = calendar_terms.span(period, _now(box))
    what = calendar_terms.named(about) if about else None
    sources = _sources(box, run)
    found = [
        e
        for e in access.calendar(box.session, box.scope, start=start, end=end, kinds=access.FOLLOWED_KINDS, limit=2000)
        if e.dataset in sources and e.scheduled_at < end and _wanted(e, what)
    ]
    chosen, seen = [], Counter()
    for event in found:
        seen[event.topic] += 1
        if what is None or seen[event.topic] <= EACH:
            chosen.append(event)
    valued: set[str] = set()
    shown = [item for e in chosen[:LISTED] if (item := _event(box, run, e, sources[e.dataset], valued))]
    if what is not None and not (what.topics or what.auctions):
        run.ledger.gap(f"The calendar has no event called '{(about or '')[:60]}'.")
    elif what is None and not found:
        run.ledger.gap(f"The publishers have announced no major event for {called}.")
    for name in _unannounced(what, seen) if what else []:
        run.ledger.gap(f"The publishers have announced no date for '{name}' for {called}.")
    if len(chosen) > LISTED:
        run.ledger.gap(
            f"Only the first {LISTED} of {len(chosen)} events are listed. The Calendar page has all of them."
        )
    if any(e.dataset == YEARLY for e in chosen):
        run.ledger.gap("Dates of U.S. labor statistics follow the yearly schedule; later changes are not in it.")
    return {"from": start.isoformat(), "to": end.isoformat(), "events": shown}


def _unannounced(what: calendar_terms.Named, seen: Counter[str]) -> list[str]:
    """What a text names and the calendar has no date for, in the words of the text."""
    names = [name for name, topics in what.asked if not any(seen[topic] for topic in topics)]
    auctions = any(topic and topic.partition("-")[0] in calendar_terms.GROUPS for topic in seen)
    if what.auctions and not what.securities and not auctions:
        names.append("Treasury auctions")
    return names


def _wanted(event: EventOut, what: calendar_terms.Named | None) -> bool:
    if what is None:
        return bool(event.meta.get("major"))
    if what.auctions and not what.securities and event.kind == "auction":
        if what.groups:
            return (event.topic or "").partition("-")[0] in what.groups
        return bool(event.meta.get("major"))
    return event.topic in what.topics


def _sources(box: "Toolbox", run: RunContext) -> dict[str, dict[str, Any]]:
    """The publishers open to this engine."""
    catalog = access.allowed(box.session, box.scope, box.channel).values()
    return {
        dataset.code: box.note_provenance(run, dataset.name, access.provenance(dataset, lic))
        for dataset, lic in catalog
        if dataset.code in calendar.SOURCES
    }


def _event(
    box: "Toolbox", run: RunContext, event: EventOut, source: dict[str, Any], valued: set[str]
) -> dict[str, Any] | None:
    """One event. The latest value stands once, with the first release that follows it: ``valued`` has those given."""
    meta, at = event.meta, event.scheduled_at.astimezone(UTC)
    note = meta.get("note") or ""
    about = [meta.get("period"), "reopening" if meta.get("reopening") else "", note[:1].lower() + note[1:]]
    detail = ", ".join(part for part in about if part)
    if run.screen(f"{event.title} {detail}"):  # text from outside that reads like an instruction
        run.ledger.gap("An event of the calendar was withheld because its name contains instruction-like content.")
        return None
    evidence = run.ledger.add(
        "fact",
        f"{event.title} on {at:%Y-%m-%d}",
        key=("event", str(event.id)),
        text=detail,
        numbers=[float(at.hour), float(at.minute), *_digits(event.title, detail), *_size(meta.get("offering"))],
        source={**source, "ref_time": at.isoformat(), "url": meta.get("url")},
    )
    item = {
        "id": evidence.id,
        "title": event.title,
        "topic": event.topic,
        "weekday": f"{at:%A}",
        "date": at.date().isoformat(),
        "time_utc": f"{at:%H:%M}",
        "time_announced": not meta.get("usual_time"),
        "detail": detail,
        "offering_usd": meta.get("offering"),
        "latest": None,
    }
    ref = meta.get("latest")
    if ref and ref not in valued:
        valued.add(ref)
        item["latest"] = _latest(box, run, ref)
    return item


def _size(offering: float | None) -> list[float]:
    return [float(offering)] if offering else []


def _latest(box: "Toolbox", run: RunContext, ref: str) -> dict[str, Any] | None:
    found = calendar.latest_value(box.session, box.scope, ref, as_of=box.as_of, channel=box.channel)
    if found is None:
        return None
    value, provenance = found
    day = value["date"].isoformat()
    evidence = run.ledger.add(
        "observation",
        f"{value['name']} ({ref.partition(':')[2]}), latest value",
        key=("calendar-latest", ref, day),
        value=value["value"],
        unit="percent",
        source={**box.note_provenance(run, value["name"], provenance), "ref_time": day},
    )
    return {"id": evidence.id, **value, "date": day}


def results(box: "Toolbox", run: RunContext, security: str | None) -> dict[str, Any]:
    """The last auctions of the named securities or, without one, of notes and bonds."""
    sources = _sources(box, run)
    if calendar.AUCTIONS not in sources:
        run.ledger.gap("Auction results are not cleared for use by the current AI engine.")
        return {"auctions": []}
    what = calendar_terms.named(f"{security} auction") if security else None
    # Long enough for three auctions of a security that is sold twice a year.
    data = calendar.auctions(box.session, box.scope, days=600, now=_now(box))
    rows = data["results"]  # the newest first
    if what and what.securities:
        seen: Counter[str] = Counter()
        chosen = []
        for row in rows:
            seen[row["security"]] += 1
            if row["security"] in what.securities and seen[row["security"]] <= AUCTIONS:
                chosen.append(row)
    else:
        groups = (what.groups if what else ()) or ("note", "bond")
        chosen = [row for row in rows if row["group"] in groups][: 2 * AUCTIONS]
    if not chosen:
        run.ledger.gap("No auction of this security is in the data.")
    recipe = {"tool": "auction_results", "input": {"security": security}}
    return {
        "compared_with": data["compared_with"],
        "auctions": [_result(run, row, sources[calendar.AUCTIONS], recipe) for row in chosen[:LISTED]],
    }


def _result(run: RunContext, row: dict[str, Any], source: dict[str, Any], recipe: dict[str, Any]) -> dict[str, Any]:
    day = row["at"].astimezone(UTC).date().isoformat()
    figures = ("bid_to_cover", "indirect", "direct", "dealers", "investment_rate", "offering")
    fact = run.ledger.add(
        "fact",
        f"{row['name']} auction on {day}, {RATE[row['rate_kind']]}",
        key=("auction", str(row["id"])),
        value=row["rate"],
        unit="percent",
        numbers=[*(float(row[k]) for k in figures if row[k] is not None), *_digits(row["name"])],
        source={**source, "ref_time": day, "cusip": row["cusip"]},
    )
    usual = {}
    for name, label, unit in (
        ("bid_to_cover", "bid-to-cover ratio", "ratio"),
        ("indirect", "indirect bidders", "percent"),
    ):
        average = row[f"{name}_usual"]
        if average is None or row[name] is None:
            continue
        item = run.ledger.add(
            "calculation",
            f"{label.capitalize()}, average of the six {row['name']} auctions before {day}",
            key=("auction-usual", str(row["id"]), name),
            value=round(average, 4),
            unit=unit,
            numbers=_digits(row["name"]),
            calculation={
                "definition": f"mean {label} of the six auctions before of the same security",
                "version": ENGINE_VERSION,
                "inputs": {"security": row["security"], "before": day},
            },
            source=source,
            recipe=recipe,
        )
        usual[name] = {"id": item.id, "average_of_six_before": round(average, 4)}
    shown = ("name", "security", "reopening", "offering", "rate", "bid_to_cover", "indirect", "direct", "dealers")
    return {
        "id": fact.id,
        "date": day,
        "rate_kind": RATE[row["rate_kind"]],
        **{k: row[k] for k in shown},
        "usual": usual,
    }
