"""Organization administration, invitations, audit trail, model policy, platform admin."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.config import get_settings
from core.db import system_session
from interface.api.main import app
from tests.conftest import HEADERS, PASSWORD


def test_invitation_flow_roles_and_limits(make_account):
    owner = make_account(plan="business")
    response = owner.post("/org/invites", {"email": "new.analyst@example.com", "role": "analyst"})
    assert response.status_code == 201
    link = response.json()["link"]  # no SMTP in tests, so the administrator receives the link
    assert response.json()["emailed"] is False and "/invite/" in link
    token = link.rsplit("/", 1)[1]

    guest = TestClient(app)
    accepted = guest.post(
        "/api/v1/auth/invites/accept", json={"token": token, "password": PASSWORD, "display_name": "New Analyst"}
    )
    assert accepted.status_code == 200
    me = guest.get("/api/v1/auth/me").json()
    assert me["tenant"]["id"] == str(owner.tenant_id) and me["role"] == "analyst"
    assert guest.post("/api/v1/auth/invites/accept", json={"token": token, "password": PASSWORD}).status_code == 404

    members = owner.get("/org/members").json()["items"]
    analyst = next(m for m in members if m["email"] == "new.analyst@example.com")
    # An analyst cannot administer the organization.
    assert guest.post("/api/v1/org/invites", json={"email": "x@example.com"}, headers=HEADERS).status_code == 403
    assert guest.get("/api/v1/org/audit").status_code == 403
    assert owner.patch(f"/org/members/{analyst['user_id']}", {"role": "admin"}).status_code == 200
    assert owner.delete(f"/org/members/{owner.user_id}").status_code == 409  # the last owner stays
    assert owner.delete(f"/org/members/{analyst['user_id']}").status_code == 204
    assert guest.get("/api/v1/auth/me").status_code == 401  # the removed member's session ends

    pro = make_account(plan="pro")
    assert pro.post("/org/invites", {"email": "a@example.com"}).status_code == 403  # plan without members


def test_audit_trail_viewer(make_account):
    owner = make_account(plan="business")
    owner.post("/markets/watchlists", {"name": "Audited"})
    items = owner.get("/org/audit", params={"action": "watchlist."}).json()["items"]
    assert items and items[0]["action"].startswith("watchlist.") and items[0]["actor"] == owner.email
    assert make_account(plan="pro").get("/org/audit").status_code == 403


def test_model_policy_is_owner_controlled(make_account):
    owner = make_account(plan="business")
    assert owner.get("/org").json()["model_policy"]["external_models"] == "allow"
    assert owner.patch("/org", {"external_models": "deny"}).status_code == 200
    from security import auth

    with system_session() as session:
        assert auth.external_models_allowed(session, owner.tenant_id) is False


def test_platform_administration_is_restricted(make_account):
    tenant = make_account(plan="pro")
    assert tenant.get("/admin/tenants").status_code == 403
    with system_session() as session:
        from security.models import User

        session.get(User, tenant.user_id).is_platform_admin = True
    listing = tenant.get("/admin/tenants").json()["items"]
    other = next(t for t in listing if t["id"] != str(tenant.tenant_id))
    assert tenant.patch(f"/admin/tenants/{other['id']}", {"plan": "business"}).status_code == 200
    assert tenant.patch(f"/admin/tenants/{tenant.tenant_id}", {"status": "suspended"}).status_code == 422


def test_configured_admin_email_decides_platform_rights(make_account, monkeypatch):
    """With admin emails configured, being first gives no rights and the listed email always gets them."""
    from fastapi.testclient import TestClient

    from interface.api.main import app

    monkeypatch.setattr(get_settings(), "platform_admin_emails", ["Chief.Admin@Example.com"])
    stranger = make_account()
    assert stranger.me["user"]["platform_admin"] is False
    admin = TestClient(app)
    response = admin.post(
        "/api/v1/auth/signup",
        json={"email": "chief.admin@example.com", "password": PASSWORD, "organization": f"Ops {uuid.uuid4().hex[:6]}"},
    )
    assert response.status_code == 201
    assert admin.get("/api/v1/auth/me").json()["user"]["platform_admin"] is True

    from pipelines.bootstrap import sync_platform_admins
    from security.models import User

    # The configured list is the complete list: the listed account gains the rights, every other one loses them.
    monkeypatch.setattr(get_settings(), "platform_admin_emails", [stranger.email])
    with system_session() as session:
        changed = sync_platform_admins(session)
        assert changed["promoted"] == 1 and changed["demoted"] >= 1
        assert session.get(User, stranger.user_id).is_platform_admin is True
        admins = session.scalars(select(User.email).where(User.is_platform_admin.is_(True))).all()
        assert admins == [stranger.email]
    assert admin.get("/api/v1/auth/me").json()["user"]["platform_admin"] is False

    # Without a list nothing changes, so a local deployment keeps its first-account administrator.
    monkeypatch.setattr(get_settings(), "platform_admin_emails", [])
    with system_session() as session:
        assert sync_platform_admins(session) == {"promoted": 0, "demoted": 0}
        assert session.get(User, stranger.user_id).is_platform_admin is True


@pytest.mark.parametrize(
    ("environment", "allow_signup", "admins", "email", "first_user", "expected"),
    [
        # Outside production the first account founds the deployment, even with sign-up closed.
        ("development", False, [], "a@example.com", True, (True, True)),
        ("development", False, [], "a@example.com", False, (False, False)),
        ("development", True, [], "a@example.com", False, (True, False)),
        # In production being first gives nothing: closed stays closed and nobody becomes administrator.
        ("production", False, [], "a@example.com", True, (False, False)),
        ("production", True, [], "a@example.com", True, (True, False)),
        # A configured admin email may always sign up and administers; anyone else follows allow_signup.
        ("production", False, ["Ops@Example.com"], "ops@example.com", True, (True, True)),
        ("production", False, ["ops@example.com"], "a@example.com", True, (False, False)),
        ("production", True, ["ops@example.com"], "a@example.com", True, (True, False)),
    ],
)
def test_who_may_sign_up_and_who_administers(environment, allow_signup, admins, email, first_user, expected):
    from core.config import Settings
    from security.auth import sign_up_rights

    settings = Settings(environment=environment, allow_signup=allow_signup, platform_admin_emails=admins)
    assert sign_up_rights(settings, email, first_user=first_user) == expected


def test_client_ip_header_is_used_only_when_configured(monkeypatch):
    from starlette.requests import Request

    from interface.api.deps import client_ip

    request = Request({"type": "http", "headers": [(b"cf-connecting-ip", b"203.0.113.9")], "client": ("10.0.0.1", 1)})
    assert client_ip(request) == "10.0.0.1"
    monkeypatch.setattr(get_settings(), "client_ip_header", "CF-Connecting-IP")
    assert client_ip(request) == "203.0.113.9"


def _make_platform_admin(account) -> None:
    from security.models import User

    with system_session() as session:
        session.get(User, account.user_id).is_platform_admin = True


def test_platform_admin_views_one_tenant_read_only_and_audited(make_account):
    from modules.logging.audit import AuditEvent

    admin, other = make_account(plan="pro"), make_account(plan="business")
    assert admin.get(f"/admin/tenants/{other.tenant_id}").status_code == 403
    _make_platform_admin(admin)
    assert admin.get("/admin/tenants").status_code == 200
    detail = admin.get(f"/admin/tenants/{other.tenant_id}").json()
    assert detail["plan"] == "business" and [m["email"] for m in detail["members"]] == [other.email]
    assert detail["members"][0]["role"] == "owner" and "password_hash" not in detail["members"][0]
    assert admin.get(f"/admin/tenants/{uuid.uuid4()}").status_code == 404
    with system_session() as session:
        actions = session.execute(
            select(AuditEvent.action, AuditEvent.tenant_id).where(AuditEvent.actor_id == admin.user_id)
        ).all()
    assert ("platform.tenants_viewed", admin.tenant_id) in actions
    assert ("platform.tenant_viewed", other.tenant_id) in actions  # shows in the visited organization's own trail


def test_owner_pin_limits_platform_rights_to_the_pinned_account(make_account, monkeypatch):
    owner, second = make_account(plan="pro"), make_account(plan="pro")
    _make_platform_admin(owner)
    _make_platform_admin(second)
    monkeypatch.setattr(get_settings(), "owner_user_ids", [str(owner.user_id).upper()])
    assert owner.get("/admin/tenants").status_code == 200
    assert second.get("/admin/tenants").status_code == 403
    assert second.get(f"/admin/tenants/{owner.tenant_id}").status_code == 403
    assert second.get("/auth/me").json()["user"]["platform_admin"] is False
    assert owner.get("/auth/me").json()["user"]["platform_admin"] is True
