"""Ingestion flow: fetch, validate, normalize, quality rules, versioned store, freshness (section 4.6).

A schema violation stops the run: nothing from it is stored and the previous version stays in place.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import delete, exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, aliased

from core.canonical import Batch, FilingCoverageIn, InsiderCoverageIn
from core.db import Base, system_session
from core.errors import AurexError, NotFound, ValidationFailure
from core.types import utcnow
from modules.datalab import derived
from modules.datalab.models import (
    CalendarEvent,
    CompanyFiling,
    ConnectorRun,
    Dataset,
    Document,
    Entity,
    Fact,
    InsiderFiling,
    InsiderTransaction,
    Instrument,
    LicenseRecord,
    Passage,
    Series,
)
from modules.datalab.quality import JUMP_LIMIT, assess, split_passages
from modules.integration import auctions, calendars, cftc, demo, ecb, eurostat, oecd, sec, treasury
from modules.logging import Severity, log

Connector = Callable[[dict[str, Any], date | None], Batch]
CONNECTORS: dict[str, Connector] = {
    "demo": demo.fetch,
    "ecb_fx": ecb.fetch_fx,
    "ecb_series": ecb.fetch_series,
    "ecb_press": ecb.fetch_press,
    "eurostat": eurostat.fetch_indicators,
    "oecd": oecd.fetch_indicators,
    "treasury_yields": treasury.fetch_yields,
    "curve_spreads": derived.fetch_curve_spreads,
    "cftc_positions": cftc.fetch_positions,
    "treasury_auctions": auctions.fetch_auctions,
    "fed_calendar": calendars.fetch_fed,
    "bea_calendar": calendars.fetch_bea,
    "census_calendar": calendars.fetch_census,
    "bls_calendar": calendars.fetch_bls,
    "ecb_calendar": calendars.fetch_ecb,
    "eurostat_calendar": calendars.fetch_eurostat,
    "sec_index": sec.fetch_index,
    "sec_company": sec.fetch_company,
    "sec_insiders": sec.fetch_insiders,
    "sec_filings": sec.fetch_filings,
}
FULL_REFRESH = {"sec_index", "sec_company", "sec_insiders", "sec_filings", "ecb_press"}
# Connectors that read each filing once, and where the filings are kept.
FILINGS_OF = {"sec_insiders": InsiderFiling, "sec_filings": CompanyFiling}
Screen = Callable[[str], bool]
CHUNK = 1000


@dataclass
class RunResult:
    run_id: UUID
    dataset: str
    status: str
    stored: dict[str, int] = field(default_factory=dict)
    series_ids: list[UUID] = field(default_factory=list)
    new_document_ids: list[UUID] = field(default_factory=list)
    error_code: str = ""


def _chunks(rows: list, size: int = CHUNK):
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def run_dataset(
    code: str, *, trigger: str = "schedule", params: dict[str, Any] | None = None, screen: Screen | None = None
) -> RunResult:
    """Run one connector for one dataset. ``screen`` flags instruction-like passages (injected by the caller)."""
    with system_session() as session:
        dataset = session.scalar(select(Dataset).where(Dataset.code == code))
        if dataset is None:
            raise NotFound("Dataset not found")
        if session.get(LicenseRecord, dataset.license_id) is None:
            raise ValidationFailure("A dataset without a license record is not ingested")
        connector = CONNECTORS.get(dataset.connector)
        if connector is None:
            raise ValidationFailure("Dataset has no ingestion connector")
        run = ConnectorRun(dataset_id=dataset.id, trigger=trigger)
        session.add(run)
        session.flush()
        run_id, dataset_id = run.id, dataset.id
        config = {**dataset.config, **(params or {})}
        since = None
        if dataset.connector not in FULL_REFRESH and dataset.latest_ref_time is not None:
            since = (dataset.latest_ref_time - timedelta(days=int(config.get("overlap_days", 14)))).date()
        config["loaded_series"] = set(
            session.scalars(
                select(Series.code).where(Series.dataset_id == dataset_id, Series.latest_ref_time.is_not(None))
            )
        )
        if dataset.connector == "sec_company":
            known = session.scalars(
                select(Document.key).where(Document.dataset_id == dataset_id, Document.passage_count > 1)
            ).all()
            config["known_documents"] = set(known)
        if kept := FILINGS_OF.get(dataset.connector):
            stored = select(kept.accession).join(Entity).where(Entity.key == sec.company_key(config))
            config["known_filings"] = set(session.scalars(stored))

    try:
        try:
            batch = connector(config, since)
        except PydanticValidationError as exc:
            raise ValidationFailure(
                "Provider data failed schema validation", details={"issues": len(exc.errors())}
            ) from exc
        with system_session() as session:
            dataset = session.get(Dataset, dataset_id)
            result = _store(session, dataset, run_id, batch, screen)
            run = session.get(ConnectorRun, run_id)
            run.status, run.finished_at = "success", utcnow()
            run.received, run.stored, run.quality = batch.counts(), result.stored, result.quality
            dataset.status, dataset.status_detail = "ok", ""
            dataset.last_run_at = dataset.last_success_at = utcnow()
            dataset.consecutive_failures = 0
        log("datalab", "ingestion.completed", dataset=code, stored=result.stored, quality=result.quality)
        return RunResult(run_id, code, "success", result.stored, result.series_ids, result.new_document_ids)
    except AurexError as exc:
        return _fail(run_id, dataset_id, code, exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001 - a connector fault must not stop the worker
        return _fail(run_id, dataset_id, code, "internal_error", type(exc).__name__)


def _fail(run_id: UUID, dataset_id: UUID, code: str, error_code: str, detail: str) -> RunResult:
    with system_session() as session:
        run = session.get(ConnectorRun, run_id)
        dataset = session.get(Dataset, dataset_id)
        run.status, run.finished_at = "failed", utcnow()
        run.error_code, run.error_detail = error_code, detail[:400]
        dataset.last_run_at = utcnow()
        dataset.status = "not_configured" if error_code == "connector_not_configured" else "failed"
        dataset.status_detail = detail[:300]
        dataset.consecutive_failures += 1
        failures = dataset.consecutive_failures
    repeated = failures >= 3 and error_code == "validation_failed"
    log(
        "datalab",
        "ingestion.failed",
        Severity.SECURITY if repeated else Severity.WARN,
        dataset=code,
        error_code=error_code,
        consecutive_failures=failures,
    )
    return RunResult(run_id, code, "failed", error_code=error_code)


@dataclass
class _Stored:
    stored: dict[str, int]
    quality: dict[str, int]
    series_ids: list[UUID]
    new_document_ids: list[UUID]


def _continue_as(session: Session, former_key: str, key: str) -> None:
    """Let a company go on under a new key. Its record keeps its id, so links to it still work, and takes over what
    was already stored under the new key."""
    # One import at a time joins a company; the next one then reads the committed result.
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"continue:{key}"))))
    former = session.scalar(select(Entity).where(Entity.key == former_key))
    if former is None:
        return  # done by an earlier run, or never stored under the former key
    newer = session.scalar(select(Entity).where(Entity.key == key))
    keys = {former_key, *(newer.meta.get("former_keys", []) if newer else [])}
    kept, dropped = former, newer
    if newer and former_key in newer.meta.get("former_keys", []):
        kept, dropped = newer, former  # joined before; another import has stored the former key again
    tracked = former.tracked or bool(newer and newer.tracked)
    kept_id, meta = kept.id, {**kept.meta, "former_keys": sorted(keys)}
    if dropped is not None:
        _move(session, dropped.id, kept_id)
    session.execute(update(Entity).where(Entity.id == kept_id).values(key=key, tracked=tracked, meta=meta))
    # Neither record covered the filings of both registrants.
    unread = ("insiders_synced_at", "insiders_since", "filings_synced_at", "filings_since")
    session.execute(update(Entity).where(Entity.id == kept_id).values(dict.fromkeys(unread)))
    log("datalab", "entity.continued", former=former_key, key=key)


def _move(session: Session, source: UUID, target: UUID) -> None:
    """Move everything stored for one company record to another, and delete the emptied record."""
    for model in (Document, CalendarEvent, Instrument):
        session.execute(update(model).where(model.entity_id == source).values(entity_id=target))
    # Rows of other modules that say in their model that they stay with the company, such as alerts
    for column in (c for table in Base.metadata.tables.values() for c in table.c if c.info.get("follows_company")):
        session.execute(update(column.table).where(column == source).values({column.name: target}))
    twin = aliased(Fact)
    same = [getattr(twin, name) == getattr(Fact, name) for name in ("concept", "unit", "period_end", "accession")]
    same.append(twin.period_start.is_not_distinct_from(Fact.period_start))
    session.execute(
        update(Fact)
        .where(Fact.entity_id == source, ~exists().where(twin.entity_id == target, *same))
        .values(entity_id=target)
        .execution_options(synchronize_session=False)
    )
    for kind in FILINGS_OF.values():
        stored = select(kind.accession).where(kind.entity_id == target)
        session.execute(
            update(kind)
            .where(kind.entity_id == source, kind.accession.not_in(stored))
            .values(entity_id=target)
            .execution_options(synchronize_session=False)
        )
    session.execute(delete(Entity).where(Entity.id == source))  # with the facts both already had


def _store(session: Session, dataset: Dataset, run_id: UUID, batch: Batch, screen: Screen | None) -> _Stored:
    stored: dict[str, int] = {}

    # Entities
    for entity in batch.entities:
        for former_key in entity.replaces:
            _continue_as(session, former_key, entity.key)
    for rows in _chunks([e.model_dump(exclude={"replaces"}) | {"dataset_id": dataset.id} for e in batch.entities]):
        stmt = pg_insert(Entity).values(rows)
        ex = stmt.excluded
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Entity.key],
                set_={
                    "name": ex.name,
                    "ticker": func.coalesce(ex.ticker, Entity.ticker),
                    "cik": func.coalesce(ex.cik, Entity.cik),
                    "lei": func.coalesce(ex.lei, Entity.lei),
                    "country": func.coalesce(ex.country, Entity.country),
                    "sector": func.coalesce(ex.sector, Entity.sector),
                    "industry": func.coalesce(ex.industry, Entity.industry),
                    "meta": Entity.meta.op("||")(ex.meta),
                },
            )
        )
    stored["entities"] = len(batch.entities)
    entity_keys = {
        k
        for k in (
            [e.key for e in batch.entities]
            + [i.entity_key for i in batch.instruments]
            + [d.entity_key for d in batch.documents]
            + [f.entity_key for f in batch.facts]
            + [e.entity_key for e in batch.events]
            + [f.entity_key for f in batch.insider_filings]
            + [c.entity_key for c in batch.insider_coverage]
            + [f.entity_key for f in batch.company_filings]
            + [c.entity_key for c in batch.filing_coverage]
        )
        if k
    }
    entity_ids: dict[str, UUID] = {}
    for keys in _chunks(sorted(entity_keys), 5000):
        entity_ids.update(session.execute(select(Entity.key, Entity.id).where(Entity.key.in_(keys))).all())

    def entity_id(key: str | None) -> UUID | None:
        if key is None:
            return None
        if key not in entity_ids:
            raise ValidationFailure("Batch refers to an unknown entity")
        return entity_ids[key]

    # Instruments
    rows = [
        {
            "symbol": i.symbol,
            "name": i.name,
            "type": i.type.value,
            "currency": i.currency,
            "venue": i.venue,
            "status": i.status,
            "entity_id": entity_id(i.entity_key),
            "external_ids": i.external_ids,
            "dataset_id": dataset.id,
            "tenant_id": dataset.tenant_id,
        }
        for i in batch.instruments
    ]
    for part in _chunks(rows):
        stmt = pg_insert(Instrument).values(part)
        ex = stmt.excluded
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Instrument.symbol],
                set_={
                    "name": ex.name,
                    "venue": ex.venue,
                    "status": ex.status,
                    "entity_id": ex.entity_id,
                    "external_ids": ex.external_ids,
                    "currency": ex.currency,
                },
                where=Instrument.dataset_id == dataset.id,
            )
        )
    stored["instruments"] = len(rows)
    symbols = [s.instrument_symbol for s in batch.series if s.instrument_symbol]
    instrument_ids = (
        dict(session.execute(select(Instrument.symbol, Instrument.id).where(Instrument.symbol.in_(symbols))).all())
        if symbols
        else {}
    )

    # Series
    for s in batch.series:
        stmt = pg_insert(Series).values(
            code=s.code,
            name=s.name,
            kind=s.kind,
            unit=s.unit,
            currency=s.currency,
            frequency=s.frequency,
            has_ohlc=s.has_ohlc,
            instrument_id=instrument_ids.get(s.instrument_symbol),
            dataset_id=dataset.id,
            tenant_id=dataset.tenant_id,
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Series.code],
                set_={
                    "name": s.name,
                    "unit": s.unit,
                    "currency": s.currency,
                    "frequency": s.frequency,
                    "has_ohlc": s.has_ohlc,
                    "instrument_id": instrument_ids.get(s.instrument_symbol),
                },
                where=Series.dataset_id == dataset.id,
            )
        )
    stored["series"] = len(batch.series)

    # Observations: quality rules, then a new version only where a value is new or changed
    series_rows = {}
    quality: dict[str, int] = {}
    if batch.observations:
        codes = sorted({o.series_code for o in batch.observations})
        series_rows = {
            r.code: r
            for r in session.execute(
                select(Series.code, Series.id, Series.kind, Series.latest_value).where(
                    Series.code.in_(codes), Series.dataset_id == dataset.id
                )
            )
        }
        if missing := set(codes) - set(series_rows):
            raise ValidationFailure("Observations refer to an undeclared series", details={"count": len(missing)})
        kept, quality = assess(batch.series, batch.observations)
        stored["observations"] = _store_observations(session, run_id, dataset.tenant_id, series_rows, kept)
        ids = [r.id for r in series_rows.values()]
        session.execute(text(_REFRESH_LATEST), {"ids": ids})
        dataset.latest_ref_time = session.scalar(
            select(func.max(Series.latest_ref_time)).where(Series.dataset_id == dataset.id)
        )

    # Documents and passages
    new_documents: list[UUID] = []
    flagged = 0
    for doc in batch.documents:
        body = doc.body or doc.title
        digest = hashlib.sha256(body.encode()).hexdigest()
        existing = session.scalar(select(Document).where(Document.dataset_id == dataset.id, Document.key == doc.key))
        if existing and (existing.content_hash == digest or existing.passage_count > 1 >= body.count("\n")):
            continue  # unchanged, or a stored full text that this run did not fetch again
        row = existing or Document(dataset_id=dataset.id, key=doc.key, tenant_id=dataset.tenant_id)
        row.entity_id, row.doc_type, row.title = entity_id(doc.entity_key), doc.doc_type, doc.title
        row.url, row.published_at, row.language = doc.url, doc.published_at, doc.language
        row.content_hash, row.meta = digest, doc.meta
        session.add(row)
        session.flush()
        if existing:
            session.execute(delete(Passage).where(Passage.document_id == row.id))
        else:
            new_documents.append(row.id)
        parts = split_passages(body)
        passages = []
        for ordinal, (location, chunk) in enumerate(parts):
            bad = bool(screen and screen(chunk))
            flagged += bad
            passages.append(
                {
                    "document_id": row.id,
                    "tenant_id": dataset.tenant_id,
                    "ordinal": ordinal,
                    "location": location,
                    "text": chunk,
                    "flagged": bad,
                }
            )
        for part in _chunks(passages, 500):
            session.execute(pg_insert(Passage).values(part))
        row.passage_count = len(passages)
        row.screening = "flagged" if any(p["flagged"] for p in passages) else "clear"
        if dataset.latest_ref_time is None or doc.published_at > dataset.latest_ref_time:
            dataset.latest_ref_time = doc.published_at
    stored["documents"] = len(new_documents)
    if flagged:
        quality["flagged_passages"] = flagged

    # Facts: one row per reported value and filing; a restatement is a new row with a later filing date
    fact_rows = [
        f.model_dump(exclude={"entity_key"}) | {"entity_id": entity_id(f.entity_key), "dataset_id": dataset.id}
        for f in batch.facts
    ]
    inserted = 0
    for part in _chunks(fact_rows):
        inserted += len(session.execute(pg_insert(Fact).values(part).on_conflict_do_nothing().returning(Fact.id)).all())
    stored["facts"] = inserted
    if batch.facts:
        session.execute(
            update(Entity)
            .where(Entity.id.in_({r["entity_id"] for r in fact_rows}))
            .values(facts_synced_at=utcnow(), tracked=True)
        )

    # Calendar events
    series_by_code = {c: r.id for c, r in series_rows.items()}
    events = {event.key: event for event in batch.events}
    for chunk in _chunks(list(events.values())):
        stmt = pg_insert(CalendarEvent).values(
            [
                event.model_dump(include={"key", "kind", "title", "scheduled_at", "meta"})
                | {
                    "dataset_id": dataset.id,
                    "entity_id": entity_id(event.entity_key),
                    "series_id": series_by_code.get(event.series_code),
                }
                for event in chunk
            ]
        )
        session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CalendarEvent.dataset_id, CalendarEvent.key],
                set_={name: stmt.excluded[name] for name in ("title", "scheduled_at", "meta")},
            )
        )
    if batch.events_from is not None:
        _complete_calendar(session, dataset, batch.events_from, set(events))
    stored["events"] = len(batch.events)

    # Insider filings are never edited at the source: a correction is a filing of its own
    inserted = 0
    for filing in batch.insider_filings:
        filing_id = session.scalar(
            pg_insert(InsiderFiling)
            .values(
                **filing.model_dump(exclude={"entity_key", "transactions"}),
                entity_id=entity_id(filing.entity_key),
                dataset_id=dataset.id,
            )
            .on_conflict_do_nothing()
            .returning(InsiderFiling.id)
        )
        if filing_id is None:
            continue
        inserted += 1
        if dataset.latest_ref_time is None or filing.filed_at > dataset.latest_ref_time:
            dataset.latest_ref_time = filing.filed_at
        if filing.transactions:
            lines = [t.model_dump() | {"filing_id": filing_id, "ordinal": i} for i, t in enumerate(filing.transactions)]
            session.execute(pg_insert(InsiderTransaction).values(lines))
    stored["insider_filings"] = inserted
    for coverage in batch.insider_coverage:
        _cover_insiders(session, entity_id(coverage.entity_key), coverage)
        if coverage.unreadable:
            quality["unreadable_filings"] = quality.get("unreadable_filings", 0) + coverage.unreadable

    added: list[datetime] = []
    for rows in _chunks(
        [
            f.model_dump(exclude={"entity_key"}) | {"entity_id": entity_id(f.entity_key), "dataset_id": dataset.id}
            for f in batch.company_filings
        ]
    ):
        stmt = pg_insert(CompanyFiling).values(rows).on_conflict_do_nothing()
        added += session.scalars(stmt.returning(CompanyFiling.filed_at))
    stored["company_filings"] = len(added)
    if added and (dataset.latest_ref_time is None or max(added) > dataset.latest_ref_time):
        dataset.latest_ref_time = max(added)
    for covered in batch.filing_coverage:
        _cover_filings(session, entity_id(covered.entity_key), covered)
        if covered.unreadable:
            quality["unreadable_filings"] = quality.get("unreadable_filings", 0) + covered.unreadable
    return _Stored(stored, quality, [r.id for r in series_rows.values()], new_documents)


def _complete_calendar(session: Session, dataset: Dataset, start: datetime, named: set[str]) -> None:
    """Forget the events from ``start`` on that the provider no longer names, and note how far the past is known."""
    of_dataset = CalendarEvent.dataset_id == dataset.id
    later = session.scalars(select(CalendarEvent.key).where(of_dataset, CalendarEvent.scheduled_at >= start))
    gone = [key for key in later if key not in named]
    for keys in _chunks(gone):
        session.execute(delete(CalendarEvent).where(of_dataset, CalendarEvent.key.in_(keys)))
    if gone:
        log("datalab", "calendar.events_withdrawn", dataset=dataset.code, count=len(gone))
    dataset.latest_ref_time = session.scalar(
        select(func.max(CalendarEvent.scheduled_at)).where(of_dataset, CalendarEvent.scheduled_at <= utcnow())
    )


def _cover_insiders(session: Session, entity_id: UUID, coverage: InsiderCoverageIn) -> None:
    """Record from which day on the insider filings of a company are complete."""
    entity = session.get(Entity, entity_id)
    since, last = entity.insiders_since, entity.insiders_synced_at
    unbroken = coverage.complete and since is not None and last is not None and last.date() >= coverage.since
    entity.insiders_since = min(since, coverage.since) if unbroken else coverage.since
    if coverage.complete:  # otherwise the company stays due, and the next run reads the older filings
        entity.insiders_synced_at = utcnow()


def _cover_filings(session: Session, entity_id: UUID, coverage: FilingCoverageIn) -> None:
    """Record from which day on the filings of a company are complete. Runs in a row add up, as for insiders."""
    entity = session.get(Entity, entity_id)
    since, last = entity.filings_since, entity.filings_synced_at
    unbroken = since is not None and last is not None and last.date() >= coverage.since
    entity.filings_since = min(since, coverage.since) if unbroken else coverage.since
    entity.filings_synced_at = utcnow()


_REFRESH_LATEST = """
UPDATE series s SET latest_ref_time = l.ref_time, latest_value = l.value, previous_value = l.prev
FROM (
    SELECT series_id, ref_time, value, prev FROM (
        SELECT series_id, ref_time, value,
               LEAD(value) OVER (PARTITION BY series_id ORDER BY ref_time DESC) AS prev,
               ROW_NUMBER() OVER (PARTITION BY series_id ORDER BY ref_time DESC) AS rn
        FROM (
            SELECT DISTINCT ON (series_id, ref_time) series_id, ref_time, value
            FROM observations WHERE series_id = ANY(:ids)
            ORDER BY series_id, ref_time, version DESC
        ) current_values
    ) ranked WHERE rn = 1
) l WHERE s.id = l.series_id
"""

# A first version is known from the estimated publication time, but never later than now: a value AUREX
# stores is known to AUREX from that moment, so a same-day estimate must not hide it from "as of now" reads.
# A changed status is a new version too, except where the status depends on the neighbouring values (JUMP_LIMIT):
# there it can differ with the first day of the run, and says nothing new about the value.
_INSERT_VERSIONS = """
INSERT INTO observations (series_id, ref_time, version, value, open, high, low, volume, known_at, quality,
                          run_id, tenant_id)
SELECT i.series_id, i.ref_time, COALESCE(cur.version, 0) + 1, i.value, i.open, i.high, i.low, i.volume,
       CASE WHEN cur.version IS NULL THEN LEAST(COALESCE(i.known_at, now()), now()) ELSE now() END, i.quality,
       %(run)s, %(tenant)s
FROM _obs_in i
LEFT JOIN LATERAL (
    SELECT version, value, open, high, low, volume, quality FROM observations o
    WHERE o.series_id = i.series_id AND o.ref_time = i.ref_time ORDER BY version DESC LIMIT 1
) cur ON true
WHERE cur.version IS NULL OR cur.value IS DISTINCT FROM i.value OR cur.open IS DISTINCT FROM i.open
   OR cur.high IS DISTINCT FROM i.high OR cur.low IS DISTINCT FROM i.low OR cur.volume IS DISTINCT FROM i.volume
   OR (i.own_status AND cur.quality IS DISTINCT FROM i.quality)
"""


def _store_observations(
    session: Session, run_id: UUID, tenant_id: UUID | None, series_rows: dict, observations: list
) -> int:
    raw = session.connection().connection.driver_connection
    with raw.cursor() as cursor:
        cursor.execute(
            "CREATE TEMP TABLE IF NOT EXISTS _obs_in (series_id uuid, ref_time timestamptz, value numeric, "
            "open numeric, high numeric, low numeric, volume numeric, known_at timestamptz, quality text, "
            "own_status boolean) ON COMMIT DROP"
        )
        cursor.execute("TRUNCATE _obs_in")
        with cursor.copy(
            "COPY _obs_in (series_id, ref_time, value, open, high, low, volume, known_at, quality, own_status) "
            "FROM STDIN"
        ) as copy:
            for o in observations:
                copy.write_row(
                    (
                        series_rows[o.series_code].id,
                        o.ref_time,
                        o.value,
                        o.open,
                        o.high,
                        o.low,
                        o.volume,
                        o.known_at,
                        o.quality.value,
                        series_rows[o.series_code].kind not in JUMP_LIMIT,
                    )
                )
        cursor.execute(_INSERT_VERSIONS, {"run": run_id, "tenant": tenant_id})
        return cursor.rowcount
