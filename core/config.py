"""Runtime configuration. Values come from the environment (prefix ``AUREX_``); secrets are never stored in code.

Secrets can also be files in ``AUREX_SECRETS_DIR`` named after the variable in lower case (``aurex_secret_key``,
``aurex_database_password``, ``aurex_anthropic_api_key``, ...), such as a Docker volume or ``/run/secrets``.
Environment variables take precedence over these files.
"""

import os
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

DEV_SECRET = "dev-only-secret-change-me"  # noqa: S105 - placeholder, rejected outside local mode


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AUREX_", env_file=".env", extra="ignore")

    # Deployment
    deployment_mode: Literal["local", "self_hosted", "cloud"] = "local"
    environment: Literal["development", "staging", "production"] = "development"
    public_url: str = "http://localhost:3000"
    secret_key: str = DEV_SECRET
    log_level: str = "INFO"

    # Storage
    database_url: str = "postgresql+psycopg://aurex:aurex-dev-password@localhost:54329/aurex"
    # Replaces the password in database_url when set, so the URL itself can stay free of secrets.
    database_password: str = ""

    # Sessions
    session_ttl_hours: int = 24 * 14
    cookie_secure: bool = False
    allow_signup: bool = True
    # Accounts with these emails administer the platform. When empty, the first account does (local use only:
    # on a public site the first sign-up is a race). JSON list, e.g. ["ops@example.com"].
    platform_admin_emails: list[str] = Field(default_factory=list)
    # Optional second lock: the account ids (UUIDs, shown in Settings > Platform) that may use platform rights. When
    # set, a platform administrator whose id is not listed has no platform rights. JSON list, e.g. ["4f0c...-..."].
    owner_user_ids: list[str] = Field(default_factory=list)
    # "Continue with NEXORA": the shared secret (32+ characters) the NEXORA account app signs sign-in links with
    # (its AUREX_SSO_SECRET). Empty = off; password sign-in always stays as the break-glass way in.
    nexora_sso_secret: str = ""
    # Header that carries the visitor's address when a trusted proxy sits in front, e.g. "CF-Connecting-IP"
    # behind Cloudflare. Only set it when the origin accepts traffic from that proxy alone.
    client_ip_header: str = ""

    # Limits
    rate_limit_per_minute: int = 240
    max_upload_bytes: int = 5 * 1024 * 1024

    # Data providers. SEC requires automated clients to declare a contact in the User-Agent.
    sec_user_agent: str = ""
    ingest_enabled: bool = True
    outbound_allow_hosts: list[str] = Field(
        default_factory=lambda: [
            "data-api.ecb.europa.eu",
            "www.ecb.europa.eu",
            "ec.europa.eu",
            "home.treasury.gov",
            "www.treasurydirect.gov",
            "www.federalreserve.gov",
            "www.bea.gov",
            "www.census.gov",
            "publicreporting.cftc.gov",
            "sdmx.oecd.org",
            "data.sec.gov",
            "www.sec.gov",
            "api.anthropic.com",
        ]
    )

    # AI. Without a key the deterministic offline engine answers from evidence only.
    anthropic_api_key: str = ""
    # Claude Haiku 5.5 ($0.10 / $0.50 per million input / output tokens for prompts up to 100K tokens).
    # A research question runs up to `ai_max_steps` model turns; on Claude Opus 5.5 ($4 / $20) one
    # question cost about $0.28, so a $29 Pro plan stayed above a 65% gross margin for only ~29
    # questions a month. Set AUREX_AI_MODEL to a larger model for a deployment that prices for it.
    ai_model: str = "claude-haiku-5-5"
    ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ai_max_steps: int = 8
    ai_max_seconds: int = 180
    ai_external_data_classes: list[str] = Field(default_factory=lambda: ["public", "demonstration"])

    # Email (invitations). Without a host, invitation links are shown to the inviting administrator instead.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    # Operator details shown on the pricing and legal pages
    operator_name: str = "the operator of this AUREX deployment"
    sales_contact: str = ""  # an email address or URL; empty hides the "Contact sales" link
    support_contact: str = ""

    # Billing (cloud mode). Plans are bought in NEXORA, which signs plan updates with this shared secret (its
    # AUREX_SYNC_SECRET, 32+ characters). Empty = the deployment's administrator assigns plans.
    nexora_sync_secret: str = ""
    nexora_api_url: str = "https://api.onenexora.com"
    nexora_console_url: str = "https://console.onenexora.com"  # where plans are bought and managed
    nexora_sign_in_url: str = "https://account.onenexora.com/sso/aurex"
    nexora_plan_sync_minutes: int = Field(default=60, ge=5)
    plan_price_labels: dict[str, str] = Field(default_factory=dict)  # plan -> display label

    @property
    def billing_enabled(self) -> bool:
        return self.deployment_mode == "cloud" and len(self.nexora_sync_secret) >= 32

    @property
    def default_plan(self) -> str:
        """Self-hosted and local deployments are licensed as a whole; cloud tenants start on Community."""
        return "community" if self.deployment_mode == "cloud" else "enterprise"

    @model_validator(mode="after")
    def _apply_database_password(self) -> "Settings":
        if self.database_password:
            url = make_url(self.database_url).set(password=self.database_password)
            self.database_url = url.render_as_string(hide_password=False)
        return self

    @model_validator(mode="after")
    def _allow_nexora(self) -> "Settings":
        """Reading plans needs NEXORA's API, also where the allow-list was set before that."""
        host = urlsplit(self.nexora_api_url).hostname or ""
        if self.nexora_sync_secret and host and host not in self.outbound_allow_hosts:
            self.outbound_allow_hosts = [*self.outbound_allow_hosts, host]
        return self

    def owner_pin_allows(self, user_id: object) -> bool:
        """True when no owner pin is set, or ``user_id`` is pinned."""
        pinned = {u.strip().lower() for u in self.owner_user_ids if u.strip()}
        return not pinned or str(user_id).lower() in pinned

    def is_platform_admin_email(self, email: str) -> bool:
        return email.strip().lower() in {e.strip().lower() for e in self.platform_admin_emails}

    def assert_safe(self) -> None:
        if self.environment != "production":
            return
        if self.secret_key == DEV_SECRET:
            raise RuntimeError("AUREX_SECRET_KEY must be set in production")
        if not self.public_url.startswith("https://"):
            raise RuntimeError("AUREX_PUBLIC_URL must be the site's https:// address in production")


@lru_cache
def get_settings() -> Settings:
    return Settings(_secrets_dir=os.environ.get("AUREX_SECRETS_DIR") or None)
