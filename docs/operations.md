# Operations

## Processes

| Service | Health | Notes |
|---|---|---|
| `db` | `pg_isready` | PostgreSQL 17. The application role `aurex_app` and row-level security policies are created by the migration job. |
| `migrate` | exits 0 | Runs migrations, security policies, the license register, the dataset catalog and the curated graph. Safe to re-run. |
| `api` | `GET /api/v1/health` | Returns 200 when the database answers. |
| `worker` | logs `worker.started` | Schedules imports every minute; answers questions; refreshes alerts, theses and the graph after imports; sends calendar reminders every 30 seconds. |
| `web` | `GET /` | Next.js standalone server. |
| `proxy` | ports 80/443 | Caddy with automatic certificates for `AUREX_DOMAIN` (production overlay). |

## First start

1. `cp .env.example .env`; set `AUREX_DB_PASSWORD`, `AUREX_SECRET_KEY` (`openssl rand -hex 32`),
   `AUREX_DOMAIN`, `ACME_EMAIL`, `AUREX_SEC_USER_AGENT`, and optional AI, email and billing settings.
2. `docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml --profile app up -d --build`
3. Open `https://<domain>/signup` and create the account whose email is in `AUREX_PLATFORM_ADMIN_EMAILS`;
   it becomes the platform administrator and may sign up even while sign-up is closed. Production has no
   other way to get an administrator; outside production, without that setting, the first account does.
   The setting is the complete list: each start (the `migrate` job) gives listed accounts platform rights
   and removes them from every other account, so removing an email from the list revokes its rights. This
   holds only while at least one email stays listed: an empty list changes nothing, and existing
   administrators keep their rights. To hand the platform to someone else, list their email instead of
   emptying the setting.
   For a second lock, copy the administrator's account id from Settings > Platform into
   `AUREX_OWNER_USER_IDS` (JSON list). While it is set, only the listed accounts use platform rights, even if
   another account has the administrator flag. Opening an organization from Settings > Platform is recorded
   in that organization's audit trail, and listing organizations in the administrator's own.
4. Set `AUREX_ALLOW_SIGNUP=false` if only invited users should get accounts.
5. "Continue with NEXORA": set `AUREX_NEXORA_SSO_SECRET` to the same 32+ character value as `AUREX_SSO_SECRET` on
   the NEXORA account app. The account app then sends signed-in NEXORA users to `/api/v1/auth/nexora` with a
   two-minute, one-time link. A sign-in completes only in the browser that started it (a 10-minute cookie holds a
   random state that the link must repeat), so the account app must pass `state` through. The first time, it links them to the AUREX account with the same email. If there is no
   such account, it creates one, but only when sign-up is open, the email is a platform administrator's or the
   person administers a NEXORA organization with an AUREX plan.
   Accounts with two-factor sign-in still enter their code. Password sign-in keeps working as the break-glass way
   in. Empty turns the button and the endpoint off.

## Password resets

"Forgot password?" on the sign-in page emails a reset link when SMTP is configured (`AUREX_SMTP_*`). The
answer is the same whether or not an account uses the address. Without email, the page tells people to ask
the administrator, who creates a link under Settings → Platform → "Password reset link for an account"
(`POST /api/v1/auth/admin/password-reset`) and passes it on. A link works once, for one hour, and only the
newest link of an account works. Using it ends every signed-in session of that account. Only a hash of the
link is stored. The audit trail records `auth.password_reset_requested`, `platform.password_reset_issued` and
`auth.password_reset`. Deactivated accounts cannot reset their password.

## Behind an existing reverse proxy

On a host where another proxy already owns ports 80 and 443, use `deploy/docker-compose.edge.yml`
instead of the production overlay. It publishes nothing, and it needs no secrets from you: on first
start the `init-secrets` job generates the database password and `AUREX_SECRET_KEY` into the
`app-secrets` volume, readable only by the database and the application, and never replaces them.
Back that volume up together with the database. More secrets can be added to it as files named after
the variable (`aurex_anthropic_api_key`, `aurex_nexora_sync_secret`, ...) or set in `.env`.

Site settings go in `.env` or in one more override file kept out of git, for example `compose.site.yml`:

```yaml
x-site: &site
  AUREX_PUBLIC_URL: https://aurex.example.com
  AUREX_PLATFORM_ADMIN_EMAILS: '["ops@example.com"]'
  AUREX_CLIENT_IP_HEADER: CF-Connecting-IP
  AUREX_SEC_USER_AGENT: Example Ltd ops@example.com
services:
  migrate: { environment: *site }
  api: { environment: *site }
  worker: { environment: *site }
```

```bash
docker compose -p aurex -f docker-compose.yml -f deploy/docker-compose.edge.yml -f compose.site.yml --profile app up -d --build
```

The edge proxy joins the `aurex_default` network and routes the hostname:

```
aurex.example.com {
	encode zstd gzip
	request_body {
		max_size 10MB
	}
	@api path /api/*
	reverse_proxy @api aurex-api-1:8000
	reverse_proxy aurex-web-1:3000
}
```

Route with matchers on `reverse_proxy` as above rather than `handle` blocks: Caddy runs `handle` before
`respond`, so access rules written with `respond` (an origin lock such as "403 unless the request comes
from Cloudflare") would never apply.

Set `AUREX_CLIENT_IP_HEADER` to the header your proxy or CDN uses for the visitor's address (for
example `CF-Connecting-IP` behind Cloudflare) so sign-in limits apply per visitor, and only when the
origin accepts traffic from that proxy alone.

## Backups and restore

```bash
pwsh ./scripts/Backup-AurexDatabase.ps1 -Destination ./backups -RetentionDays 14
```

```bash
pwsh ./scripts/Restore-AurexDatabase.ps1 -Path ./backups/<file>.dump
```

Schedule the backup daily (cron or a systemd timer) and copy `./backups` off the host. Run a restore
drill on staging in every release cycle; the scripts are tested with Pester in CI.

## Upgrades

Pull the new images (or check out the new tag), then run `docker compose ... up -d --build`. The
migration job runs first; the API and worker start only after it succeeds.

## Yearly release schedule
The release dates of the U.S. Bureau of Labor Statistics are the one calendar that is not imported (see
[data sources](data-sources.md)). Each autumn the Office of Management and Budget publishes the schedule of the next
year at <https://statspolicy.gov/policies/> ("Schedule of Release Dates for Principal Federal Economic Indicators").
Add the days of the new year to `BLS_RELEASES` in `modules/datalab/catalog.py`, next to the old ones, and deploy.
Without it the dataset `bls-calendar` fails after the last date, 16 December 2027, and DataLab shows why.

## Monitoring

- Logs are JSON on stdout. Alert on `"severity": "SECURITY"` and on `ingestion.failed`.
- DataLab shows each dataset's status; the status bar in the terminal shows how many need attention.
- `GET /api/v1/health` for uptime checks.

## Billing (cloud mode)

AUREX takes no payments. Plans are bought in the NEXORA Console, and NEXORA tells AUREX which plan each
organization has:

1. Set `AUREX_NEXORA_SYNC_SECRET` to the same 32+ character value as `AUREX_SYNC_SECRET` on NEXORA's API.
2. Turn on "Continue with NEXORA" (`AUREX_NEXORA_SSO_SECRET`, see First start): signing in is what links a
   NEXORA organization to a workspace.

NEXORA calls `POST /api/internal/org-plan` when a plan changes, signed with the secret. The worker also reads
all plans from `https://api.onenexora.com` at start and every `AUREX_NEXORA_PLAN_SYNC_MINUTES` (60), which heals
a missed call. If NEXORA cannot be read, plans stay as they are.

- When an administrator of a NEXORA organization signs in with NEXORA, the organization is linked to the oldest
  workspace they own that has no link yet. One organization pays for one workspace. An organization with a plan
  replaces a link to one without. The owner sees the link under Settings → Plan and can remove it.
- A plan bought before the first visit waits, and applies when the workspace is linked. That administrator may
  create an account even while sign-up is closed.
- A linked workspace whose organization NEXORA has given a plan can only change plan in NEXORA, including
  complimentary plans. Other workspaces keep the plan given to them under Settings → Platform.
- The audit trail records `billing.nexora_linked`, `billing.nexora_unlinked` and `billing.plan_changed`.

`AUREX_PLAN_PRICE_LABELS` overrides the prices on the pricing page; without it they repeat NEXORA's. The former
`AUREX_STRIPE_*` settings are ignored: remove them, and delete AUREX's webhook endpoint in Stripe.

Before upgrading a deployment that sold plans itself, list the workspaces with an active subscription
(`select id, name, plan from tenants where stripe_subscription_id is not null`). AUREX no longer hears about
those subscriptions: cancel each one in Stripe and have the customer buy the plan in the NEXORA Console, or give
them a complimentary plan there until the paid period ends.

## Two-factor sign-in

Anyone can turn on two-factor sign-in under Settings → Profile. They scan a QR code into an
authenticator app (TOTP, RFC 6238: 6 digits, 30 seconds) and confirm it with a code. They then get 10
one-time recovery codes. After the password, sign-in asks for a code from the app or a recovery code:
`POST /api/v1/auth/login` answers `mfa_required` with a five-minute signed challenge, and
`POST /api/v1/auth/login/mfa` completes it.

- A code is accepted for its own 30-second step and one step either side, and never twice.
- Codes are limited to 5 attempts per account per five minutes.
- An invitation accepted with the password of an account that uses two-factor adds the membership but
  opens no session: the person signs in with their code.
- The secret is stored encrypted with a key derived from `AUREX_SECRET_KEY`, and recovery codes only as
  hashes, so a database copy alone reveals neither. Changing `AUREX_SECRET_KEY` makes stored secrets
  unreadable: those accounts sign in with a recovery code and set up the app again.
- An administrator can turn two-factor off for someone who lost both their phone and their codes, under
  Settings → Platform (`POST /api/v1/auth/admin/mfa-reset`). Confirm who is asking first.
- The audit trail records `auth.mfa_enabled`, `auth.mfa_passed` (with `app` or `recovery_code`),
  `auth.mfa_disabled`, `auth.mfa_recovery_codes_renewed` and `platform.mfa_reset`.

## Data export and account deletion

Settings → Profile → Your data lets anyone download what AUREX stores about them
(`GET /api/v1/auth/me/export`). Owners can also download every row their organization owns
(`GET /api/v1/org/export`). Credentials (password, session and key hashes) are never exported.

"Delete my account" (`POST /api/v1/auth/me/delete`, with the password) takes effect at once. An
organization the account is the only member of is closed with all of its data. In organizations with other
members the person just leaves. It is refused, before anything changes, in three cases:

- the account is the only owner of an organization that has other members
- an organization that would close still has a paid subscription (cancel it in the NEXORA Console first)
- the account's email is in `AUREX_PLATFORM_ADMIN_EMAILS`

Audit events are kept, as the privacy notice says, and so are the payment provider's invoices.
