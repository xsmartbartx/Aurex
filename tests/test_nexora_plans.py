"""Plans bought in NEXORA: signed pushes, the hourly pull, and which workspace an organization pays for."""

import hashlib
import hmac
import json
import time
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.config import Settings, get_settings
from core.db import system_session
from core.errors import Unauthenticated
from interface.api.main import app
from modules.logging.audit import AuditEvent
from pipelines import worker
from security import mfa, nexora_plans
from security.models import NexoraOrgPlan, Tenant, User
from tests.conftest import PASSWORD
from tests.test_nexora_sso import SECRET as SSO_SECRET
from tests.test_nexora_sso import follow

SECRET = "p" * 48  # a test value; low entropy on purpose, so secret scanners stay quiet


@pytest.fixture(autouse=True)
def nexora(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "nexora_sync_secret", SECRET)
    monkeypatch.setattr(settings, "nexora_sso_secret", SSO_SECRET)
    monkeypatch.setattr(settings, "public_url", "https://aurex.example.test")
    monkeypatch.setattr(settings, "outbound_allow_hosts", ["api.onenexora.com"])
    return settings


def new_org() -> str:
    return f"org_{uuid.uuid4().hex}"


def sign(message: str, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def push(org_id: str, plan: str, *, at: int | None = None, secret: str = SECRET, stamp: int | None = None, **extra):
    now = int(time.time())
    body = {
        "clerk_org_id": org_id,
        "product": "aurex",
        "plan_id": plan,
        "as_of": now if at is None else at,
        "current_period_end": now + 86400,
        "complimentary": False,
        **extra,
    }
    raw = json.dumps(body)
    stamp = now if stamp is None else stamp
    headers = {"x-nexora-timestamp": str(stamp), "x-nexora-signature": sign(f"{stamp}.{raw}", secret)}
    return TestClient(app).post("/api/internal/org-plan", content=raw, headers=headers)


def sign_in(email: str, org_id: str, role: str = "admin", **claims) -> TestClient:
    client, where = follow({"email": email, "org": org_id, "role": role, "orgName": "Acme", **claims})
    assert where.endswith("/app"), where
    return client


def plan_of(account) -> str:
    return account.get("/auth/me").json()["tenant"]["plan"]


def linked_org(tenant_id) -> str | None:
    with system_session() as session:
        return session.get(Tenant, tenant_id).nexora_org_id


def test_a_plan_bought_before_the_first_visit_applies_on_sign_in(make_account):
    account, org_id = make_account(plan="community"), new_org()
    assert push(org_id, "business").json() == {"status": "pending"}
    assert plan_of(account) == "community"
    sign_in(account.email, org_id)
    assert plan_of(account) == "business"
    status = account.get("/billing/nexora").json()
    assert status["organization"] == org_id and status["managed"] and status["current_period_end"]


def test_pushes_change_the_linked_workspace_and_old_ones_do_not(make_account):
    account, org_id, now = make_account(plan="community"), new_org(), int(time.time())
    sign_in(account.email, org_id)
    assert push(org_id, "pro", at=now).json() == {"status": "applied"}
    assert push(org_id, "business", at=now - 60).json() == {"status": "stale"}
    assert plan_of(account) == "pro"
    assert push(org_id, "community", at=now + 1).json() == {"status": "applied"}
    assert plan_of(account) == "community"
    with system_session() as session:
        changes = session.scalars(
            select(AuditEvent).where(
                AuditEvent.tenant_id == account.tenant_id, AuditEvent.action == "billing.plan_changed"
            )
        ).all()
    assert len(changes) == 2


def test_only_signed_fresh_and_valid_pushes_are_accepted(nexora):
    org_id, now = new_org(), int(time.time())
    assert push(org_id, "pro", secret="w" * 48).status_code == 401
    # Well past the limit: the server reads its own clock, some time after this test did.
    assert push(org_id, "pro", stamp=now - 900).status_code == 401
    assert push(org_id, "pro", stamp=now + 900).status_code == 401
    bare = TestClient(app).post("/api/internal/org-plan", content="{}")
    assert bare.status_code == 401
    odd = TestClient(app).post(
        "/api/internal/org-plan", content="{}", headers={"x-nexora-timestamp": b"\xb2", "x-nexora-signature": b"\xe9"}
    )
    assert odd.status_code == 401
    for bad in (
        {"product": "cspm"},
        {"plan_id": "platinum"},
        {"plan_id": ["pro"]},
        {"clerk_org_id": "personal_user_1"},
        {"clerk_org_id": f"{org_id}\n"},
        {"as_of": None},
        {"as_of": True},
        {"current_period_end": "soon"},
        {"complimentary": "yes"},
    ):
        assert push(org_id, "pro", **bad).status_code == 422, bad
    with system_session() as session:
        assert session.get(NexoraOrgPlan, org_id) is None
    nexora.nexora_sync_secret = "short"
    assert push(org_id, "pro", secret="short").status_code == 403


def test_a_push_may_be_five_minutes_off_and_no_more(nexora):
    now, body = 1_800_000_000, b"{}"
    for off in (-300, 0, 300):
        nexora_plans.verify_push(str(now + off), sign(f"{now + off}.{{}}"), body, now=now)
    for off in (-301, 301):
        with pytest.raises(Unauthenticated):
            nexora_plans.verify_push(str(now + off), sign(f"{now + off}.{{}}"), body, now=now)


def test_the_pull_heals_missed_pushes_and_ends_what_core_no_longer_lists(make_account, transport):
    kept, ended, manual = make_account(plan="community"), make_account(plan="community"), make_account(plan="quant")
    orgs = {kept: new_org(), ended: new_org(), manual: new_org()}
    for account, org_id in orgs.items():
        sign_in(account.email, org_id)
    push(orgs[ended], "pro", at=int(time.time()) - 10)
    assert plan_of(ended) == "pro"
    seen = {}

    def core(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), headers=dict(request.headers))
        entry = {"org_id": orgs[kept], "product": "aurex", "plan_id": "business", "current_period_end": None}
        return httpx.Response(200, json={"entitlements": [{**entry, "complimentary": True, "limits": {}}]})

    transport(core)
    counts = nexora_plans.sync()
    assert counts["applied"] == 1 and counts["ended"] >= 1
    assert (plan_of(kept), plan_of(ended)) == ("business", "community")
    # NEXORA never named this organization, so the plan its administrator was given here stays.
    assert plan_of(manual) == "quant"
    assert kept.get("/billing/nexora").json()["complimentary"] is True
    assert seen["url"] == "https://api.onenexora.com/v1/internal/entitlements/aurex"
    stamp = seen["headers"]["x-nexora-timestamp"]
    assert seen["headers"]["x-nexora-signature"] == sign(f"{stamp}.GET /v1/internal/entitlements/aurex")


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(503),
        httpx.Response(401),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"entitlements": None}),
    ],
)
def test_an_outage_changes_no_plan(make_account, transport, answer):
    account, org_id = make_account(plan="community"), new_org()
    sign_in(account.email, org_id)
    push(org_id, "pro", at=int(time.time()) - 10)
    transport(lambda request: answer)
    assert nexora_plans.sync() is None
    assert plan_of(account) == "pro"


def test_an_unreadable_entry_does_not_end_the_plan(make_account, transport):
    account, org_id = make_account(plan="community"), new_org()
    sign_in(account.email, org_id)
    push(org_id, "pro", at=int(time.time()) - 10)
    transport(lambda r: httpx.Response(200, json={"entitlements": [{"org_id": org_id, "plan_id": "platinum"}]}))
    nexora_plans.sync()
    assert plan_of(account) == "pro"
    # one that names nobody makes the whole list unusable for ending plans
    transport(lambda r: httpx.Response(200, json={"entitlements": ["junk"]}))
    assert nexora_plans.sync()["ended"] == 0
    assert plan_of(account) == "pro"


def test_a_late_push_older_than_the_pull_does_not_bring_a_plan_back(make_account, transport):
    account, org_id, now = make_account(plan="community"), new_org(), int(time.time())
    sign_in(account.email, org_id)
    push(org_id, "community", at=now - 120)
    transport(lambda r: httpx.Response(200, json={"entitlements": []}))
    nexora_plans.sync()
    assert push(org_id, "pro", at=now - 60).json() == {"status": "stale"}
    assert plan_of(account) == "community"


def test_with_two_factor_sign_in_the_link_waits_for_the_code(make_account):
    account, org_id = make_account(plan="community"), new_org()
    push(org_id, "pro")
    setup = account.post("/auth/mfa/setup").json()
    step = int(time.time()) // mfa.PERIOD
    account.post("/auth/mfa/enable", {"code": mfa.totp(setup["secret"], step)})
    client, where = follow({"email": account.email, "org": org_id, "role": "admin"})
    assert linked_org(account.tenant_id) is None and plan_of(account) == "community"
    body = {"challenge": where.split("#mfa=", 1)[1], "code": mfa.totp(setup["secret"], step + 1)}
    assert client.post("/api/v1/auth/login/mfa", json=body).status_code == 200
    assert linked_org(account.tenant_id) == org_id and plan_of(account) == "pro"


def test_the_worker_pulls_at_start_and_then_on_schedule(monkeypatch, nexora):
    calls = []
    monkeypatch.setattr(nexora_plans, "sync", lambda: calls.append(1))
    monkeypatch.setattr(worker, "_last_plan_sync", None)
    assert worker.sync_plans_if_due() is True and worker.sync_plans_if_due() is False
    monkeypatch.setattr(worker, "_last_plan_sync", time.monotonic() - 3601)
    assert worker.sync_plans_if_due() is True and len(calls) == 2
    nexora.nexora_sync_secret = ""
    monkeypatch.setattr(worker, "_last_plan_sync", None)
    assert worker.sync_plans_if_due() is False


def test_only_an_administrator_links_and_never_a_personal_organization(make_account):
    account = make_account(plan="community")
    client, _ = follow({"sub": "user_m", "email": account.email, "org": new_org(), "role": "viewer"})
    follow({"sub": "user_m", "email": account.email, "org": "personal_user_m", "role": "admin"})
    follow({"sub": "user_m", "email": account.email})
    assert linked_org(account.tenant_id) is None


def test_one_organization_pays_for_one_workspace(make_account):
    first, second, org_id = make_account(plan="community"), make_account(plan="community"), new_org()
    push(org_id, "pro")
    sign_in(first.email, org_id)
    sign_in(second.email, org_id)
    assert (plan_of(first), plan_of(second)) == ("pro", "community")
    assert linked_org(second.tenant_id) is None


def test_a_member_who_owns_nothing_there_does_not_link_the_workspace(make_account):
    owner = make_account(plan="business")
    invited = owner.post("/org/invites", {"email": f"m-{uuid.uuid4().hex[:8]}@example.com", "role": "admin"}).json()
    guest = TestClient(app)
    token = invited["link"].rsplit("/", 1)[1]
    guest.post("/api/v1/auth/invites/accept", json={"token": token, "password": PASSWORD, "display_name": "M"})
    sign_in(guest.get("/api/v1/auth/me").json()["user"]["email"], new_org())
    assert linked_org(owner.tenant_id) is None


def test_the_organization_with_a_plan_replaces_one_without(make_account):
    account, wrong, right, sub = make_account(plan="community"), new_org(), new_org(), f"user_{uuid.uuid4().hex}"
    sign_in(account.email, wrong, sub=sub)
    assert linked_org(account.tenant_id) == wrong
    sign_in(account.email, right, sub=sub)
    assert linked_org(account.tenant_id) == wrong  # neither has a plan: nothing to gain
    push(right, "pro")
    sign_in(account.email, right, sub=sub)
    assert linked_org(account.tenant_id) == right and plan_of(account) == "pro"
    push(wrong, "business")
    sign_in(account.email, wrong, sub=sub)
    assert linked_org(account.tenant_id) == right  # a paid link is never taken over


def test_a_customer_gets_in_while_sign_up_is_closed(monkeypatch, nexora):
    monkeypatch.setattr(nexora, "allow_signup", False)
    org_id, email = new_org(), f"buyer.{uuid.uuid4().hex[:8]}@example.com"
    _, where = follow({"email": email, "org": org_id, "role": "admin"})
    assert where.endswith("nexora_error=nexora_no_account")
    push(org_id, "pro")
    _, where = follow({"email": email, "org": org_id, "role": "viewer"})
    assert where.endswith("nexora_error=nexora_no_account")
    me = sign_in(email, org_id).get("/api/v1/auth/me").json()
    assert me["tenant"]["plan"] == "pro" and me["role"] == "owner"


def test_the_owner_can_unlink(make_account):
    account, org_id = make_account(plan="community"), new_org()
    push(org_id, "pro")
    sign_in(account.email, org_id)
    assert account.delete("/billing/nexora").status_code == 204
    assert plan_of(account) == "community" and linked_org(account.tenant_id) is None
    assert account.delete("/billing/nexora").status_code == 404


def test_the_platform_administrator_cannot_override_a_nexora_plan(make_account):
    admin, account, org_id = make_account(plan="pro"), make_account(plan="community"), new_org()
    with system_session() as session:
        session.get(User, admin.user_id).is_platform_admin = True
    push(org_id, "pro")
    sign_in(account.email, org_id)
    path = f"/admin/tenants/{account.tenant_id}"
    refused = admin.patch(path, {"plan": "enterprise"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "plan_from_nexora"
    assert admin.patch(path, {"status": "suspended"}).status_code == 200
    rows = {t["id"]: t["subscription"] for t in admin.get("/admin/tenants").json()["items"]}
    assert rows[str(account.tenant_id)] is True and rows[str(admin.tenant_id)] is False
    assert admin.get(path).json()["subscription"] is True


def test_the_catalog_sends_buyers_to_nexora(nexora):
    catalog = TestClient(app).get("/api/v1/billing/plans").json()
    plans = {p["code"]: p for p in catalog["items"]}
    assert list(plans) == ["community", "pro", "quant", "business", "enterprise"]
    assert [c for c, p in plans.items() if p["self_serve"]] == ["pro", "business"]
    assert plans["pro"]["price_label"] == "$29 / month" and plans["quant"]["price_label"] == "Contact us"
    assert catalog["console_url"] == "https://console.onenexora.com"
    nexora.nexora_sync_secret = ""
    catalog = TestClient(app).get("/api/v1/billing/plans").json()
    assert catalog["billing_enabled"] is False and not any(p["self_serve"] for p in catalog["items"])


def test_reading_plans_adds_nexora_to_the_allow_list():
    settings = Settings(outbound_allow_hosts=["data.sec.gov"], nexora_sync_secret=SECRET)
    assert settings.outbound_allow_hosts == ["data.sec.gov", "api.onenexora.com"]
    assert "api.onenexora.com" not in Settings(nexora_sync_secret="").outbound_allow_hosts
