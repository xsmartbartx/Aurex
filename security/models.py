"""Access model: tenants, users, roles, sessions, API keys, invitations and usage counters.

Sign-in, key resolution and invitations run in system sessions, before a tenant is known.
"""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from core.db import Base, CreatedMixin, IdMixin, TenantMixin


class Tenant(IdMixin, CreatedMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    plan: Mapped[str] = mapped_column(String(30), default="community")
    status: Mapped[str] = mapped_column(String(20), default="active")
    # The NEXORA organization that pays for this workspace (security/nexora_plans.py).
    nexora_org_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    # Which data classes may be sent to external model providers (section 4.7, rule 6).
    model_policy: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class User(IdMixin, CreatedMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(120), default="")
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Two-factor sign-in (security/mfa.py). The TOTP secret is stored encrypted with a key derived from
    # AUREX_SECRET_KEY; it is set when setup starts and counts only once totp_enabled_at is set.
    totp_secret_enc: Mapped[str | None] = mapped_column(String(500))
    totp_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The last accepted 30-second step, so one code cannot be used twice.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # The NEXORA account this one is linked to, set by the first NEXORA sign-in (security/nexora_sso.py).
    nexora_user_id: Mapped[str | None] = mapped_column(String(64), unique=True)


class Membership(CreatedMixin, Base):
    __tablename__ = "memberships"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default="analyst")


class UserSession(IdMixin, CreatedMixin, Base):
    __tablename__ = "user_sessions"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiKey(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "api_keys"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(20))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Invite(IdMixin, CreatedMixin, TenantMixin, Base):
    __tablename__ = "invites"

    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(20), default="analyst")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UsageCounter(TenantMixin, Base):
    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("tenant_id", "metric", "day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    metric: Mapped[str] = mapped_column(String(60))
    day: Mapped[date] = mapped_column(Date)
    count: Mapped[int] = mapped_column(Integer, default=0)


class PasswordReset(IdMixin, CreatedMixin, Base):
    """A single-use, time-limited link to set a new password. Only a hash of the link's token is stored.

    Not tenant data: accounts span organizations, so the table has no tenant and the application role cannot read
    it at all (row-level security without a policy); only the system session issues and redeems links.
    """

    __tablename__ = "password_resets"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # The platform administrator who issued the link; empty when the account holder asked for it.
    requested_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MfaRecoveryCode(IdMixin, CreatedMixin, Base):
    """One-time codes that stand in for the authenticator app. Only hashes are stored; like password resets the
    table has no tenant and the application role cannot read it (row-level security without a policy)."""

    __tablename__ = "mfa_recovery_codes"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NexoraOrgPlan(Base):
    """The plan NEXORA gave an organization, kept whether or not a workspace here is linked to it yet."""

    __tablename__ = "nexora_org_plans"

    org_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    plan: Mapped[str] = mapped_column(String(30))
    # When NEXORA read this state (unix seconds): an older message never replaces a newer one.
    as_of: Mapped[int] = mapped_column(BigInteger)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    complimentary: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class NexoraSignInToken(Base):
    """A NEXORA sign-in link that was used, kept until it expires, so each link works exactly once."""

    __tablename__ = "nexora_sign_in_tokens"

    jti: Mapped[str] = mapped_column(String(100), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
