"""What a company's filings report: the topics of each, a line that says it, and the stakes of its large owners."""

from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from typing import Any

from core.filings import EXHIBITS, FORMS, ITEMS, TOPICS, base

LARGE = 5.0  # percent of a class of shares from which an owner has to report
YEAR = timedelta(days=364)  # the same weekday a year before


def topics(form: str, items: Sequence[str]) -> list[str]:
    """The topics of a filing, in the order of ``TOPICS``. A current report has those of its items."""
    kind = FORMS.get(base(form))
    found = {kind[0]} if kind else {ITEMS.get(item, ("other",))[0] for item in items if item != EXHIBITS} or {"other"}
    return [topic for topic in TOPICS if topic in found]


def headline(form: str, items: Sequence[str]) -> str:
    """What the filing reports, such as "Results of operations; Other event"."""
    if kind := FORMS.get(base(form)):
        return kind[1]
    order = list(TOPICS)
    named = [ITEMS.get(item, ("other", f"Item {item}")) for item in items if item != EXHIBITS]
    named.sort(key=lambda kind: order.index(kind[0]))
    return "; ".join(dict.fromkeys(name for _, name in named)) or "Exhibits"


def forms_of(topic: str) -> list[str]:
    """The forms, with their amendments, that are about a topic whatever they say inside."""
    return [name for form, (kind, _) in FORMS.items() if kind == topic for name in (form, f"{form}/A")]


def items_of(topic: str) -> list[str]:
    return [item for item, (kind, _) in ITEMS.items() if kind == topic]


def owners(filings: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last stakes each large owner reported, the largest first, with the one reported before.

    A company can have classes of shares that an owner calls by the same name and reports on the same day. Those are
    stakes of their own, without a comparison. An owner who falls below 5% says so once and then stops, so what it
    holds since is not known.
    """
    by_holder: dict[str, list[dict[str, Any]]] = {}
    for filing in filings:
        if filing["holder"] and filing["percent"] is not None:
            by_holder.setdefault(filing["holder_key"] or filing["holder"].casefold(), []).append(filing)
    found = []
    for reports in by_holder.values():
        classes: dict[str, list[dict[str, Any]]] = {}
        for report in reports:
            classes.setdefault(report["share_class"].casefold(), []).append(report)
        stakes = [stake for of_class in classes.values() for stake in _latest(of_class)]
        # An exit from one class, or from the shares of a former registrant, says little next to a stake still held.
        held = [stake for stake in stakes if not stake["below"]]
        found += held or [max(stakes, key=lambda stake: stake["percent"])]
    return sorted(found, key=lambda o: (o["below"], -o["percent"], o["holder"]))


def _latest(reports: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last stakes one owner reported under one name of a class."""
    days = sorted({r["filed_on"] for r in reports}, reverse=True)
    last, earlier = ([r for r in reports if r["filed_on"] == day] for day in (days + days)[:2])
    before = earlier[0] if len(days) > 1 and len(last) == len(earlier) == 1 and earlier[0]["percent"] else None
    return [
        {
            "holder": report["holder"],
            "share_class": report["share_class"],
            "joint_holders": report["joint_holders"],
            "percent": float(report["percent"]),
            "shares": float(report["shares"]) if report["shares"] is not None else None,
            "previous_percent": float(before["percent"]) if before else None,
            "held_on": report["held_on"],
            "filed_on": report["filed_on"],
            "form": report["form"],
            "url": report["url"],
            "accession": report["accession"],
            "below": float(report["percent"]) < LARGE,
            "classes": len(last),  # more than one: this is the stake in one of them
        }
        for report in last
    ]


def results_a_year_ago(filings: Iterable[dict[str, Any]], today: date, *, ahead: int) -> date | None:
    """The day, one year on, of the results a company published at this time of last year: the first one in the next
    ``ahead`` days that it has not published already, up to two weeks earlier than then.

    The day returned is the one of last year. Some companies also file monthly or delivery figures as results.
    """
    days = sorted({f["filed_on"] for f in filings if "results" in f["topics"]})
    for day in days:
        again = day + YEAR
        published = any(again - timedelta(days=14) <= other <= today for other in days)
        if today <= again <= today + timedelta(days=ahead) and not published:
            return day
    return None
