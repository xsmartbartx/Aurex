"""SEC EDGAR connector: company index, filings and XBRL company facts.

Terms: free access, at most 10 requests per second, and automated clients declare a User-Agent with
contact details. The operator supplies it in ``AUREX_SEC_USER_AGENT``; without it the connector is
not configured and makes no request.
"""

import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any
from xml.etree.ElementTree import Element  # noqa: S405 - a type; parsing goes through parse_xml

from pydantic import ValidationError as PydanticValidationError

from core.canonical import (
    Batch,
    CompanyFilingIn,
    DocumentIn,
    EntityIn,
    EventIn,
    FactIn,
    FilingCoverageIn,
    InsiderCoverageIn,
    InsiderFilingIn,
    InsiderTransactionIn,
    InstrumentIn,
)
from core.concepts import CONCEPTS
from core.config import get_settings
from core.errors import AurexError, ProviderError, ValidationFailure
from core.filings import STAKES, base, is_kept
from core.types import InstrumentType
from modules.integration.http import fetch
from modules.integration.markup import parse_xml
from modules.logging import Severity, log
from modules.validation import Lenient, validate

FORMS = {"10-K", "10-Q", "8-K", "20-F", "40-F", "6-K", "10-K/A", "10-Q/A"}
BODY_FORMS = {"10-K", "10-Q", "20-F"}
_WANTED = {name for names in CONCEPTS.values() for name in names}
_BLOCK = {"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section"}
_SKIP = {"script", "style", "head", "ix:header", "ix:hidden"}


def configured() -> bool:
    agent = get_settings().sec_user_agent.strip()
    return bool(agent) and "@" in agent


def _get(url: str, **kwargs: Any) -> bytes:
    if not configured():
        raise ProviderError(
            "SEC connector needs AUREX_SEC_USER_AGENT with a contact address", code="connector_not_configured"
        )
    return fetch(url, headers={"User-Agent": get_settings().sec_user_agent.strip()}, **kwargs)


def _json(url: str) -> Any:
    try:
        return json.loads(_get(url))
    except json.JSONDecodeError as exc:
        raise ValidationFailure("SEC response is not valid JSON") from exc


def cik10(cik: str | int) -> str:
    digits = str(cik).strip().lstrip("0") or "0"
    if not digits.isdigit() or len(digits) > 10:
        raise ValidationFailure("Invalid CIK")
    return digits.zfill(10)


class _Index(Lenient):
    fields: list[str]
    data: list[list[Any]]


def fetch_index(config: dict[str, Any], since: date | None) -> Batch:
    """Every company with a ticker: entities and equity instruments. Prices are not part of EDGAR."""
    index = validate(_Index, _json("https://www.sec.gov/files/company_tickers_exchange.json"), what="SEC index")
    if index.fields[:4] != ["cik", "name", "ticker", "exchange"]:
        raise ValidationFailure("SEC company index changed its layout")
    batch = Batch()
    seen_entities: set[str] = set()
    seen_symbols: set[str] = set()
    pattern = re.compile(r"^[A-Z0-9][A-Z0-9.\-]*$")
    for row in index.data:
        cik, name, ticker, exchange = row[0], str(row[1] or "").strip(), str(row[2] or "").upper(), row[3]
        if not name or not pattern.match(ticker) or ticker in seen_symbols:
            continue
        key = f"cik:{cik10(cik)}"
        seen_symbols.add(ticker)
        if key not in seen_entities:
            seen_entities.add(key)
            batch.entities.append(EntityIn(key=key, name=name[:200], ticker=ticker[:32], cik=cik10(cik), country="US"))
        batch.instruments.append(
            InstrumentIn(
                symbol=ticker[:32],
                name=name[:200],
                type=InstrumentType.EQUITY,
                currency="USD",
                venue=(str(exchange)[:40] if exchange else None),
                entity_key=key,
                external_ids={"cik": cik10(cik)},
            )
        )
    return batch


class _Recent(Lenient):
    accessionNumber: list[str]
    filingDate: list[str]
    form: list[str]
    primaryDocument: list[str]
    primaryDocDescription: list[str] = []
    acceptanceDateTime: list[str] = []
    reportDate: list[str] = []
    items: list[str] = []
    fileNumber: list[str] = []


class _Filings(Lenient):
    recent: _Recent
    files: list[dict[str, Any]] = []  # older filings, in files of their own


class _Submissions(Lenient):
    cik: str | int
    name: str
    sic: str = ""
    sicDescription: str = ""
    tickers: list[str] = []
    exchanges: list[str | None] = []
    filings: _Filings


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP:
            self._skip += 1
        elif tag in _BLOCK:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(raw: bytes) -> str:
    parser = _TextExtractor()
    parser.feed(raw.decode("utf-8", errors="replace"))
    lines = (" ".join(line.split()) for line in "".join(parser.parts).replace("\xa0", " ").split("\n"))
    return "\n".join(line for line in lines if line)


def _when(accepted: str, filed: str) -> datetime:
    try:
        return datetime.fromisoformat(accepted.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return datetime.combine(date.fromisoformat(filed), time(0, tzinfo=UTC))


def _submissions(cik: str) -> _Submissions:
    return validate(_Submissions, _json(f"https://data.sec.gov/submissions/CIK{cik}.json"), what="SEC submissions")


def _registrants(config: dict[str, Any]) -> tuple[str, list[str]]:
    """The number a company files under now, and those of the registrants it took the place of."""
    successors = config.get("successors") or {}
    cik = cik10(config["cik"])
    cik = successors.get(cik, cik)
    return cik, sorted(old for old, new in successors.items() if new == cik)


def company_key(config: dict[str, Any]) -> str:
    return f"cik:{_registrants(config)[0]}"


def fetch_company(config: dict[str, Any], since: date | None) -> Batch:
    """Profile, recent filings and reported facts for one company (``config['cik']``).

    ``config['successors']`` maps a former registrant to the one that took its place. The two are one company: it
    carries the number, name and ticker of the successor, and the filings and facts of both.
    """
    cik, former = _registrants(config)
    key = f"cik:{cik}"
    sub = _submissions(cik)
    ticker = sub.tickers[0].upper() if sub.tickers else None
    batch = Batch(
        entities=[
            EntityIn(
                key=key,
                name=sub.name[:200],
                ticker=ticker,
                cik=cik,
                country="US",
                industry=sub.sicDescription[:160] or None,
                meta={"sic": sub.sic},
                replaces=[f"cik:{old}" for old in former],
            )
        ]
    )
    reports = _filings(batch, cik, sub, key, config, since)
    batch.facts = _facts(cik, key)
    for old in former:
        # The history rarely changes and is usually stored already, so it must not hold up the current reports.
        try:
            facts = _facts(old, key)
            reports = _filings(batch, old, _submissions(old), key, config, since, reports)
            batch.facts += facts
        except AurexError as exc:
            log("datalab", "sec.former_registrant_unavailable", Severity.WARN, cik=old, error_code=exc.code)
    return batch


def _filings(
    batch: Batch,
    cik: str,
    sub: _Submissions,
    key: str,
    config: dict[str, Any],
    since: date | None,
    candidates: int = 0,
) -> int:
    """Add the recent filings of one registrant, up to the limits for the whole company. ``candidates`` counts the
    reports considered for full text so far; the new count is returned."""
    recent = sub.filings.recent
    max_filings = int(config.get("max_filings", 40))
    max_bodies = int(config.get("max_bodies", 3))
    known = config.get("known_documents") or set()
    listed = {document.key for document in batch.documents}
    for i, accession in enumerate(recent.accessionNumber):
        form = recent.form[i]
        if form not in FORMS or len(batch.documents) >= max_filings or accession in listed:
            continue  # one filing can name both registrants
        filed = recent.filingDate[i]
        published = _when(recent.acceptanceDateTime[i] if i < len(recent.acceptanceDateTime) else "", filed)
        if since and published.date() < since:
            continue
        primary = recent.primaryDocument[i]
        description = recent.primaryDocDescription[i] if i < len(recent.primaryDocDescription) else ""
        report = recent.reportDate[i] if i < len(recent.reportDate) else ""
        url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{primary}"
        body = None
        if form in BODY_FORMS and primary.lower().endswith((".htm", ".html")):
            candidates += 1  # full text is kept for the most recent reports only
            if candidates <= max_bodies and accession not in known:
                body = html_to_text(_get(url, max_bytes=60 * 1024 * 1024, timeout=120.0))
        title = f"{sub.name} — {form}" + (f" for period ending {report}" if report else "")
        batch.documents.append(
            DocumentIn(
                key=accession,
                doc_type=form,
                title=title[:400],
                url=url,
                published_at=published,
                entity_key=key,
                body=body or f"{title}. {description}".strip(),
                meta={"accession": accession, "report_date": report, "description": description[:200]},
            )
        )
        batch.events.append(
            EventIn(
                key=f"filing:{accession}",
                kind="filing",
                title=title[:300],
                scheduled_at=published,
                entity_key=key,
                meta={"form": form},
            )
        )
    return candidates


def _facts(cik: str, key: str) -> list[FactIn]:
    payload = _json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    gaap = (payload.get("facts") or {}).get("us-gaap") if isinstance(payload, dict) else None
    if not isinstance(gaap, dict):
        return []
    facts: list[FactIn] = []
    seen: set[tuple] = set()
    for concept, body in gaap.items():
        if concept not in _WANTED or not isinstance(body, dict):
            continue
        for unit, rows in (body.get("units") or {}).items():
            for row in rows:
                try:
                    fact = FactIn(
                        entity_key=key,
                        concept=concept,
                        label=str(body.get("label") or "")[:300],
                        unit=str(unit)[:40],
                        value=Decimal(str(row["val"])),
                        period_start=date.fromisoformat(row["start"]) if row.get("start") else None,
                        period_end=date.fromisoformat(row["end"]),
                        fiscal_year=row.get("fy"),
                        fiscal_period=row.get("fp"),
                        form=(row.get("form") or "")[:12] or None,
                        accession=row["accn"],
                        filed_at=date.fromisoformat(row["filed"]),
                    )
                except (KeyError, ValueError, InvalidOperation) as exc:
                    raise ValidationFailure(
                        "Malformed fact in SEC company facts", details={"concept": concept}
                    ) from exc
                identity = (concept, fact.unit, fact.period_start, fact.period_end, fact.accession)
                if identity not in seen:
                    seen.add(identity)
                    facts.append(fact)
    return facts


# --- Kinds of filings and large owners -------------------------------------------------------------

MAX_UNREADABLE = 3  # filings of one run; more of them means that the layout changed
PERMANENT = {"provider_not_found", "provider_oversized"}  # a document that the next run would not get either


def fetch_filings(config: dict[str, Any], since: date | None) -> Batch:
    """What one company (``config['cik']``) filed in the last ``config['days']``, and who reports a large stake in it.

    Only the forms of ``core.filings`` are kept. ``config['known_filings']`` are stored already and not read again.
    """
    cik, former = _registrants(config)
    key = f"cik:{cik}"
    start = datetime.now(UTC).date() - timedelta(days=int(config.get("days", 1095)))
    known = set(config.get("known_filings") or ())
    covered, unreadable, batch = start, 0, Batch()
    for registrant in (cik, *former):
        filings = _submissions(registrant).filings
        recent = filings.recent
        if filings.files and recent.filingDate:  # the oldest day listed can continue in the next file
            covered = max(covered, date.fromisoformat(min(recent.filingDate)) + timedelta(days=1))

        def at(column: list[str], i: int) -> str:
            return column[i] if i < len(column) else ""

        for i, accession in enumerate(recent.accessionNumber):
            form, filed = recent.form[i], date.fromisoformat(recent.filingDate[i])
            if not is_kept(form) or filed < start or accession in known:
                continue
            stake = base(form) in STAKES
            if stake and not at(recent.fileNumber, i).startswith("005-"):
                continue  # the company is the owner here, of shares in another one
            known.add(accession)  # one filing can name both registrants
            folder = f"https://www.sec.gov/Archives/edgar/data/{int(registrant)}/{accession.replace('-', '')}"
            primary, report = recent.primaryDocument[i], at(recent.reportDate, i)
            row: dict[str, Any] = {
                "entity_key": key,
                "accession": accession,
                "form": form,
                "items": [item for part in at(recent.items, i).split(",") if (item := part.strip())],
                "filed_on": filed,
                "filed_at": _when(at(recent.acceptanceDateTime, i), recent.filingDate[i]),
                "report_date": date.fromisoformat(report) if report else None,
                "url": f"{folder}/{primary}" if primary else f"{folder}/",
            }
            if stake and primary.endswith("primary_doc.xml"):  # data since December 2024, a page for readers before
                try:
                    raw = _get(f"{folder}/primary_doc.xml", max_bytes=5 * 1024 * 1024)
                    batch.company_filings.append(CompanyFilingIn(**row, **_stake(parse_xml(raw, "Schedule 13"))))
                    continue
                except (AurexError, PydanticValidationError, ValueError, InvalidOperation) as exc:
                    if isinstance(exc, ProviderError) and exc.code not in PERMANENT:
                        raise  # EDGAR is busy or down: the next run reads the form again
                    unreadable += 1  # listed without its holder
                    log("datalab", "sec.stake_unreadable", Severity.WARN, accession=accession, error=type(exc).__name__)
            batch.company_filings.append(CompanyFilingIn(**row))
    if unreadable > MAX_UNREADABLE:
        raise ValidationFailure("SEC Schedule 13D and 13G changed their layout", details={"unreadable": unreadable})
    batch.filing_coverage.append(FilingCoverageIn(entity_key=key, since=covered, unreadable=unreadable))
    return batch


def _stake(root: Element) -> dict[str, Any]:
    """The holder with the largest share in a Schedule 13D or 13G. Members of a group each report the same shares."""

    def values(node: Element, *names: str) -> list[str]:
        found = (" ".join((e.text or "").split()) for e in node.iter() if e.tag.rpartition("}")[2] in names)
        return [value for value in found if value]

    def first(node: Element, *names: str) -> str:
        return next(iter(values(node, *names)), "")

    def number(text: str) -> Decimal | None:
        found = re.match(r"[\d,]*\.?\d+", text)  # some write a sentence after the figure
        return Decimal(found[0].replace(",", "")) if found else None

    persons = [
        e
        for e in root.iter()
        if e.tag.rpartition("}")[2] in ("coverPageHeaderReportingPersonDetails", "reportingPersonInfo")
    ]
    reports = []
    for person in persons:
        percent = number(first(person, "classPercent", "percentOfClass"))
        shares = first(person, "reportingPersonBeneficiallyOwnedAggregateNumberOfShares", "aggregateAmountOwned")
        if percent is not None:
            owner = first(person, "reportingPersonCIK")  # only Schedule 13D states it
            reports.append((percent, number(shares), first(person, "reportingPersonName"), owner))
    if not reports:
        raise ValidationFailure("Schedule 13 without a holder")
    percent, shares, holder, owner = max(reports, key=lambda report: report[0])
    held = first(root, "eventDateRequiresFilingThisStatement", "dateOfEvent")
    filer = next((first(e, "cik") for e in root.iter() if e.tag.rpartition("}")[2] == "filerCredentials"), "")
    return {
        "holder": holder[:200],
        "holder_key": f"cik:{cik10(owner or filer)}" if owner or filer else "",
        "joint_holders": len(reports) - 1,
        "share_class": first(root, "securitiesClassTitle")[:120],
        "percent": percent,
        "shares": shares,
        "held_on": datetime.strptime(held, "%m/%d/%Y").date() if held else None,  # noqa: DTZ007 - a date
    }


# --- Insider transactions (Form 4) ----------------------------------------------------------------

INSIDER_FORMS = {"4", "4/A"}


def fetch_insiders(config: dict[str, Any], since: date | None) -> Batch:
    """Trades in one company's shares (``config['cik']``) that its insiders filed in the last ``config['days']``.

    One run reads at most ``config['max_new']`` new filings, the latest first. Until the rest is read, the coverage
    starts after the newest filing left out.
    """
    cik, former = _registrants(config)
    key = f"cik:{cik}"
    start = datetime.now(UTC).date() - timedelta(days=int(config.get("days", 365)))
    known = config.get("known_filings") or set()
    listed: dict[str, tuple[date, str, str, datetime]] = {}  # accession -> filed, form, url, published
    covered = start
    for registrant in (cik, *former):
        filings = _submissions(registrant).filings
        recent = filings.recent
        if filings.files and recent.filingDate:  # the oldest day listed can continue in the next file
            covered = max(covered, date.fromisoformat(min(recent.filingDate)) + timedelta(days=1))
        for i, accession in enumerate(recent.accessionNumber):
            filed = date.fromisoformat(recent.filingDate[i])
            if recent.form[i] not in INSIDER_FORMS or filed < start or accession in known or accession in listed:
                continue
            folder = f"https://www.sec.gov/Archives/edgar/data/{int(registrant)}/{accession.replace('-', '')}"
            accepted = recent.acceptanceDateTime[i] if i < len(recent.acceptanceDateTime) else ""
            listed[accession] = (
                filed,
                recent.form[i],
                f"{folder}/{recent.primaryDocument[i]}",
                _when(accepted, recent.filingDate[i]),
            )
    newest_first = sorted(listed.items(), key=lambda item: item[1][3], reverse=True)
    limit = int(config.get("max_new", 200))
    batch = Batch()
    unreadable = 0
    for accession, (filed, form, url, published) in newest_first[:limit]:
        # The listed address is the page for readers; the data has the same name one folder up.
        raw = _get(re.sub(r"/xslF345[^/]*/", "/", url), max_bytes=5 * 1024 * 1024)
        try:
            batch.insider_filings.append(
                _insider_filing(
                    parse_xml(raw, "Form 4"),
                    {cik, *former},
                    {
                        "entity_key": key,
                        "accession": accession,
                        "form": form,
                        "url": url,
                        "filed_on": filed,
                        "filed_at": published,
                    },
                )
            )
        except (AurexError, PydanticValidationError, ValueError, InvalidOperation) as exc:
            unreadable += 1
            log(
                "datalab", "sec.insider_filing_unreadable", Severity.WARN, accession=accession, error=type(exc).__name__
            )
    if unreadable > MAX_UNREADABLE:
        raise ValidationFailure("SEC ownership filings changed their layout", details={"unreadable": unreadable})
    left = newest_first[limit:]
    if left:
        covered = max(covered, left[0][1][0] + timedelta(days=1))
    batch.insider_coverage.append(
        InsiderCoverageIn(entity_key=key, since=covered, complete=not left, unreadable=unreadable)
    )
    return batch


def _text(node: Element, path: str) -> str:
    """The text at a path, or of the ``value`` below it: the schema wraps figures that may carry a footnote."""
    found = node.find(path)
    if found is None:
        return ""
    return " ".join((found.findtext("value") or found.text or "").split())


def _flag(node: Element, path: str) -> bool | None:
    value = _text(node, path).lower()
    return None if not value else value in ("1", "true")


def _amount(node: Element, path: str) -> Decimal | None:
    value = _text(node, path)
    return Decimal(value) if value else None


def _insider_filing(root: Element, issuers: set[str], known: dict[str, Any]) -> InsiderFilingIn:
    owners = root.findall("reportingOwner")
    if root.tag != "ownershipDocument" or not owners:
        raise ValidationFailure("Not an ownership document")
    owner, relation = owners[0], "reportingOwnerRelationship/"
    about_company = cik10(_text(root, "issuer/issuerCik")) in issuers
    amends = _text(root, "dateOfOriginalSubmission")
    lines = root.findall("nonDerivativeTable/nonDerivativeTransaction") if about_company else []
    return InsiderFilingIn(
        **known,
        about_company=about_company,
        owner_key=f"cik:{cik10(_text(owner, 'reportingOwnerId/rptOwnerCik'))}",
        owner_name=_text(owner, "reportingOwnerId/rptOwnerName")[:200],
        joint_owners=len(owners) - 1,
        is_director=bool(_flag(owner, relation + "isDirector")),
        is_officer=bool(_flag(owner, relation + "isOfficer")),
        is_ten_percent_owner=bool(_flag(owner, relation + "isTenPercentOwner")),
        title=(_text(owner, relation + "officerTitle") or _text(owner, relation + "otherText"))[:200],
        planned=_flag(root, "aff10b5One"),
        amends=date.fromisoformat(amends[:10]) if amends else None,
        transactions=[_insider_transaction(line) for line in lines],
    )


def _insider_transaction(line: Element) -> InsiderTransactionIn:
    acquired = _text(line, "transactionAmounts/transactionAcquiredDisposedCode")
    if acquired not in ("A", "D"):
        raise ValidationFailure("Transaction without a direction")
    return InsiderTransactionIn(
        security=_text(line, "securityTitle")[:200],
        traded_on=date.fromisoformat(_text(line, "transactionDate")[:10]),
        code=_text(line, "transactionCoding/transactionCode"),
        acquired=acquired == "A",
        shares=_amount(line, "transactionAmounts/transactionShares"),
        price=_amount(line, "transactionAmounts/transactionPricePerShare") or None,  # 0 stands for no price
        shares_after=_amount(line, "postTransactionAmounts/sharesOwnedFollowingTransaction"),
        direct=_text(line, "ownershipNature/directOrIndirectOwnership") != "I",
    )
