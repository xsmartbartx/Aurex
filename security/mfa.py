"""Two-factor sign-in: time-based one-time passwords (RFC 6238) from an authenticator app, and recovery codes.

The TOTP secret is stored encrypted with a key derived from AUREX_SECRET_KEY, so a database copy alone does not
reveal it (rotating the secret key turns two-factor off in effect: affected people use a recovery code or ask the
administrator to reset it). A code is accepted for the current 30-second step and one step either side, and never
twice. After the password, sign-in returns a short-lived signed challenge; the code completes it.
"""

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from datetime import datetime
from urllib.parse import quote
from uuid import UUID

import segno
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.config import get_settings
from core.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailure
from core.types import Scope, utcnow
from modules.logging import record_audit
from security.auth import _hasher
from security.models import MfaRecoveryCode, User

ISSUER = "AUREX"
DIGITS = 6
PERIOD = 30
RECOVERY_CODES = 10
CHALLENGE_TTL = 300  # seconds between the password and the code


def _derived_key(purpose: str) -> bytes:
    return hashlib.sha256(f"aurex:{purpose}:{get_settings().secret_key}".encode()).digest()


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_derived_key("totp-secret")))


def totp(secret: str, step: int, digits: int = DIGITS) -> str:
    """The code for a 30-second step (RFC 6238 with HMAC-SHA1, as authenticator apps expect)."""
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**digits
    return f"{value:0{digits}d}"


def _step(at: datetime | None = None) -> int:
    return int((at or utcnow()).timestamp()) // PERIOD


def enabled(user: User) -> bool:
    return user.totp_enabled_at is not None


def _secret(user: User) -> str:
    try:
        return _fernet().decrypt(user.totp_secret_enc.encode()).decode()
    except (InvalidToken, AttributeError) as exc:
        raise ValidationFailure(
            "Two-factor sign-in cannot be checked for this account. Use a recovery code or ask the administrator."
        ) from exc


def _verify_code(user: User, code: str) -> bool:
    code = re.sub(r"\s", "", code)
    if not re.fullmatch(r"\d{6}", code):
        return False
    secret, now = _secret(user), _step()
    for step in (now - 1, now, now + 1):
        if user.totp_last_step is not None and step <= user.totp_last_step:
            continue  # this step's code was used already
        if hmac.compare_digest(totp(secret, step), code):
            user.totp_last_step = step
            return True
    return False


def _recovery_hash(code: str) -> str:
    normalized = re.sub(r"[\s-]", "", code).lower()
    return hashlib.sha256(f"aurex-recovery:{normalized}".encode()).hexdigest()


def _use_recovery_code(session: Session, user: User, code: str) -> bool:
    row = session.scalar(
        select(MfaRecoveryCode)
        .where(
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.code_hash == _recovery_hash(code),
            MfaRecoveryCode.used_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        return False
    row.used_at = utcnow()
    return True


def _new_recovery_codes(session: Session, user: User) -> list[str]:
    session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    codes = []
    for _ in range(RECOVERY_CODES):
        raw = secrets.token_hex(5)
        codes.append(f"{raw[:5]}-{raw[5:]}")
        session.add(MfaRecoveryCode(user_id=user.id, code_hash=_recovery_hash(raw)))
    return codes


def _check_password(user: User, password: str) -> None:
    try:
        _hasher.verify(user.password_hash, password)
    except (Argon2Error, InvalidHashError) as exc:
        raise Unauthenticated("The password is incorrect") from exc


def status(user: User) -> dict:
    return {"enabled": enabled(user), "since": user.totp_enabled_at}


def start_setup(session: Session, scope: Scope) -> dict:
    """A new secret to scan into an authenticator app. Two-factor counts only after ``enable`` confirms a code."""
    user = session.get(User, scope.user_id)
    if enabled(user):
        raise Conflict("Two-factor sign-in is already on. Turn it off first to set up a new app.")
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    user.totp_secret_enc = _fernet().encrypt(secret.encode()).decode()
    user.totp_last_step = None
    label = f"{quote(ISSUER)}:{quote(user.email)}"  # Key URI format: the parts are encoded, the colon is not
    uri = f"otpauth://totp/{label}?secret={secret}&issuer={ISSUER}&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"
    qr = segno.make(uri, error="m").svg_data_uri(scale=5, border=2, dark="#0b0f14", light="#ffffff")
    return {"secret": secret, "uri": uri, "qr": qr}


def enable(session: Session, scope: Scope, *, code: str) -> list[str]:
    """Turn two-factor on with a code from the app. Returns the recovery codes, shown once."""
    user = session.get(User, scope.user_id)
    if enabled(user):
        raise Conflict("Two-factor sign-in is already on")
    if not user.totp_secret_enc:
        raise ValidationFailure("Start the setup first")
    if not _verify_code(user, code):
        raise ValidationFailure("That code is not right. Check the time on your phone and try the newest code.")
    user.totp_enabled_at = utcnow()
    codes = _new_recovery_codes(session, user)
    record_audit(session, action="auth.mfa_enabled", tenant_id=scope.tenant_id, actor_id=user.id)
    return codes


def disable(session: Session, scope: Scope, *, password: str, code: str) -> None:
    user = session.get(User, scope.user_id)
    if not enabled(user):
        raise Conflict("Two-factor sign-in is not on")
    _check_password(user, password)
    if not (_verify_code(user, code) or _use_recovery_code(session, user, code)):
        raise Unauthenticated("That code is not right")
    _clear(session, user)
    record_audit(session, action="auth.mfa_disabled", tenant_id=scope.tenant_id, actor_id=user.id)


def regenerate_recovery_codes(session: Session, scope: Scope, *, code: str) -> list[str]:
    """New recovery codes; the old ones stop working. Needs a code from the app."""
    user = session.get(User, scope.user_id)
    if not enabled(user):
        raise Conflict("Two-factor sign-in is not on")
    if not _verify_code(user, code):
        raise Unauthenticated("That code is not right")
    codes = _new_recovery_codes(session, user)
    record_audit(session, action="auth.mfa_recovery_codes_renewed", tenant_id=scope.tenant_id, actor_id=user.id)
    return codes


def _clear(session: Session, user: User) -> None:
    user.totp_secret_enc = user.totp_enabled_at = user.totp_last_step = None
    session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))


def admin_reset(session: Session, scope: Scope, *, email: str) -> None:
    """The deployment administrator turns two-factor off for someone who lost both the app and the codes."""
    if not scope.platform_admin:
        raise Forbidden("Restricted to the deployment administrator")
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise NotFound("No account uses this email")
    if not enabled(user):
        raise Conflict("Two-factor sign-in is not on for this account")
    _clear(session, user)
    record_audit(session, action="platform.mfa_reset", actor_id=scope.user_id, object_type="user", object_id=user.id)


# --- The second sign-in step -------------------------------------------------------------------------------------


def issue_challenge(user_id: UUID, *, org_id: str | None = None, now: float | None = None) -> str:
    """A signed, short-lived proof that the first step was right. It carries no secret and expires in five minutes.

    ``org_id`` is the NEXORA organization to link once the code is right too."""
    payload = f"{user_id}.{org_id or ''}.{int(now or time.time()) + CHALLENGE_TTL}"
    signature = hmac.new(_derived_key("mfa-challenge"), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}.{signature}".encode()).decode()


def read_challenge(challenge: str) -> tuple[UUID, str | None]:
    expired = Unauthenticated("The sign-in step expired. Enter your password again.")
    try:
        user_id, org_id, expires, signature = base64.urlsafe_b64decode(challenge.encode()).decode().split(".")
        expected = hmac.new(_derived_key("mfa-challenge"), f"{user_id}.{org_id}.{expires}".encode(), hashlib.sha256)
        if not hmac.compare_digest(expected.hexdigest(), signature) or int(expires) < time.time():
            raise expired
        return UUID(user_id), org_id or None
    except (ValueError, UnicodeDecodeError) as exc:
        raise expired from exc


def complete_challenge(session: Session, *, challenge: str, code: str) -> str:
    """Check the code for a challenge and open the session. Returns the session token."""
    from security import nexora_plans
    from security.auth import complete_sign_in

    user_id, org_id = read_challenge(challenge)
    user = session.get(User, user_id)
    if user is None or not user.is_active or not enabled(user):
        raise Unauthenticated("The sign-in step expired. Enter your password again.")
    if _verify_code(user, code):
        method = "app"
    elif _use_recovery_code(session, user, code):
        method = "recovery_code"
    else:
        raise Unauthenticated("That code is not right")
    nexora_plans.link_workspace(session, user, org_id)
    token = complete_sign_in(session, user)
    record_audit(session, action="auth.mfa_passed", actor_id=user.id, method=method)
    return token
