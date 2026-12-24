"""Sign-in with a NEXORA account: the link's checks, account linking and creation, and the two-factor step."""

import base64
import hashlib
import hmac
import json
import re
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.config import get_settings
from core.db import system_session
from interface.api.main import app
from security import mfa, nexora_sso
from security.models import User

SECRET = "n" * 48  # a test value; low entropy on purpose, so secret scanners stay quiet
COOKIE = "aurex_nexora_state"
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


def start() -> tuple[TestClient, str]:
    """A browser that has just started a sign-in, and the state it was given."""
    client = TestClient(app)
    answer = client.get("/api/v1/auth/nexora", follow_redirects=False)
    assert answer.status_code == 303, answer.text
    return client, parse_qs(urlsplit(answer.headers["location"]).query)["state"][0]


def finish(client: TestClient, token: str, state: str) -> str:
    answer = client.get("/api/v1/auth/nexora", params={"token": token, "state": state}, follow_redirects=False)
    assert answer.status_code == 303, answer.text
    # the state counts once: its cookie is cleared in every outcome
    assert any(c.startswith(f'{COOKIE}=""; ') and "Max-Age=0" in c for c in answer.headers.get_list("set-cookie"))
    assert COOKIE not in client.cookies
    return answer.headers["location"]


def follow(claims: dict | None = None, **options) -> tuple[TestClient, str]:
    """The whole way: start here, come back from NEXORA with a link that carries the same state."""
    client, state = start()
    return client, finish(client, link(**options, **{"state": state, **(claims or {})}), state)


def test_options_say_whether_nexora_sign_in_is_on(monkeypatch):
    assert TestClient(app).get("/api/v1/auth/options").json() == {"nexora": True}
    monkeypatch.setattr(get_settings(), "nexora_sso_secret", "")
    assert TestClient(app).get("/api/v1/auth/options").json() == {"nexora": False}
    for params in ({"token": link()}, {"token": link(state="s" * 43), "state": "s" * 43}):
        answer = TestClient(app).get("/api/v1/auth/nexora", params=params, follow_redirects=False)
        assert answer.headers["location"] == "https://aurex.example.test/login?nexora_error=nexora_off"


def test_a_new_nexora_user_gets_an_account_and_a_session():
    sub, email = f"user_new_{RUN}", f"new.person.{RUN}@example.com"
    client, where = follow({"sub": sub, "email": email.replace("new", "New"), "name": "New Person"})
    assert where == "https://aurex.example.test/app"
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["email"] == email and me["tenant"]["name"] == "New Person's workspace"
    with system_session() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user.nexora_user_id == sub and not user.is_platform_admin
    # the same NEXORA user comes back to the same account, even with a changed email
    client2, _ = follow({"sub": sub, "email": f"renamed.{RUN}@example.com"})
    assert client2.get("/api/v1/auth/me").json()["user"]["email"] == email


def test_an_existing_account_is_linked_by_email(make_account):
    account = make_account()
    client, where = follow({"sub": f"user_link_1_{RUN}", "email": account.email.upper()})
    assert where.endswith("/app")
    assert client.get("/api/v1/auth/me").json()["user"]["id"] == account.me["user"]["id"]
    # once linked, another NEXORA account with that email is refused
    _, where = follow({"sub": f"user_link_2_{RUN}", "email": account.email})
    assert where.endswith("nexora_error=nexora_other_account")


def test_two_factor_accounts_still_need_their_code(make_account):
    account = make_account()
    setup = account.post("/auth/mfa/setup").json()
    step = int(time.time()) // mfa.PERIOD
    assert account.post("/auth/mfa/enable", {"code": mfa.totp(setup["secret"], step)}).status_code == 200
    client, where = follow({"email": account.email})
    assert where.startswith("https://aurex.example.test/login#mfa=")
    assert client.get("/api/v1/auth/me").status_code == 401  # no session before the code
    challenge = where.split("#mfa=", 1)[1]
    assert mfa.read_challenge(challenge)[0] == uuid.UUID(account.me["user"]["id"])


def test_bad_links_are_refused_and_each_link_works_once():
    now = int(time.time())
    bad = [
        {"secret": "another-secret-with-at-least-32-characters!"},
        {"claims": {"aud": "cspm"}},
        {"claims": {"aud": ["aurex"]}},
        {"claims": {"exp": now - 5}},
        {"claims": {"exp": now + 3600}},
        {"claims": {"jti": "short"}},
        {"claims": {"email": "not-an-email"}},
        {"header": {"alg": "none"}},
    ]
    for case in bad:
        _, where = follow(**case)
        assert where.endswith("nexora_error=nexora_link_invalid"), (case, where)
    for token in ("garbage", ""):
        client, state = start()
        assert finish(client, token, state).endswith("nexora_error=nexora_link_invalid")
    once = {"jti": str(uuid.uuid4())}
    assert follow(once)[1].endswith("/app")
    assert follow(once)[1].endswith("nexora_error=nexora_link_invalid")


def test_a_link_without_a_state_only_starts_a_sign_in(monkeypatch):
    client = TestClient(app)
    answer = client.get(
        "/api/v1/auth/nexora", params={"token": link(), "next": "https://evil.example.com"}, follow_redirects=False
    )
    assert answer.status_code == 303
    assert re.fullmatch(
        r"https://account\.onenexora\.com/sso/aurex\?state=[A-Za-z0-9_-]{43}", answer.headers["location"]
    )
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=") and "Max-Age=600" in cookie and "Path=/" in cookie
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie
    assert client.get("/api/v1/auth/me").status_code == 401
    monkeypatch.setattr(get_settings(), "cookie_secure", True)
    cookie = TestClient(app).get("/api/v1/auth/nexora", follow_redirects=False).headers["set-cookie"]
    assert cookie.startswith("__Host-aurex_nexora_state=") and "Secure" in cookie and "Domain" not in cookie


def test_a_sign_in_completes_only_in_the_browser_that_started_it():
    def refused(client: TestClient, token: str, state: str) -> None:
        assert finish(client, token, state).endswith("/login?nexora_error=nexora_link_invalid")
        assert client.get("/api/v1/auth/me").status_code == 401

    other = "x" * 43
    client, state = start()
    refused(client, link(state=other), other)  # another browser's state
    refused(client, link(state=state), state)  # the refusal cleared the cookie
    client, state = start()
    refused(client, link(), state)  # a token without the claim
    client, state = start()
    refused(client, link(state=other), state)  # a token for another state
    client, _ = start()
    refused(client, link(state=""), "")
    client, _ = start()
    refused(client, link(state="é" * 20), "é" * 20)
    _, state = start()
    refused(TestClient(app), link(state=state), state)  # no cookie


def test_closed_sign_up_refuses_unknown_people_but_admits_platform_admins(monkeypatch):
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    _, where = follow({"email": f"stranger.{RUN}@example.com"})
    assert where.endswith("nexora_error=nexora_no_account")
    monkeypatch.setattr(get_settings(), "platform_admin_emails", [f"boss.{RUN}@example.com"])
    client, where = follow({"email": f"boss.{RUN}@example.com"})
    assert where.endswith("/app")
    assert client.get("/api/v1/auth/me").json()["user"]["platform_admin"] is True


def test_a_deactivated_account_cannot_sign_in_through_nexora(make_account):
    account = make_account()
    with system_session() as session:
        session.scalar(select(User).where(User.email == account.email)).is_active = False
    _, where = follow({"email": account.email})
    assert where.endswith("nexora_error=account_deactivated")


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("https://a.example/sso/aurex", "https://a.example/sso/aurex?state=s1"),
        ("https://a.example/sso/aurex?tenant=acme&state=old#top", "https://a.example/sso/aurex?tenant=acme&state=s1"),
    ],
)
def test_the_state_goes_into_the_query_of_the_configured_address(monkeypatch, configured, expected):
    monkeypatch.setattr(get_settings(), "nexora_sign_in_url", configured)
    assert nexora_sso.start_url("s1") == expected
