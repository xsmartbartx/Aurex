"""Tenant-private Markets data: watchlists, alert rules, notifications and saved workspaces."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from core.db import Base, CreatedMixin, IdMixin, TenantMixin


class Watchlist(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "name"),)

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), index=True)
    name: Mapped[str] = mapped_column(String(80))
    shared: Mapped[bool] = mapped_column(Boolean, default=False)  # visible to the whole organization


class WatchlistItem(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (UniqueConstraint("watchlist_id", "instrument_id"),)

    watchlist_id: Mapped[UUID] = mapped_column(ForeignKey("watchlists.id", ondelete="CASCADE"), index=True)
    instrument_id: Mapped[UUID] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(200), default="")


class AlertRule(IdMixin, CreatedMixin, TenantMixin, Base):
    """Watches the value of a series, the trades of insiders (``insider_purchase``, ``insider_sale``), the calendar
    (``event``) or the filings of companies (``filing``).

    A rule about insiders has no series: it watches one company, or every tracked one when ``entity_id`` is empty.
    Its threshold is the least value in USD of the trades in one filing. A rule about the calendar names a topic, such
    as ``us-cpi`` or ``major``; its threshold is the number of minutes before the event. A rule about filings has
    a topic of ``core.filings``, and a company or none like the one about insiders.
    """

    __tablename__ = "alert_rules"
    __table_args__ = (
        CheckConstraint(
            "(series_id IS NULL) = (condition IN ('insider_purchase', 'insider_sale', 'event', 'filing'))",
            name="subject",
        ),
        CheckConstraint("(topic IS NOT NULL) = (condition IN ('event', 'filing'))", name="topic"),
    )

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), index=True)
    series_id: Mapped[UUID | None] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), index=True)
    entity_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("entities.id", ondelete="CASCADE"), index=True, info={"follows_company": True}
    )
    instrument_id: Mapped[UUID | None] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    condition: Mapped[str] = mapped_column(
        String(20)
    )  # above, below, crosses_above, crosses_below, change_pct_above, change_pct_below, insider_*, event, filing
    threshold: Mapped[Decimal] = mapped_column(Numeric(28, 10))
    planned: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())  # trades under a plan count
    topic: Mapped[str | None] = mapped_column(String(60))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")  # of the times it writes
    # Events told about already and their time then: {event id: time}. An event that moves is told again.
    reminded: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default="{}")
    note: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=1440)
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "notifications"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # alert, thesis, document, system
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(300), default="")
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workspace(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "workspaces"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "name"),)

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), index=True)
    name: Mapped[str] = mapped_column(String(80))
    layout: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
