"""Sign-in with a NEXORA account: the link's checks, account linking and creation, and the two-factor step."""

import base64
import hashlib
import hmac
import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.config import get_settings
from core.db import system_session
from interface.api.main import app
from security import mfa
from security.models import User

SECRET = "n" * 48  # a test value; low entropy on purpose, so secret scanners stay quiet
RUN = uuid.uuid4().hex[:8]  # the test database outlives a run: fresh people every time


@pytest.fixture(autouse=True)
def nexora_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "nexora_sso_secret", SECRET)
    monkeypatch.setattr(get_settings(), "public_url", "https://aurex.example.test")


def _b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")


def link(secret: str = SECRET, header: dict | None = None, **claims) -> str:
    now = int(time.time())
    body = {
        "sub": f"user_{uuid.uuid4().hex[:12]}",
        "email": f"nx-{uuid.uuid4().hex[:10]}@example.com",
        "name": "Pat",
        "aud": "aurex",
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + 120,
        **claims,
    }
    head = _b64(header or {"alg": "HS256", "typ": "JWT"})
    payload = _b64(body)
    sig = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{head}.{payload}".encode(), hashlib.sha256).digest())
    return f"{head}.{payload}.{sig.decode().rstrip('=')}"


def follow(token: str) -> tuple[TestClient, str]:
    client = TestClient(app)
    answer = client.get("/api/v1/auth/nexora", params={"token": token}, follow_redirects=False)
    assert answer.status_code == 303, answer.text
    return client, answer.headers["location"]


def test_options_say_whether_nexora_sign_in_is_on(monkeypatch):
    assert TestClient(app).get("/api/v1/auth/options").json() == {"nexora": True}
    monkeypatch.setattr(get_settings(), "nexora_sso_secret", "")
    assert TestClient(app).get("/api/v1/auth/options").json() == {"nexora": False}
    _, where = follow(link())
    assert where == "https://aurex.example.test/login?nexora_error=nexora_off"


def test_a_new_nexora_user_gets_an_account_and_a_session():
    sub, email = f"user_new_{RUN}", f"new.person.{RUN}@example.com"
    client, where = follow(link(sub=sub, email=email.replace("new", "New"), name="New Person"))
    assert where == "https://aurex.example.test/app"
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["email"] == email and me["tenant"]["name"] == "New Person's workspace"
    with system_session() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user.nexora_user_id == sub and not user.is_platform_admin
    # the same NEXORA user comes back to the same account, even with a changed email
    client2, _ = follow(link(sub=sub, email=f"renamed.{RUN}@example.com"))
    assert client2.get("/api/v1/auth/me").json()["user"]["email"] == email


def test_an_existing_account_is_linked_by_email(make_account):
    account = make_account()
    client, where = follow(link(sub=f"user_link_1_{RUN}", email=account.email.upper()))
    assert where.endswith("/app")
    assert client.get("/api/v1/auth/me").json()["user"]["id"] == account.me["user"]["id"]
    # once linked, another NEXORA account with that email is refused
    _, where = follow(link(sub=f"user_link_2_{RUN}", email=account.email))
    assert where.endswith("nexora_error=nexora_other_account")


def test_two_factor_accounts_still_need_their_code(make_account):
    account = make_account()
    setup = account.post("/auth/mfa/setup").json()
    step = int(time.time()) // mfa.PERIOD
    assert account.post("/auth/mfa/enable", {"code": mfa.totp(setup["secret"], step)}).status_code == 200
    client, where = follow(link(email=account.email))
    assert where.startswith("https://aurex.example.test/login#mfa=")
    assert client.get("/api/v1/auth/me").status_code == 401  # no session before the code
    challenge = where.split("#mfa=", 1)[1]
    assert mfa.read_challenge(challenge)[0] == uuid.UUID(account.me["user"]["id"])


def test_bad_links_are_refused_and_each_link_works_once():
    now = int(time.time())
    bad = [
        link(secret="another-secret-with-at-least-32-characters!"),
        link(aud="cspm"),
        link(aud=["aurex"]),
        link(exp=now - 5),
        link(exp=now + 3600),
        link(jti="short"),
        link(email="not-an-email"),
        link(header={"alg": "none"}),
        "garbage",
        "",
    ]
    for token in bad:
        _, where = follow(token)
        assert where.endswith("nexora_error=nexora_link_invalid"), (token, where)
    once = link()
    assert follow(once)[1].endswith("/app")
    assert follow(once)[1].endswith("nexora_error=nexora_link_invalid")


def test_closed_sign_up_refuses_unknown_people_but_admits_platform_admins(monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    _, where = follow(link(email=f"stranger.{RUN}@example.com"))
    assert where.endswith("nexora_error=nexora_no_account")
    monkeypatch.setattr(get_settings(), "platform_admin_emails", [f"boss.{RUN}@example.com"])
    client, where = follow(link(email=f"boss.{RUN}@example.com"))
    assert where.endswith("/app")
    assert client.get("/api/v1/auth/me").json()["user"]["platform_admin"] is True


def test_a_deactivated_account_cannot_sign_in_through_nexora(make_account):
    account = make_account()
    with system_session() as session:
        session.scalar(select(User).where(User.email == account.email)).is_active = False
    _, where = follow(link(email=account.email))
    assert where.endswith("nexora_error=account_deactivated")
