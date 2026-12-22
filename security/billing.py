"""The plan catalog, and organizations as the platform administrator sees them.

In cloud mode plans are bought in NEXORA (security/nexora_plans.py); AUREX takes no payments.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.config import get_settings
from core.errors import Conflict, Forbidden, NotFound, ValidationFailure
from core.types import Scope
from modules.logging import record_audit
from security import nexora_plans
from security.models import ApiKey, Membership, NexoraOrgPlan, Tenant, UsageCounter, User
from security.plans import PLANS, get_plan

SELF_SERVE = ("pro", "business")  # bought in the NEXORA Console; Quant and Enterprise are sold by contract
PRICE_LABELS = {"community": "Free", "pro": "$29 / month", "business": "$99 / month"}  # NEXORA's prices


def _price_label(code: str) -> str:
    if get_settings().billing_enabled:
        return PRICE_LABELS.get(code, "Contact us")
    return "Free" if code == "community" else "Contact us" if code == "enterprise" else ""


def catalog() -> list[dict[str, Any]]:
    """Plans as shown on the pricing page."""
    settings = get_settings()
    out = []
    for plan in PLANS.values():
        out.append(
            {
                "code": plan.code,
                "name": plan.name,
                "audience": plan.audience,
                "highlights": list(plan.highlights),
                "limits": plan.limits,
                "entitlements": sorted(plan.entitlements),
                "price_label": settings.plan_price_labels.get(plan.code, _price_label(plan.code)),
                "self_serve": settings.billing_enabled and plan.code in SELF_SERVE,
            }
        )
    return out


# --- Platform administration (deployment operator) -------------------------------------------------


def list_tenants(session: Session, scope: Scope) -> list[dict[str, Any]]:
    if not scope.platform_admin:
        raise Forbidden("Restricted to the deployment administrator")
    rows = session.scalars(select(Tenant).order_by(Tenant.created_at.desc()).limit(500))
    paid = set(session.scalars(select(NexoraOrgPlan.org_id).where(NexoraOrgPlan.plan != "community")))
    out = []
    for tenant in rows:
        members = session.scalars(select(Membership).where(Membership.tenant_id == tenant.id)).all()
        out.append(
            {
                "id": tenant.id,
                "name": tenant.name,
                "plan": tenant.plan,
                "status": tenant.status,
                "members": len(members),
                "created_at": tenant.created_at,
                "subscription": tenant.nexora_org_id in paid,
            }
        )
    record_audit(
        session,
        action="platform.tenants_viewed",
        tenant_id=scope.tenant_id,
        actor_id=scope.user_id,
        object_type="tenant",
    )
    return out


def tenant_detail(session: Session, scope: Scope, tenant_id: UUID) -> dict[str, Any]:
    """One organization as the platform administrator sees it: read-only, no secrets, and recorded in the audit trail
    of that organization (so its own admins can see the visit)."""
    if not scope.platform_admin:
        raise Forbidden("Restricted to the deployment administrator")
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFound("Organization not found")
    members = session.execute(
        select(User, Membership.role)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == tenant.id)
        .order_by(Membership.created_at)
    ).all()
    keys = session.scalars(select(ApiKey).where(ApiKey.tenant_id == tenant.id).order_by(ApiKey.created_at.desc())).all()
    usage = session.execute(
        select(UsageCounter.metric, func.sum(UsageCounter.count))
        .where(UsageCounter.tenant_id == tenant.id, UsageCounter.day >= datetime.now(UTC).date() - timedelta(days=29))
        .group_by(UsageCounter.metric)
    ).all()
    record_audit(
        session,
        action="platform.tenant_viewed",
        tenant_id=tenant.id,
        actor_id=scope.user_id,
        object_type="tenant",
        object_id=tenant.id,
    )
    return {
        "id": tenant.id,
        "name": tenant.name,
        "slug": tenant.slug,
        "plan": tenant.plan,
        "status": tenant.status,
        "created_at": tenant.created_at,
        "subscription": bool((p := nexora_plans.org_plan(session, tenant.nexora_org_id)) and p.plan != "community"),
        "members": [
            {
                "email": user.email,
                "display_name": user.display_name,
                "role": role,
                "active": user.is_active,
                "mfa": user.totp_enabled_at is not None,
                "last_login_at": user.last_login_at,
            }
            for user, role in members
        ],
        "api_keys": [
            {"name": k.name, "prefix": k.prefix, "last_used_at": k.last_used_at, "revoked": k.revoked_at is not None}
            for k in keys
        ],
        "usage_30d": {metric: int(total or 0) for metric, total in usage},
    }


def set_tenant(session: Session, scope: Scope, tenant_id: UUID, *, plan: str | None, status: str | None) -> None:
    if not scope.platform_admin:
        raise Forbidden("Restricted to the deployment administrator")
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFound("Organization not found")
    if plan is not None and plan != tenant.plan:
        if nexora_plans.org_plan(session, tenant.nexora_org_id) is not None:
            raise Conflict("This organization's plan comes from NEXORA. Change it there.", code="plan_from_nexora")
        tenant.plan = get_plan(plan).code
    if status is not None:
        if status not in ("active", "suspended"):
            raise ValidationFailure("Status is active or suspended")
        if tenant_id == scope.tenant_id and status == "suspended":
            raise ValidationFailure("You cannot suspend your own organization")
        tenant.status = status
    record_audit(
        session,
        action="platform.tenant_updated",
        tenant_id=tenant.id,
        actor_id=scope.user_id,
        object_type="tenant",
        object_id=tenant.id,
        plan=tenant.plan,
        status=tenant.status,
    )
