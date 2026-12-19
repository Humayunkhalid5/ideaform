# IdeaForm: Admin Portal and SaaS Accounts

The admin portal is a separate application on its own address, used by the IdeaForm team to
run the product: accounts, plans and limits, support tickets, analysis runs, the knowledge
base, announcements, platform settings, the team's own access and the audit log. Customers
never see it, and a customer's token cannot open it.

## 1. Parts and addresses

| Part | Local | Production (placeholder) | Code |
| --- | --- | --- | --- |
| Product web app | http://localhost:3000 | https://app.ideaform.app | `frontend/` |
| Product API | http://localhost:8000 | https://api.ideaform.app | `backend/app/main.py` |
| Admin portal (web) | http://localhost:3001 | https://admin.ideaform.app | `admin/` |
| Admin API | http://localhost:8001 | https://admin-api.ideaform.app | `backend/app/admin_main.py`, `backend/app/admin/` |
| Admin jobs | Celery queue `admin` (or inline threads with `JOBS_INLINE=true`) | | `backend/app/worker/admin_tasks.py` |

- Both APIs share one database, one set of models (`backend/app/models/`) and one Alembic
  history. The product API never imports `app.admin`; the admin API mounts everything under
  `/admin/v1`.
- The admin API runs as its own process, so it can sit behind a VPN or IP allow-list and be
  scaled or shut down without touching the product.
- The admin web app is a second Next.js 15 app with the same tokens (`--if-*`) and primitives
  as the product, a darker navigation rail, `noindex` everywhere (meta, `X-Robots-Tag`,
  `robots.txt`) and a middleware redirect to `/login` without a session.

## 2. Authentication

| | Customers (product) | Admins (portal) |
| --- | --- | --- |
| Credential | email + password | email + password + TOTP (authenticator app); TOTP can be switched off with `ADMIN_REQUIRE_2FA=false` |
| Token | Bearer JWT, `aud=ideaform-app`, signed with `JWT_SECRET`, carries `ver` (token version) | JWT in HttpOnly `SameSite=Strict` cookies, `aud=ideaform-admin`, signed with `ADMIN_JWT_SECRET` |
| Lifetime | `JWT_ACCESS_TOKEN_MINUTES` | 15-minute access + 12-hour refresh (rotated on use), stored as a hashed session row |
| Revocation | bumping `users.token_version` (suspend, force logout, password reset, delete) | deleting/revoking `admin_sessions` rows (logout, disable, password change) |
| CSRF | not needed (Bearer header) | double submit: `if_admin_csrf` cookie must equal the `X-CSRF-Token` header |

Admin accounts:

1. The first Super Admin is created on the server: `cd backend; ..\.venv\Scripts\python -m
   app.admin.cli create-superadmin --email you@example.com`. It prints a one-time setup link
   (valid 48 hours); no password is ever printed or chosen by the command.
2. Everyone else joins by invitation (Admins page): one-time link, 48 hours, roles fixed at
   invite time. Accepting sets a password (12+ characters, not a common password, not the
   email) and enrols TOTP; ten single-use recovery codes are shown once and stored hashed.
3. Sign-in is two steps (password, then TOTP or a recovery code). Five failures lock the
   account for 15 minutes (audited); login and 2FA are rate limited to 10 per minute per IP
   (Redis, with an in-memory fallback).
4. Re-authentication: deleting a user or a project, impersonating, exporting a user's data,
   changing an admin's roles, editing or deleting a role and creating recovery codes need a
   TOTP confirmation within the last 10 minutes. The API
   answers `403` with `X-Reauth-Required: true`; the portal asks for a code and retries.
5. `ADMIN_REQUIRE_2FA` decides whether the authenticator code is asked for. Unset, it is on
   when `ENVIRONMENT=production` and off otherwise. When it is off:
   - `POST /admin/v1/auth/login` with the right email and password opens the session at once
     (`{"step": "done", ...}`) and the portal goes straight to the overview;
   - accepting an invitation needs only a name and a password (the QR code is not shown and
     no recovery codes are made);
   - re-authentication asks for the admin's password (`POST /auth/reauth {"password": ...}`)
     instead of a code; the password form of re-auth is refused while 2FA is on;
   - `create-superadmin --email ... --password ...` creates a ready account straight away
     (`--allow-weak-password` skips the 12-character rule, never in production);
   - lockout, rate limits, cookies, CSRF, roles and the audit log work exactly as before.
   `GET /admin/v1/auth/config` tells the portal which flow to show. Turning it back on later
   makes accounts that never scanned a QR code unable to sign in until they are re-invited.

Customers gain: suspension (403 with `X-Account-Status: suspended`), maintenance mode (503 with
`X-Maintenance: true`), password reset by email (`/auth/password-reset`, one-hour token with
its own audience), and a 15-minute read-only support view (impersonation) that an admin opens
with a reason; that token is refused for any request other than GET/HEAD/OPTIONS.

## 3. Roles and permissions

Six built-in roles; Super Admin cannot be edited, the last active Super Admin cannot be
removed or disabled, nobody changes their own roles, and you can only grant permissions you
hold. Custom roles can be added on the Roles page.

| Permission | Super Admin | Admin | Support Agent | Billing Manager | Content Curator | Analyst |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| dashboard.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| metrics.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| users.read | ✓ | ✓ | ✓ | ✓ | | ✓ |
| users.write | ✓ | ✓ | | | | |
| users.suspend | ✓ | ✓ | | | | |
| users.force_logout | ✓ | ✓ | | | | |
| users.delete | ✓ | ✓ | | | | |
| users.export_data | ✓ | ✓ | | | | |
| users.impersonate | ✓ | | | | | |
| projects.read | ✓ | ✓ | ✓ | | ✓ | ✓ |
| projects.read_content | ✓ | ✓ | ✓ | | | |
| runs.manage | ✓ | ✓ | | | | |
| tickets.read | ✓ | ✓ | ✓ | ✓ | | |
| tickets.reply | ✓ | ✓ | ✓ | ✓ | | |
| tickets.assign | ✓ | ✓ | ✓ | | | |
| tickets.manage | ✓ | ✓ | ✓ | | | |
| billing.read | ✓ | ✓ | | ✓ | | ✓ |
| billing.write | ✓ | | | ✓ | | |
| kb.manage | ✓ | ✓ | | | ✓ | |
| announcements.manage | ✓ | ✓ | | | ✓ | |
| settings.write | ✓ | | | | | |
| system.read | ✓ | ✓ | | | | ✓ |
| admins.manage | ✓ | | | | | |
| roles.manage | ✓ | | | | | |
| audit.read | ✓ | ✓ | | | | |

The source of truth is `backend/app/db/seed_data.py`; `tests/test_admin.py` checks every
role against every endpoint.

## 4. Data

Migrations `0011`–`0015` (after the areas migration `0010`):

| Migration | Tables |
| --- | --- |
| 0011 admin_rbac | `admin_users`, `admin_sessions`, `admin_recovery_codes`, `admin_invites`, `roles`, `permissions`, `role_permissions`, `admin_user_roles` (+ seed of the six roles) |
| 0012 audit_logs | `audit_logs` with an append-only trigger (UPDATE and DELETE are refused) |
| 0013 saas_users | `plans` (Free, Pro, Team), new `users` columns (`status`, `token_version`, `plan_id`, `email_verified_at`, `last_login_at`, `last_seen_at`, `suspended_reason`, `deleted_at`), `usage_daily`, `user_notes`; existing users are put on Free and their past usage is backfilled |
| 0014 support | `support_tickets` (numbers from 1000, SLA deadline), `ticket_messages` (with internal notes), `canned_responses` |
| 0015 platform | `announcements`, `platform_settings`, `subscriptions`, `data_requests` |

- **Audit.** Every admin write and every sensitive customer action (sign-up, sign-in, ticket,
  export, deletion) writes one row: actor, action, target, reason, IP, user agent, and a
  before/after snapshot with secrets stripped. Rows cannot be changed; the only exception is
  the purge of a deleted account, which replaces that person's email in old rows under the
  `ideaform.audit_redact` session flag.
- **Usage.** A session hook (`app/services/usage.py`) adds tokens, runs and research pages
  to `usage_daily` when a top-level run finishes, so the analysis code is unchanged. Limits
  come from the user's own override, then the plan, then `default_limits`; a full analysis
  past the monthly run limit answers `429` with `Retry-After`.
- **Deletion.** "Delete account" (customer or admin) signs the person out, marks the account
  `pending_deletion`, and the nightly job purges it 30 days later (projects, documents,
  tickets, notes; audit rows are kept but anonymised). Admins can restore it until then.
- **Export.** "Download my data" builds a ZIP (profile, projects, versions, requirements,
  evaluations, documents, tickets, usage) under `DATA_EXPORT_DIR`, kept 7 days.
- **Privacy.** Admin screens show project titles and status only. Reading an idea's content
  needs `projects.read_content` and a typed reason, which is audited.

## 5. Admin API (all under `/admin/v1`)

- `auth`: `login`, `2fa`, `refresh`, `logout`, `me`, `reauth`, `invite/{token}`,
  `totp/enroll`, `invite/accept`; `account`: `password`, `sessions`, `recovery-codes`.
- `users`: list and search, detail, edit, `suspend`, `reactivate`, `force-logout`,
  `send-password-reset`, `verify-email`, `export` and downloads, delete and `restore`,
  `usage`, `projects`, `tickets`, `audit`, `notes`, `plan`, `impersonate`.
- `projects` (metadata, `content?reason=`, `archive`, delete), `runs` (`retry`, `cancel`),
  `scrape-jobs` (`retry`, `cancel`).
- `tickets` (views all/open/unassigned/mine/pending/breaching/resolved, `counts`, create on
  a user's behalf, detail with customer context, edit, `assign`, `messages` with internal
  notes), `canned-responses`.
- `kb/sources` (add, promote a project document with licence and attribution, restrict,
  re-embed), `kb/stats`, `plans`, `subscriptions`, `announcements`, `settings`.
- `metrics/overview`, `metrics/signups`, `metrics/usage`, `metrics/runs`, `system/health`,
  `system/queues`, `audit`, `audit/export` (CSV).

Product API additions: `/support/tickets…`, `/platform/announcements`, `/platform/config`,
`/account/usage`, `/account/data-export`, `/account/data-requests…`, `/account/delete`,
`/auth/password-reset`, `/auth/password-reset/confirm`.

## 6. Jobs

| Job | When | What |
| --- | --- | --- |
| `ideaform.admin.export` | on request | builds a data export ZIP |
| `ideaform.admin.purge_deleted` | 03:00 daily | purges accounts 30 days after deletion |
| `ideaform.admin.auto_close_tickets` | 03:30 daily | closes tickets that stayed resolved for 7 days |
| `ideaform.admin.cleanup_exports` | 04:00 daily | deletes expired export files |
| `ideaform.admin.email` | on request | sends one email (SMTP, or the log without `SMTP_HOST`) |

Without Celery (`JOBS_INLINE=true`), exports run in a background thread and the nightly work
runs with `python -m app.admin.cli nightly` (for example from Task Scheduler).

## 7. Running it

`scripts\run_local.ps1` (and `start_ideaform.cmd`) open four windows: IdeaForm API, IdeaForm
web, IdeaForm Admin API and IdeaForm Admin web. Docker Compose adds `admin-api`, `admin-web`
and `admin-worker`. The admin API refuses to start without `ADMIN_JWT_SECRET` (32+ characters,
different from `JWT_SECRET`) and `ADMIN_TOTP_ENCRYPTION_KEY` (a Fernet key); `.env.example`
shows how to generate both. Without `SMTP_HOST`, emails (invites, resets, ticket replies)
are written to the API log.

Production notes: serve each part on its own host over HTTPS; set `ENVIRONMENT=production`
(secure cookies, no localhost CORS pattern), `ADMIN_COOKIE_DOMAIN=.ideaform.app`,
`CORS_ORIGINS` and `ADMIN_CORS_ORIGINS` to the real origins; restrict the admin hosts by IP
or VPN; back up `audit_logs` with the rest of the database.
