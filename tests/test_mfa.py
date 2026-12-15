"""Two-factor sign-in: TOTP codes, recovery codes, the second sign-in step and the paths that must not skip it."""

import base64
import time
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from core.db import system_session, tenant_session
from interface.api.main import app
from security import mfa
from security.models import MfaRecoveryCode, User
from tests.conftest import HEADERS, PASSWORD

NOW = datetime(2026, 12, 13, 12, 0, 10, tzinfo=UTC)  # 10 s into a 30-second step


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    """Codes depend on the 30-second step; a fixed clock keeps a test from straddling two steps."""
    monkeypatch.setattr(mfa, "utcnow", lambda: NOW)


def _code(secret: str, offset: int = 0) -> str:
    """The code for the step ``offset`` away from now. The server accepts -1, 0 and +1, each once."""
    return mfa.totp(secret, int(NOW.timestamp()) // mfa.PERIOD + offset)


def _turn_on(account) -> tuple[str, list[str]]:
    setup = account.post("/auth/mfa/setup").json()
    assert setup["uri"].startswith("otpauth://totp/AUREX:") and setup["qr"].startswith("data:image/svg+xml")
    enabled = account.post("/auth/mfa/enable", {"code": _code(setup["secret"], -1)})
    assert enabled.status_code == 200, enabled.text
    return setup["secret"], enabled.json()["recovery_codes"]


def _password_step(email: str) -> tuple[TestClient, dict]:
    client = TestClient(app)
    answer = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert answer.status_code == 200
    return client, answer.json()


def test_totp_matches_the_rfc_6238_reference():
    # RFC 6238 appendix B: SHA-1 secret "12345678901234567890", 8 digits.
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert mfa.totp(secret, 59 // 30, digits=8) == "94287082"
    assert mfa.totp(secret, 1111111109 // 30, digits=8) == "07081804"
    assert mfa.totp(secret, 20000000000 // 30, digits=8) == "65353130"


def test_setup_needs_a_valid_code_and_stores_the_secret_encrypted(make_account):
    account = make_account()
    setup = account.post("/auth/mfa/setup").json()
    assert account.post("/auth/mfa/enable", {"code": "000000"}).status_code == 422
    assert account.get("/auth/me").json()["user"]["mfa_enabled"] is False
    with system_session() as session:
        stored = session.get(User, account.user_id).totp_secret_enc
    assert setup["secret"] not in stored  # encrypted at rest

    codes = account.post("/auth/mfa/enable", {"code": _code(setup["secret"], -1)}).json()["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    assert account.get("/auth/me").json()["user"]["mfa_enabled"] is True
    assert account.post("/auth/mfa/setup").status_code == 409  # a second app needs turning off first


def test_sign_in_needs_the_code_after_the_password(make_account):
    account = make_account()
    secret, _ = _turn_on(account)
    client, first = _password_step(account.email)
    assert first["status"] == "mfa_required" and "aurex_session" not in client.cookies
    assert client.get("/api/v1/auth/me").status_code == 401

    wrong = client.post("/api/v1/auth/login/mfa", json={"challenge": first["challenge"], "code": "123456"})
    assert wrong.status_code == 401
    code = _code(secret)
    ok = client.post("/api/v1/auth/login/mfa", json={"challenge": first["challenge"], "code": code})
    assert ok.status_code == 200 and client.get("/api/v1/auth/me").status_code == 200

    # The same code never works twice, even within its 30 seconds.
    again, second = _password_step(account.email)
    replay = again.post("/api/v1/auth/login/mfa", json={"challenge": second["challenge"], "code": code})
    assert replay.status_code == 401


def test_a_recovery_code_works_once(make_account):
    account = make_account()
    _, codes = _turn_on(account)
    client, first = _password_step(account.email)
    used = client.post("/api/v1/auth/login/mfa", json={"challenge": first["challenge"], "code": codes[0].upper()})
    assert used.status_code == 200
    client, second = _password_step(account.email)
    again = client.post("/api/v1/auth/login/mfa", json={"challenge": second["challenge"], "code": codes[0]})
    assert again.status_code == 401


def test_challenges_are_signed_and_expire(make_account):
    account = make_account()
    secret, _ = _turn_on(account)
    client = TestClient(app)
    forged = base64.urlsafe_b64encode(f"{account.user_id}.{int(time.time()) + 300}.00".encode()).decode()
    assert client.post("/api/v1/auth/login/mfa", json={"challenge": forged, "code": _code(secret)}).status_code == 401
    old = mfa.issue_challenge(account.user_id, now=time.time() - 3600)
    assert client.post("/api/v1/auth/login/mfa", json={"challenge": old, "code": _code(secret)}).status_code == 401


def test_turning_off_needs_password_and_code_and_codes_can_be_renewed(make_account):
    account = make_account()
    secret, old_codes = _turn_on(account)
    assert account.post("/auth/mfa/recovery-codes", {"code": _code(secret, -1)}).status_code == 401  # used
    renewed = account.post("/auth/mfa/recovery-codes", {"code": _code(secret)})
    assert renewed.status_code == 200 and set(renewed.json()["recovery_codes"]).isdisjoint(old_codes)

    assert (
        account.post("/auth/mfa/disable", {"password": "Wrong-password-1", "code": _code(secret, 1)}).status_code == 401
    )
    off = account.post("/auth/mfa/disable", {"password": PASSWORD, "code": renewed.json()["recovery_codes"][0]})
    assert off.status_code == 200 and account.get("/auth/me").json()["user"]["mfa_enabled"] is False
    with system_session() as session:
        user = session.get(User, account.user_id)
        assert user.totp_secret_enc is None
        assert not session.scalars(select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id)).all()
    client, answer = _password_step(account.email)
    assert answer == {"status": "ok"}


def test_an_invitation_does_not_skip_the_code(make_account):
    owner, member = make_account(plan="business"), make_account()
    _turn_on(member)
    link = owner.post("/org/invites", {"email": member.email, "role": "analyst"}).json()["link"]
    guest = TestClient(app)
    accepted = guest.post(
        "/api/v1/auth/invites/accept", json={"token": link.rsplit("/", 1)[1], "password": PASSWORD}, headers=HEADERS
    )
    assert accepted.status_code == 200 and accepted.json() == {"status": "sign_in_required"}
    assert guest.get("/api/v1/auth/me").status_code == 401


def test_the_administrator_can_reset_two_factor(make_account):
    admin, member = make_account(), make_account()
    with system_session() as session:
        session.get(User, admin.user_id).is_platform_admin = True
    _turn_on(member)
    assert member.post("/auth/admin/mfa-reset", {"email": admin.email}).status_code == 403
    assert admin.post("/auth/admin/mfa-reset", {"email": member.email}).status_code == 200
    _, answer = _password_step(member.email)
    assert answer == {"status": "ok"}
    with system_session() as session:
        actions = session.scalars(
            text("SELECT action FROM audit_events WHERE object_id = :u"), {"u": str(member.user_id)}
        )
        assert "platform.mfa_reset" in set(actions)


def test_recovery_codes_are_invisible_to_tenant_sessions(make_account):
    account = make_account()
    _turn_on(account)
    with tenant_session(account.tenant_id) as session:
        assert session.scalars(select(MfaRecoveryCode)).all() == []
