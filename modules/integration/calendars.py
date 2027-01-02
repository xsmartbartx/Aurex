"""Release calendars: when central banks decide and when official statistics come out.

Every publisher is read on its own, so one that is down or changes its page does not hide the others:

- Federal Reserve Board: the page with the FOMC meetings (HTML) and the Board's own calendar (JSON).
- Bureau of Economic Analysis: the calendar subscription (iCalendar).
- Census Bureau: the schedule of economic indicators (HTML table).
- European Central Bank: meetings of the Governing Council (HTML list).
- Eurostat: the release calendar (iCalendar).
- Bureau of Labor Statistics: its site refuses automated clients, so nothing is fetched from it. Its dates are in the
  yearly schedule of principal indicators of the Office of Management and Budget, a PDF; they are kept in the catalog.

Each connector keeps the releases listed here and drops the rest. A release marked ``major`` must be in what the
publisher sends: when it is not, its name or the page has changed, and the run fails instead of losing it in silence.
"""

import html
import json
import re
from calendar import month_name
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from core.canonical import Batch, EventIn
from core.errors import ValidationFailure
from modules.integration.http import fetch

FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FED_URL = "https://www.federalreserve.gov/json/calendar.json"
FED_PAGE = "https://www.federalreserve.gov/newsevents/calendar.htm"
BEA_URL = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
CENSUS_URL = "https://www.census.gov/economic-indicators/calendar-listview.html"
ECB_URL = "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html"
EUROSTAT_URL = "https://ec.europa.eu/eurostat/o/calendars/eventsIcal"

EASTERN, FRANKFURT, LUXEMBOURG = (ZoneInfo(z) for z in ("America/New_York", "Europe/Berlin", "Europe/Luxembourg"))
# Usual times that the source of the date does not state.
FOMC_DECISION = time(14, 0)  # the press conference starts at 2:30 p.m.
ECB_DECISION = time(14, 15)  # the press conference starts at 14:45
EURO_INDICATORS = time(11, 0)
BLS_RELEASE = time(8, 30)

MONTHS = tuple(month_name)[1:]
QUARTERS = ("1st", "2nd", "3rd", "4th")


@dataclass(frozen=True)
class Release:
    """One release to keep: how the publisher names it and how AUREX shows it."""

    pattern: str
    slug: str
    title: str
    major: bool = False
    kind: str = "release"
    latest: str = ""  # "indicator:area" of the Macro page whose latest value belongs next to it


FED = (
    Release(r"FOMC Minutes", "fomc-minutes", "FOMC minutes", kind="policy"),
    Release(r"Beige Book", "beige-book", "Beige Book", kind="policy"),
    Release(r"(Speech|Testimony|Discussion|Remarks)[\w ]* - Chair (?!for )", "fed-chair", "Fed Chair", kind="policy"),
    Release(r"G\.17 - Industrial Production", "us-industrial-production", "U.S. industrial production"),
    Release(r"G\.19 - Consumer Credit", "us-consumer-credit", "U.S. consumer credit"),
)
BEA = (
    Release(r"(GDP|Gross Domestic Product).*Advance Estimate", "us-gdp-advance", "U.S. GDP, advance estimate", True),
    Release(r"(GDP|Gross Domestic Product).*Second Estimate", "us-gdp-second", "U.S. GDP, second estimate"),
    Release(r"(GDP|Gross Domestic Product).*Third Estimate", "us-gdp-third", "U.S. GDP, third estimate"),
    Release(r"Personal Income and Outlays", "us-pce", "U.S. personal income, spending and PCE prices", True),
    Release(r"U\.S\. International Trade in Goods and Services", "us-trade", "U.S. international trade"),
    Release(r"U\.S\. International Transactions", "us-current-account", "U.S. international transactions"),
)
CENSUS = (
    Release(r"Advance Monthly Sales for Retail", "us-retail-sales", "U.S. retail sales", True),
    Release(r"Advance Report on Durable Goods", "us-durable-goods", "U.S. durable goods orders"),
    Release(r"Full Report.*Manufacturers", "us-factory-orders", "U.S. factory orders"),
    Release(r"New Residential Construction", "us-housing-starts", "U.S. housing starts and permits"),
    Release(r"New Residential Sales", "us-home-sales", "U.S. new home sales"),
    Release(r"Construction Spending", "us-construction", "U.S. construction spending"),
    Release(r"Advance Economic Indicators", "us-advance-indicators", "U.S. advance goods trade and inventories"),
    Release(r"Monthly Wholesale Trade", "us-wholesale", "U.S. wholesale trade"),
    Release(r"Manufacturing and Trade: Inventories", "us-business-inventories", "U.S. business inventories"),
)
EUROSTAT = (
    Release(
        r"Flash estimate inflation euro area",
        "ea-hicp-flash",
        "Euro area inflation, flash",
        True,
        latest="inflation:EA",
    ),
    Release(r"Inflation \(HICP\)", "ea-hicp", "Euro area inflation, final", latest="inflation:EA"),
    Release(r"Unemployment", "ea-unemployment", "Euro area unemployment", latest="unemployment:EA"),
    Release(r"Preliminary flash estimate GDP", "ea-gdp-flash", "Euro area GDP, first estimate", True, latest="gdp:EA"),
    Release(r"Flash estimate GDP and employment", "ea-gdp-second", "Euro area GDP and employment, flash"),
    Release(r"GDP main aggregates and employment(?! - update)", "ea-gdp", "Euro area GDP and employment, main figures"),
    Release(r"Industrial production", "ea-industrial-production", "Euro area industrial production"),
    Release(r"Retail trade", "ea-retail-trade", "Euro area retail trade"),
    Release(r"International trade in goods", "ea-trade", "Euro area trade in goods"),
)


def _text(markup: str) -> str:
    """The words of a piece of HTML. The Fed escapes its markup twice."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(markup))).strip()


def _decode(body: bytes) -> str:
    return body.decode("utf-8-sig", errors="replace")


def _match(releases: Sequence[Release], name: str) -> Release | None:
    return next((r for r in releases if re.match(r.pattern, name)), None)


def _event(
    release: Release, region: str, at: datetime, *, url: str, period: str = "", note: str = "", title: str = ""
) -> EventIn:
    return EventIn(
        key=f"{release.slug}:{period or format(at, '%Y-%m-%d %H:%M')}"[:200],
        kind=release.kind,
        title=(title or release.title)[:300],
        scheduled_at=at,
        meta={
            "region": region,
            "major": release.major,
            "period": period[:80],
            "note": note[:200],
            "latest": release.latest,
            "url": url,
        },
    )


def _calendar(publisher: str, releases: Sequence[Release], events: Iterable[EventIn]) -> Batch:
    batch = Batch(events=list(events), events_from=datetime.now(UTC))
    found = {event.key.split(":")[0] for event in batch.events}
    missing = [r.title for r in releases if r.major and r.slug not in found]
    if missing:
        raise ValidationFailure(f"The calendar of {publisher} no longer names: {', '.join(missing)}")
    return batch


# --- United States --------------------------------------------------------------------------------

_MEETING = re.compile(
    r"fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>\s*([^<]+?)\s*<", re.DOTALL
)
FOMC = Release("", "fomc", "Fed interest rate decision", True, "policy")


def _meetings(page: str) -> list[EventIn]:
    """Decisions of the Federal Open Market Committee, on the last day of each scheduled meeting."""
    parts = re.split(r"(\d{4}) FOMC Meetings", page)
    events = []
    for year, block in zip(parts[1::2], parts[2::2], strict=True):
        for month, days in _MEETING.findall(block):
            # "26-27", "16-17*" with projections, "Apr/May" "30-1". Votes between meetings have a remark instead.
            found = re.fullmatch(r"(?:\d+-)?(\d+)(\*?)", days)
            number = next((i for i, m in enumerate(MONTHS, 1) if m[:3] == month.split("/")[-1].strip()[:3]), None)
            if found is None or number is None:
                continue
            day = date(int(year), number, int(found[1]))
            note = "Followed by a press conference" + (", with new economic projections" if found[2] else "")
            at = datetime.combine(day, FOMC_DECISION, EASTERN)
            events.append(_event(FOMC, "US", at, url=FOMC_URL, period=f"{day:%B} {day.year} meeting", note=note))
    return events


def _clock(text: str) -> time | None:
    """ "2:00 p.m." or "8:30 AM" as a time of day."""
    found = re.fullmatch(r"(\d{1,2}):(\d{2})\s*([ap])\.?m\.?", text.strip().lower())
    if found is None:
        return None
    hour, minute = int(found[1]) % 12 + (12 if found[3] == "p" else 0), int(found[2])
    return time(hour, minute) if minute < 60 else None


def fetch_fed(config: dict[str, Any], since: date | None) -> Batch:
    """FOMC decisions, minutes, the Beige Book, what the Chair says in public, and two statistical releases."""
    events = _meetings(_decode(fetch(FOMC_URL)))
    try:
        entries = json.loads(_decode(fetch(FED_URL)))["events"]
        # An entry that is not filled in yet has no day.
        rows = [
            (e["month"], e["days"], e.get("time") or "", e["title"], e.get("description") or "")
            for e in entries
            if e.get("month") and e.get("days") and e.get("title")
        ]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValidationFailure("Unexpected response format from the Federal Reserve") from exc
    if not any(_match(FED, _text(row[3])) for row in rows):
        raise ValidationFailure("The Federal Reserve's calendar names no known release")
    for month, days, clock, name, description in rows:
        release, at = _match(FED, _text(name)), _clock(clock)
        if release is None or at is None:
            continue
        title, note = release.title, ""
        if release.slug == "fed-chair":
            title = f"{title}: {_text(description) or 'public appearance'}"
        elif release.kind == "policy":
            note = _text(description)
        for day in re.findall(r"\d+", str(days)):
            try:
                when = datetime.combine(date.fromisoformat(f"{month}-{int(day):02d}"), at, EASTERN)
            except ValueError as exc:
                raise ValidationFailure("Invalid date in the Federal Reserve's calendar") from exc
            events.append(_event(release, "US", when, url=FED_PAGE, note=note, title=title))
    return _calendar("the Federal Reserve", (FOMC, *FED), events)


def _ical(body: str) -> list[dict[str, str]]:
    """The events of an iCalendar file, by property name without its parameters. Long lines are folded."""
    unfolded = re.sub(r"\r?\n[ \t]", "", body)
    events = []
    for block in re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", unfolded, re.DOTALL):
        pairs = (line.split(":", 1) for line in block.splitlines() if ":" in line)
        events.append({name.split(";")[0]: re.sub(r"\\([,;\\])", r"\1", value).strip() for name, value in pairs})
    return events


def fetch_bea(config: dict[str, Any], since: date | None) -> Batch:
    """GDP, personal income with the PCE price index, and trade. Names end with the period: ", 4th Quarter 2026"."""
    events = []
    for entry in _ical(_decode(fetch(BEA_URL))):
        name = entry.get("SUMMARY", "")
        release = _match(BEA, name)
        if release is None:
            continue
        try:
            at = datetime.strptime(entry["DTSTART"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except (KeyError, ValueError) as exc:
            raise ValidationFailure("Invalid date in the calendar of the Bureau of Economic Analysis") from exc
        period = re.search(rf"((?:{'|'.join(QUARTERS)}) Quarter|{'|'.join(MONTHS)})\b.*?\d{{4}}", name)
        events.append(
            _event(release, "US", at, url="https://www.bea.gov/news/schedule", period=period[0] if period else "")
        )
    return _calendar("the Bureau of Economic Analysis", BEA, events)


def fetch_census(config: dict[str, Any], since: date | None) -> Batch:
    """Retail sales, durable goods, housing and inventories. Trade is a joint release and comes from the BEA."""
    events = []
    for row in re.findall(r"<tr\b.*?</tr>", _decode(fetch(CENSUS_URL)), re.DOTALL | re.IGNORECASE):
        cells = [_text(cell) for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.DOTALL | re.IGNORECASE)]
        release = _match(CENSUS, cells[0]) if len(cells) >= 4 else None
        if release is None:
            continue
        clock = _clock(cells[2])
        try:
            day = datetime.strptime(cells[1], "%B %d, %Y").date()
        except ValueError as exc:
            raise ValidationFailure("Invalid date in the calendar of the Census Bureau") from exc
        if clock is None:
            raise ValidationFailure("Invalid time in the calendar of the Census Bureau")
        at = datetime.combine(day, clock, EASTERN)
        events.append(_event(release, "US", at, url=CENSUS_URL, period=cells[3]))
    return _calendar("the Census Bureau", CENSUS, events)


def _before(year: int, month: int, every: int) -> str:
    """The month or quarter before a month, in words."""
    if every == 1:
        return f"{MONTHS[month - 2]} {year - (month == 1)}"
    quarter = (month - 1) // 3  # of the quarter before, counted from 1; 0 is the fourth of the year before
    return f"{QUARTERS[quarter - 1]} Quarter {year if quarter else year - 1}"


def fetch_bls(config: dict[str, Any], since: date | None) -> Batch:
    """Releases of the Bureau of Labor Statistics from the yearly schedule in ``releases``: for each year, the day of
    the month from January to December, or None. Nothing is fetched."""
    events, last = [], None
    for item in config["releases"]:
        release = Release("", item["slug"], item["title"], bool(item.get("major")), "release", item.get("latest", ""))
        every = item.get("every", 1)
        for year, days in item["days"].items():
            if len(days) != 12:
                raise ValidationFailure("A yearly release schedule names twelve months", details={"slug": item["slug"]})
            for month, day in enumerate(days, 1):
                if day is None:
                    continue
                at = datetime.combine(date(int(year), month, day), BLS_RELEASE, EASTERN)
                last = max(last or at, at)
                period = _before(int(year), month, every)
                # Productivity comes out twice for each quarter; the month tells the two apart.
                if item.get("revised"):
                    period += ", preliminary" if month % 3 == 2 else ", revised"
                events.append(_event(release, "US", at, url="https://www.bls.gov/schedule/", period=period))
    if last is None or last < datetime.now(UTC):
        raise ValidationFailure("The schedule of the Bureau of Labor Statistics ends here: add the next year")
    return _calendar("the Bureau of Labor Statistics", (), events)


# --- Euro area ------------------------------------------------------------------------------------

ECB = Release("", "ecb", "ECB interest rate decision", True, "policy", "deposit-rate:EA")


def fetch_ecb(config: dict[str, Any], since: date | None) -> Batch:
    """Monetary policy decisions: the second day of a meeting, the one with a press conference."""
    page = _decode(fetch(ECB_URL))
    events = []
    for term, text in re.findall(r"<dt>(.*?)</dt>\s*<dd>(.*?)</dd>", page, re.DOTALL | re.IGNORECASE):
        what = _text(text)
        if "monetary policy meeting" not in what or "non-monetary" in what or "press conference" not in what:
            continue
        try:
            day = datetime.strptime(_text(term), "%d/%m/%Y").date()
        except ValueError as exc:
            raise ValidationFailure("Invalid date in the calendar of the European Central Bank") from exc
        at = datetime.combine(day, ECB_DECISION, FRANKFURT)
        period = f"{day:%B} {day.year} meeting"
        events.append(_event(ECB, "EA", at, url=ECB_URL, period=period, note="Followed by a press conference"))
    return _calendar("the European Central Bank", (ECB,), events)


def fetch_eurostat(config: dict[str, Any], since: date | None) -> Batch:
    """Euro indicators, Eurostat's news releases. The calendar gives the day; they come out at 11:00."""
    events = []
    for entry in _ical(_decode(fetch(EUROSTAT_URL, params={"theme": "0", "category": "0"}))):
        release = _match(EUROSTAT, entry.get("SUMMARY", ""))
        if release is None or "Euro indicators" not in entry.get("X-CATEGORY", ""):
            continue
        try:
            day = datetime.strptime(entry["DTSTART"][:8], "%Y%m%d").date()
        except (KeyError, ValueError) as exc:
            raise ValidationFailure("Invalid date in the calendar of Eurostat") from exc
        at = datetime.combine(day, EURO_INDICATORS, LUXEMBOURG)
        events.append(_event(release, "EA", at, url="https://ec.europa.eu/eurostat/news/release-calendar"))
    return _calendar("Eurostat", EUROSTAT, events)
