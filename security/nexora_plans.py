"""Plans are bought in NEXORA; this module keeps AUREX in step with them.

NEXORA Core owns billing for every NEXORA product (its ADR-0021): checkout, invoices and the payment provider live
there. Two paths tell AUREX which plan a NEXORA organization has, both signed with the shared
``AUREX_NEXORA_SYNC_SECRET``:

* push: Core calls ``POST /api/internal/org-plan`` when a plan changes, with
  ``hex(HMAC-SHA256(secret, "<unix seconds>.<body>"))`` in ``X-Nexora-Signature`` and the time in
  ``X-Nexora-Timestamp``;
* pull: about once an hour the worker reads ``GET /v1/internal/entitlements/aurex``, signed over
  ``"<unix seconds>.GET <path>"``. This heals a missed push. When Core cannot be read, every plan stays as it is.

Plans are stored per NEXORA organization, so one bought before anybody opened AUREX applies as soon as a workspace is
linked. Linking happens when an administrator of the organization signs in with NEXORA (security/nexora_sso.py). A
workspace whose organization Core never named keeps the plan the deployment's administrator gave it.
"""

import hashlib
import hmac
import json
import re
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.config import get_settings
from core.db import system_session
from core.errors import Forbidden, NotFound, ProviderError, Unauthenticated, ValidationFailure
from core.types import Role, Scope, utcnow
from modules.integration import http
from modules.logging import Severity, log, record_audit
from security.models import Membership, NexoraOrgPlan, Tenant, User
from security.plans import PLANS

PULL_PATH = "/v1/internal/entitlements/aurex"
MAX_SKEW = 300  # seconds
FREE = "community"
_ORG_ID = re.compile(r"org_[A-Za-z0-9]{10,64}")


def _mac(message: str) -> str:
    return hmac.new(get_settings().nexora_sync_secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def verify_push(timestamp: str | None, signature: str | None, body: bytes, *, now: float | None = None) -> None:
    if not get_settings().billing_enabled:
        raise Forbidden("Plans from NEXORA are not set up on this deployment", code="nexora_plans_off")
    at = time.time() if now is None else now
    fresh = bool(timestamp) and re.fullmatch(r"[0-9]{1,12}", timestamp) and abs(at - int(timestamp)) <= MAX_SKEW
    expected = _mac(f"{timestamp}.{body.decode('utf-8', 'replace')}")
    if not fresh or not hmac.compare_digest(expected.encode(), (signature or "").encode()):
        log("security", "nexora_plans.push_rejected", Severity.SECURITY)
        raise Unauthenticated("Invalid signature", code="invalid_signature")


def _seconds(value: object) -> bool:
    return type(value) is int and 0 <= value < 10**11


def _valid(org_id: object, plan: object, period_end: object, complimentary: object) -> bool:
    return (
        isinstance(org_id, str)
        and _ORG_ID.fullmatch(org_id) is not None
        and isinstance(plan, str)
        and plan in PLANS
        and (period_end is None or _seconds(period_end))
        and isinstance(complimentary, bool)
    )


def _set_plan(session: Session, tenant: Tenant, plan: str) -> None:
    if tenant.plan == plan:
        return
    previous, tenant.plan = tenant.plan, plan
    record_audit(
        session,
        action="billing.plan_changed",
        tenant_id=tenant.id,
        object_type="tenant",
        object_id=tenant.id,
        previous=previous,
        plan=plan,
        source="nexora",
    )


def _apply(
    session: Session, org_id: str, plan: str, *, as_of: int, period_end: int | None = None, complimentary: bool = False
) -> str:
    """Store the organization's plan and give it to the linked workspace. "applied", "pending" (none is linked yet)
    or "stale" (something newer was applied before)."""
    session.execute(insert(NexoraOrgPlan).values(org_id=org_id, plan=FREE, as_of=0).on_conflict_do_nothing())
    row = session.get(NexoraOrgPlan, org_id, with_for_update=True, populate_existing=True)
    if as_of < row.as_of:
        return "stale"
    row.plan, row.as_of, row.complimentary = plan, as_of, complimentary
    row.current_period_end = datetime.fromtimestamp(period_end, UTC) if period_end else None
    # Locked, so a workspace unlinked or linked elsewhere at this moment is not given this plan.
    tenant = session.scalar(
        select(Tenant).where(Tenant.nexora_org_id == org_id).with_for_update().execution_options(populate_existing=True)
    )
    if tenant is None:
        return "pending"
    _set_plan(session, tenant, plan)
    return "applied"


def receive(session: Session, body: bytes) -> str:
    """Apply one verified push."""
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ValidationFailure("The body is not JSON") from exc
    if not isinstance(data, dict) or data.get("product") != "aurex":
        raise ValidationFailure("Not a plan for AUREX")
    org_id, plan, as_of = data.get("clerk_org_id"), data.get("plan_id"), data.get("as_of")
    end, complimentary = data.get("current_period_end"), data.get("complimentary", False)
    if not _valid(org_id, plan, end, complimentary) or not _seconds(as_of):
        raise ValidationFailure("Not a valid plan")
    return _apply(session, org_id, plan, as_of=as_of, period_end=end, complimentary=complimentary)


def apply_list(session: Session, entitlements: list[Any], *, as_of: int) -> dict[str, int]:
    """Apply Core's full list: an organization that had a plan and is no longer listed goes to Community."""
    counts = {"applied": 0, "pending": 0, "stale": 0, "skipped": 0, "ended": 0}
    listed: set[str] = set()
    unidentified = False
    for entry in entitlements:
        entry = entry if isinstance(entry, dict) else {}
        org_id, plan = entry.get("org_id"), entry.get("plan_id")
        end, complimentary = entry.get("current_period_end"), entry.get("complimentary", False)
        if isinstance(org_id, str):
            listed.add(org_id)  # named by Core, even if this version cannot read its plan: never ended for that
        else:
            unidentified = True
        if not _valid(org_id, plan, end, complimentary):
            counts["skipped"] += 1
            continue
        counts[_apply(session, org_id, plan, as_of=as_of, period_end=end, complimentary=complimentary)] += 1
    if unidentified:  # whoever that entry was about would look absent, so nobody's plan ends over such a list
        return counts
    for org_id in session.scalars(select(NexoraOrgPlan.org_id).where(NexoraOrgPlan.plan != FREE)).all():
        if org_id not in listed and _apply(session, org_id, FREE, as_of=as_of) != "stale":
            counts["ended"] += 1
    # The list also confirms who has no plan, so an older push that arrives late stays ignored.
    session.execute(
        update(NexoraOrgPlan).where(NexoraOrgPlan.plan == FREE, NexoraOrgPlan.as_of < as_of).values(as_of=as_of)
    )
    return counts


def sync() -> dict[str, int] | None:
    """One pull. None when it is off or Core could not be read; nothing changes then."""
    settings = get_settings()
    if not settings.billing_enabled:
        return None
    started = int(time.time())
    headers = {"X-Nexora-Timestamp": str(started), "X-Nexora-Signature": _mac(f"{started}.GET {PULL_PATH}")}
    try:
        body = http.fetch(settings.nexora_api_url.rstrip("/") + PULL_PATH, headers=headers, timeout=10.0, attempts=2)
        entitlements = json.loads(body)["entitlements"]
        if not isinstance(entitlements, list):
            raise ValueError("entitlements is not a list")
    except (ProviderError, ValueError, KeyError, TypeError) as exc:
        log("security", "nexora_plans.pull_failed", Severity.WARN, error=getattr(exc, "code", type(exc).__name__))
        return None
    with system_session() as session:
        counts = apply_list(session, entitlements, as_of=started)
    log("security", "nexora_plans.pulled", **counts)
    return counts


# --- Workspaces and NEXORA organizations -----------------------------------------------------------------------------


def org_plan(session: Session, org_id: str | None) -> NexoraOrgPlan | None:
    return session.get(NexoraOrgPlan, org_id) if org_id else None


def _paid(session: Session, org_id: str | None) -> bool:
    row = org_plan(session, org_id)
    return row is not None and row.plan != FREE


def admin_org(claims: dict[str, Any]) -> str | None:
    """The NEXORA organization a sign-in link speaks for: only for its administrators, never a personal one."""
    org_id = claims.get("org")
    if claims.get("role") != "admin" or not isinstance(org_id, str) or not _ORG_ID.fullmatch(org_id):
        return None
    return org_id


def is_customer(session: Session, claims: dict[str, Any]) -> bool:
    """An administrator of an organization that has a plan: may create an account even while sign-up is closed."""
    return get_settings().billing_enabled and _paid(session, admin_org(claims))


def link_workspace(session: Session, user: User, org_id: str | None) -> None:
    """Link the organization (from ``admin_org``) to a workspace this person owns, unless it already has one.

    An unlinked workspace is preferred, oldest first. Failing that, an organization with a plan takes over a
    workspace linked to one without, so signing in with the wrong organization first does no lasting harm.
    """
    if org_id is None or not get_settings().billing_enabled:
        return
    # The plan first, then the workspaces: the order _apply locks them in.
    row = session.get(NexoraOrgPlan, org_id, with_for_update=True, populate_existing=True)
    if session.scalar(select(Tenant.id).where(Tenant.nexora_org_id == org_id)) is not None:
        return
    owned = session.scalars(
        select(Tenant)
        .join(Membership, Membership.tenant_id == Tenant.id)
        .where(Membership.user_id == user.id, Membership.role == Role.OWNER.value)
        .order_by(Membership.created_at)
        .with_for_update(of=Tenant)
        .execution_options(populate_existing=True)
    ).all()
    tenant = next((t for t in owned if t.nexora_org_id is None), None)
    if tenant is None and _paid(session, org_id):
        tenant = next((t for t in owned if not _paid(session, t.nexora_org_id)), None)
    if tenant is None:
        return
    try:
        with session.begin_nested():
            tenant.nexora_org_id = org_id
    except IntegrityError:  # somebody else linked the organization at the same moment
        session.refresh(tenant)
        return
    record_audit(
        session,
        action="billing.nexora_linked",
        tenant_id=tenant.id,
        actor_id=user.id,
        object_type="tenant",
        object_id=tenant.id,
        organization=org_id,
    )
    if row is not None:
        _set_plan(session, tenant, row.plan)


def unlink_workspace(session: Session, scope: Scope) -> None:
    scope.require_role(Role.OWNER)
    tenant = session.get(Tenant, scope.tenant_id, with_for_update=True, populate_existing=True)
    if tenant is None or tenant.nexora_org_id is None:
        raise NotFound("This organization is not linked to NEXORA")
    org_id, tenant.nexora_org_id = tenant.nexora_org_id, None
    record_audit(
        session,
        action="billing.nexora_unlinked",
        tenant_id=tenant.id,
        actor_id=scope.user_id,
        object_type="tenant",
        object_id=tenant.id,
        organization=org_id,
    )
    if org_plan(session, org_id) is not None:  # the plan came from there
        _set_plan(session, tenant, get_settings().default_plan)


def link_status(session: Session, scope: Scope) -> dict[str, Any]:
    tenant = session.get(Tenant, scope.tenant_id)
    row = org_plan(session, tenant.nexora_org_id)
    ended = row is not None and row.current_period_end is not None and row.current_period_end < utcnow()
    return {
        "organization": tenant.nexora_org_id,
        "managed": row is not None,
        "complimentary": bool(row and row.complimentary),
        "current_period_end": row.current_period_end if row and not ended else None,
    }
