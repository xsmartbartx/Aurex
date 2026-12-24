"""Sign-in with a NEXORA account.

The NEXORA account app (account.onenexora.com/sso/aurex) sends a signed-in NEXORA user here with a two-minute,
one-time HS256 token: their NEXORA user id, verified email, name and active organization, for audience "aurex". This
module checks it and links the NEXORA account to the AUREX account with that email. Without one it creates the account,
when sign-up is open, the email is a platform administrator's or the organization has an AUREX plan. It links the
organization to a workspace of its administrator (security/nexora_plans.py), and then signs in exactly as a password
would: an account with two-factor sign-in still has to enter its code. Password sign-in stays as the break-glass way in.

A sign-in completes only in the browser that started it: starting puts a random state in a short-lived cookie and
sends it to the account app, which signs it into the token (claim "state") and returns it in the address. Both must
match the cookie.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from core.config import get_settings
from core.errors import Forbidden, Unauthenticated
from core.types import Role
from modules.logging import record_audit
from security import auth, nexora_plans
from security.models import Membership, NexoraSignInToken, Tenant, User

AUDIENCE = "aurex"
MAX_LIFETIME = 600  # seconds; the account app issues two-minute links
STATE_TTL = 600  # seconds to come back from the account app
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def enabled() -> bool:
    return len(get_settings().nexora_sso_secret) >= 32


def state_cookie() -> str:
    """The __Host- prefix (HTTPS only) makes the browser accept the cookie from this exact host alone."""
    return "__Host-aurex_nexora_state" if get_settings().cookie_secure else "aurex_nexora_state"


def new_state() -> str:
    return secrets.token_urlsafe(32)


def start_url(state: str) -> str:
    """The account app's page for AUREX, from this deployment's configuration."""
    parts = urlsplit(get_settings().nexora_sign_in_url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "state"]
    return urlunsplit(parts._replace(query=urlencode([*query, ("state", state)]), fragment=""))


def _same(value: object, state: str) -> bool:
    return isinstance(value, str) and state != "" and hmac.compare_digest(value.encode(), state.encode())


def _b64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _invalid() -> Unauthenticated:
    return Unauthenticated("This NEXORA sign-in link is not valid. Try again.", code="nexora_link_invalid")


def verify(token: str, *, now: float | None = None) -> dict[str, Any]:
    """The claims of a valid link, or Unauthenticated. Checks signature, audience, lifetime and the claims' shape."""
    invalid = _invalid()
    secret = get_settings().nexora_sso_secret
    if len(secret) < 32:
        raise Forbidden("NEXORA sign-in is not set up on this deployment", code="nexora_off")
    try:
        head, body, signature = token.split(".")
        if json.loads(_b64(head)).get("alg") != "HS256":
            raise invalid
        expected = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64(signature)):
            raise invalid
        claims = json.loads(_b64(body))
    except (ValueError, TypeError, AttributeError) as exc:
        raise invalid from exc
    if not isinstance(claims, dict):
        raise invalid
    at = now if now is not None else time.time()
    exp = claims.get("exp")
    if not isinstance(exp, int) or exp <= at:
        raise Unauthenticated("This NEXORA sign-in link expired. Try again.", code="nexora_link_invalid")
    if exp - at > MAX_LIFETIME or claims.get("aud") != AUDIENCE:
        raise invalid
    sub, email, jti = claims.get("sub"), claims.get("email"), claims.get("jti")
    if not (isinstance(sub, str) and 0 < len(sub) <= 64) or not (isinstance(jti, str) and 8 <= len(jti) <= 100):
        raise invalid
    if not (isinstance(email, str) and len(email) <= 254 and _EMAIL.match(email)):
        raise invalid
    return claims


def _use_once(session: Session, claims: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    session.execute(delete(NexoraSignInToken).where(NexoraSignInToken.expires_at < now))
    fresh = session.execute(
        insert(NexoraSignInToken)
        .values(jti=claims["jti"], expires_at=datetime.fromtimestamp(claims["exp"], UTC))
        .on_conflict_do_nothing()
        .returning(NexoraSignInToken.jti)
    ).first()
    if fresh is None:
        raise Unauthenticated("This NEXORA sign-in link was already used. Try again.", code="nexora_link_invalid")


def _account(session: Session, claims: dict[str, Any]) -> User:
    """The AUREX account for this NEXORA user: linked before, or with the same email, or new."""
    nexora_id, email = claims["sub"], claims["email"].strip().lower()
    user = session.scalar(select(User).where(User.nexora_user_id == nexora_id))
    if user is None:
        user = session.scalar(select(User).where(User.email == email))
        if user is not None:
            if user.nexora_user_id is not None:  # linked to a different NEXORA account
                raise Forbidden(
                    "This AUREX account is linked to another NEXORA account. Sign in with your password.",
                    code="nexora_other_account",
                )
            user.nexora_user_id = nexora_id
            record_audit(session, action="auth.nexora_linked", actor_id=user.id, object_type="user", object_id=user.id)
    if user is not None:
        if not user.is_active:
            raise Unauthenticated("This account is deactivated", code="account_deactivated")
        return user
    allowed, admin = auth.sign_up_rights(get_settings(), email, first_user=False)
    if not allowed and not nexora_plans.is_customer(session, claims):
        raise Forbidden(
            "There is no AUREX account for this NEXORA account, and sign-up is closed", code="nexora_no_account"
        )
    name = str(claims.get("name") or "").strip()[:120] or email.split("@")[0]
    user = User(
        email=email,
        # No password yet: "Forgot password?" sets one for the break-glass way in.
        password_hash=auth._hasher.hash(secrets.token_urlsafe(32)),
        display_name=name,
        is_platform_admin=admin,
        nexora_user_id=nexora_id,
    )
    workspace = f"{name}'s workspace"[:120]
    tenant = Tenant(name=workspace, slug=auth._slugify(workspace, session), plan=get_settings().default_plan)
    session.add_all([user, tenant])
    session.flush()
    session.add(Membership(user_id=user.id, tenant_id=tenant.id, role=Role.OWNER.value))
    record_audit(
        session,
        action="auth.sign_up",
        tenant_id=tenant.id,
        actor_id=user.id,
        object_type="user",
        object_id=user.id,
        method="nexora",
    )
    return user


def sign_in(session: Session, token: str, *, state: str, started: str) -> auth.SignInResult:
    """A session token, or for an account with two-factor sign-in, the challenge its code completes.

    ``state`` came back in the address, ``started`` is what this browser's cookie holds.
    """
    from security import mfa  # late import, as in security.auth

    claims = verify(token)
    if not _same(state, started) or not _same(claims.get("state"), started):
        raise _invalid()
    _use_once(session, claims)
    user = _account(session, claims)
    org_id = nexora_plans.admin_org(claims)
    if mfa.enabled(user):  # the organization is linked once the code is right
        return auth.SignInResult(challenge=mfa.issue_challenge(user.id, org_id=org_id))
    nexora_plans.link_workspace(session, user, org_id)
    return auth.SignInResult(token=auth.complete_sign_in(session, user))
