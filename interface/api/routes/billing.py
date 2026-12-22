"""Plans. They are bought in NEXORA, whose signed plan updates are the only unauthenticated write."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request

from core.config import get_settings
from core.db import system_session
from core.errors import ValidationFailure
from interface.api.deps import AdminDep, ScopeDep, client_ip
from modules.validation import Strict
from security import billing, nexora_plans
from security.controls import rate_limiter

router = APIRouter(tags=["billing"])
internal = APIRouter(tags=["billing"])  # outside /api/v1: called by NEXORA Core, not by clients


class TenantUpdate(Strict):
    plan: Literal["community", "pro", "quant", "business", "enterprise"] | None = None
    status: Literal["active", "suspended"] | None = None


@router.get("/billing/plans")
def plans() -> dict:
    """Public: the plan catalog shown on the pricing page."""
    settings = get_settings()
    return {
        "items": billing.catalog(),
        "billing_enabled": settings.billing_enabled,
        "deployment_mode": settings.deployment_mode,
        "sales_contact": settings.sales_contact,
        "support_contact": settings.support_contact,
        "operator": settings.operator_name,
        "signup_open": settings.allow_signup,
        "console_url": settings.nexora_console_url.rstrip("/"),
        "nexora_sign_in_url": settings.nexora_sign_in_url if settings.nexora_sso_secret else "",
    }


@router.get("/billing/nexora")
def nexora_link(scope: ScopeDep) -> dict:
    """The NEXORA organization this workspace is linked to, and what NEXORA says about its plan."""
    with system_session() as session:
        return nexora_plans.link_status(session, scope)


@router.delete("/billing/nexora", status_code=204)
def unlink_nexora(scope: ScopeDep) -> None:
    with system_session() as session:
        nexora_plans.unlink_workspace(session, scope)


@internal.post("/api/internal/org-plan", include_in_schema=False)
async def org_plan(request: Request) -> dict:
    """NEXORA Core says which plan an organization has. Unauthenticated, but signed."""
    rate_limiter.check(f"org-plan:{client_ip(request)}", 600)
    body = await request.body()
    if len(body) > 10_000:
        raise ValidationFailure("The body is too large")
    nexora_plans.verify_push(request.headers.get("x-nexora-timestamp"), request.headers.get("x-nexora-signature"), body)
    with system_session() as session:
        return {"status": nexora_plans.receive(session, body)}


@router.get("/admin/tenants")
def tenants(scope: AdminDep) -> dict:
    with system_session() as session:
        return {"items": billing.list_tenants(session, scope)}


@router.get("/admin/tenants/{tenant_id}")
def tenant(tenant_id: UUID, scope: AdminDep) -> dict:
    with system_session() as session:
        return billing.tenant_detail(session, scope, tenant_id)


@router.patch("/admin/tenants/{tenant_id}")
def update_tenant(tenant_id: UUID, body: TenantUpdate, scope: AdminDep) -> dict:
    with system_session() as session:
        billing.set_tenant(session, scope, tenant_id, plan=body.plan, status=body.status)
    return {"status": "ok"}
