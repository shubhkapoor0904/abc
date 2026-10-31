# Sewa Setu

Sewa Setu is an old-age pension portal with a citizen application flow, an admin and block-officer portal, OAuth-protected MCP servers, a scheduled approval job, and an evaluation dashboard.

## Open the existing Vercel deployment

- [Citizen Portal](https://sewasetu-assistant-app-eta.vercel.app/)
- [Admin Dashboard](https://sewasetu-assistant-app-eta.vercel.app/admin/dashboard) — sign-in is required; an unauthenticated visit redirects to `/admin`.
- [Evaluation Dashboard](https://sewasetu-assistant-app-eta.vercel.app/eval-dashboard)

The existing Vercel project is `sewasetu-assistant-app`, with base URL [https://sewasetu-assistant-app-eta.vercel.app](https://sewasetu-assistant-app-eta.vercel.app). These links target that existing deployment. The deployed revision and environment settings can differ from this checkout; local checks do not verify live database connectivity, SMS delivery, or authenticated MCP requests.

## Project overview

The same route set can run locally with Docker Compose or on the existing Vercel deployment. Whether a route can complete an operation depends on the environment, authentication, configured databases, and current application mode.

## Current application behavior

Authentication mode and upload mode are separate settings. The code currently supports these combinations:

| Environment | Identity and OTP behavior | Upload and submission behavior |
| --- | --- | --- |
| Local development | With `APP_ENV=development` and `DEV_MODE=true`, OTPs are sent to the local simulated SMS gateway and can be checked in its inbox. The OTP route accepts a syntactically valid 10-digit number. | The development default is local upload storage. Files are kept in the local uploads volume. |
| Demo | Requires `APP_ENV=demo` and `DEMO_AUTH_ENABLED=true`. Only the configured seeded synthetic identities are accepted; the shared demo OTP is provided separately and no SMS is sent. | Requires `UPLOAD_STORAGE_MODE=validation_only`. Files are checked but not saved, and application submission is blocked. |
| Production, per the current code's startup checks | Requires `DEMO_AUTH_ENABLED=false` and `SMS_PROVIDER=twilio`. OTP delivery uses the configured Twilio account. A 10-digit number can be requested; successful delivery depends on valid provider configuration. | The current production startup check requires `UPLOAD_STORAGE_MODE=validation_only`, so files are not retained and applications cannot be submitted through the web form. |

Validation-only uploads and form drafts are independent: the form saves entered details after each step, restores them for a returning applicant, and lists them on the admin dashboard as **Applicant Drafts (Not Submitted)**. A draft has no application number or status and is not included in application totals. The current Vercel environment was not checked as part of this repository documentation update; verify its revision and variables before describing live OTP or submission behavior.

## Local Development (Optional)

Run the portal locally with Docker Compose if you want to inspect or modify the source without using the existing Vercel deployment.

### Requirements

- Git
- Docker Desktop with Docker Compose
- PowerShell on Windows, or an equivalent shell for the commands below

### Configure and start Docker Compose

From the repository root:

```powershell
Copy-Item .env.example .env
notepad .env
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

Set local-only values in `.env` before starting. At minimum, set a local PostgreSQL password, an admin password, and a long random Flask `SECRET_KEY`. Do not put production credentials in this file or commit it.

The Compose stack starts:

- `app`: Flask application served by Gunicorn on port 8000
- `db`: PostgreSQL for the operational portal
- `scheduler`: the deemed-approval job
- `smsgw`: an internal simulated SMS gateway used for local development

The app container initializes the application schema and the separate evaluation database before starting Gunicorn. PostgreSQL data and local uploads live in Docker volumes. `docker compose stop` stops the services without deleting those volumes. Avoid `docker compose down -v` unless you intentionally want to delete local database and upload data.

To inspect startup problems:

```powershell
docker compose logs --tail=100 app db scheduler smsgw
```

### Local base URL

The local web application is at [http://localhost:8000](http://localhost:8000). The same route paths listed below apply to both local and Vercel base URLs, subject to each environment's configuration.

## Endpoint reference

In the tables, `{app_id}` is the numeric database ID of an application, `{step}` is `1`, `2`, or `3`, and `{subpath}` is a path within the local SMS gateway. Browser form endpoints generally return HTML or redirects. JSON endpoints are identified below.

### Public pages and service endpoints

| Method and path | Access | Purpose |
| --- | --- | --- |
| `GET /` | Public | Home page and application window information. |
| `GET /about` | Public | Scheme and service information. |
| `GET /healthz` | Public | Checks connectivity to the operational database. Returns JSON status and HTTP 503 if the check fails. It does not verify the evaluation database or every application dependency. |
| `GET /api/cron/deemed-approval` | Bearer `CRON_SECRET` | Runs the scheduled deemed-approval job against the operational database. Returns 401 for an invalid bearer value and 503 if the secret is not configured. |
| `GET /__gateway/` and `GET /__gateway/{subpath}` | Local development only | Proxies requests to the internal simulated SMS gateway when `DEV_MODE=true`. The route is unavailable when development mode is off. |

### Citizen application and status endpoints

| Method and path | Access | Purpose |
| --- | --- | --- |
| `GET /apply` | Public | Shows the mobile verification form and security check. |
| `POST /apply` | Public form | Checks the security answer and 10-digit mobile number, then requests an OTP. In demo mode, only the configured synthetic identities are accepted. |
| `GET /verify` | Session with pending OTP | Shows the OTP entry form and resend timer. |
| `POST /verify` | Session with pending OTP | Verifies the OTP. Codes expire after five minutes; repeated failures lock the code. |
| `POST /verify/resend` | Session with pending OTP | Requests a replacement OTP subject to the resend cooldown and demo rate limits. |
| `GET /form/{step}` | Verified applicant session | Shows personal details (`1`), address details (`2`), or bank details (`3`). Previously saved values are prefilled. |
| `POST /form/{step}` | Verified applicant session | Saves the section to the session and the persistent applicant draft, then advances to the next step. Edits opened from the preview can save that section and return directly to the preview. |
| `GET /upload` | Verified applicant session | Shows the age-proof upload form. |
| `POST /upload` | Verified applicant session | Checks file extension, size, and file signature. In validation-only mode it records that validation occurred but does not store the file. |
| `GET /declaration` | Verified applicant session | Shows the application preview and validation messages. |
| `POST /declaration` | Verified applicant session | Attempts final submission. In validation-only mode, submission is intentionally blocked because the document was not stored. |
| `GET /upload_mcp?token={token}` | One-time MCP upload token | Opens the browser upload form created for an MCP applicant. Tokens expire after 15 minutes and can be used once. |
| `POST /upload_mcp` | One-time MCP upload token | Validates and handles the uploaded age-proof file under the configured upload mode. |
| `GET /status` | Public; login required for application data | Shows the status login form. A successful login uses the applicant's mobile number and the configured status password (the date of birth in `DDMMYYYY` format for seeded local records). |
| `GET /status/reset` | Public | Shows the status-password reminder form. |
| `POST /status/reset` | Public form | Requests a password reminder for a registered applicant. Demo mode does not send a reminder SMS. The response avoids confirming whether an arbitrary mobile number has an account. |
| `GET /application/{app_id}` | Logged-in applicant who owns the record | Shows that applicant's application status and decision details. |
| `POST /application/{app_id}/withdraw` | Logged-in applicant who owns a pending record | Withdraws a pending application. Other statuses cannot be withdrawn through this route. |
| `GET /ack/{app_id}.pdf` | Owning applicant or admin | Generates or returns the application acknowledgement PDF. |

### Admin and officer portal endpoints

| Method and path | Access | Purpose |
| --- | --- | --- |
| `GET /admin` | Public | Shows the admin and officer sign-in form. |
| `POST /admin` | Admin or officer credentials | Starts an authenticated admin session and redirects to the dashboard on success. |
| `GET /admin/dashboard` | Admin session | Shows application status counts, overdue and block summaries, and applicant drafts. Drafts are labeled **Not Submitted** and are not counted as applications. Block officers see drafts for their assigned block. |
| `GET /admin/applications` | Admin session | Lists applications. Supports `status`, `mobile`, and `page` query parameters; block officers are restricted to their assigned block for status listings. |
| `GET /admin/application/{app_id}` | Admin session; block officers must match the application's block | Shows an application record and its audit history. |
| `POST /admin/approve/{app_id}` | Authorized admin or assigned block officer | Attempts to approve the application, subject to application eligibility and document checks. |
| `POST /admin/reject/{app_id}` | Authorized admin or assigned block officer | Rejects an application. Accepts `reason_code` and an optional note in the form body. |
| `GET /admin/tokens` | Admin session | Lists program tokens, connected OAuth clients, and active grants. |
| `POST /admin/tokens` | Admin session | Issues a program token or revokes officer grants, depending on submitted form fields. Treat issued tokens as credentials. |

### OAuth and discovery endpoints

| Method and path | Access | Purpose |
| --- | --- | --- |
| `GET /.well-known/oauth-authorization-server` | Public | OAuth authorization-server metadata, including supported grants and endpoint URLs. |
| `GET /.well-known/jwks.json` | Public | Public signing keys used by clients to verify access tokens. |
| `GET /.well-known/oauth-protected-resource` | Public | MCP protected-resource metadata and supported scopes. |
| `POST /oauth/register` | Public JSON request | Registers an OAuth client. Redirect URIs must be HTTPS or loopback HTTP, and client authentication must be `none` or `client_secret_post`. |
| `GET /oauth/authorize` | Registered client or supported client-metadata request | Starts the authorization-code flow. Requires an accepted client, matching redirect URI, `response_type=code`, and PKCE with `S256`. |
| `GET /oauth/login` and `POST /oauth/login` | Authorization flow | Authenticates a citizen with OTP or an officer with credentials. |
| `GET /oauth/consent` and `POST /oauth/consent` | Authenticated authorization flow | Shows the requested scope and records the user's approval or denial. |
| `POST /oauth/token` | Registered OAuth client | Exchanges an authorization code and PKCE verifier for access and refresh tokens, or rotates a refresh token. Parameters are sent as form data. |
| `POST /oauth/revoke` | OAuth client | Revokes a refresh token. Access tokens are short-lived and also checked against server-side revocations. |
| `GET /status/connections` | Logged-in citizen | Lists OAuth applications connected to the citizen's account. |
| `POST /status/connections` | Logged-in citizen | Revokes one or more connected application grants. |

The authorization server uses the configured public base URL as its issuer. For local Docker, that is normally `http://localhost:8000`; for the existing Vercel project, it is the production base URL above. Clients should use the discovery metadata instead of hard-coding token or key details.

### MCP endpoints

| Method and path | Access | Purpose |
| --- | --- | --- |
| `POST /mcp/applicant` | OAuth bearer token with citizen role | Applicant Streamable HTTP MCP endpoint. Supports JSON-RPC `initialize`, `tools/list`, `tools/call`, and `notifications/initialized`. |
| `POST /mcp/officer` | OAuth bearer token with officer role and current officer authorization | Officer Streamable HTTP MCP endpoint. Officer records and decisions are limited by assigned block unless the account has the explicit superadmin role. |

Both endpoints use MCP protocol version `2025-11-25`. Clients send JSON-RPC requests with `Content-Type: application/json`, an `Accept` header that allows both `application/json` and `text/event-stream`, and the bearer token in `Authorization`. After initialization, clients should include `MCP-Protocol-Version: 2025-11-25`. Opening either endpoint in a browser displays connection instructions; it does not initialize an MCP session or list tools. Use an OAuth-capable MCP client that sends authenticated POST requests.

Applicant tools:

- `get_scheme_info`: scheme amount, age, deadline, SLA, and blocks
- `check_eligibility`: checks a date of birth and block
- `get_my_applications`: reads applications owned by the signed-in citizen
- `save_details`: saves or updates an applicant draft
- `attach_age_proof`: attaches a document or returns a browser upload link
- `review_application`: returns the draft summary and confirmation step
- `submit_application`: submits with the confirmation token when submission is enabled
- `withdraw_application`: withdraws an eligible pending application
- `sign_out`: ends the citizen grant and clears its draft

Officer tools:

- `get_queue`: lists pending cases for the officer's authorized block
- `get_case`: reads an authorized case and its anomaly flags
- `decide_case`: approves or rejects a case subject to age, document, block, and workflow checks
- `sign_out`: ends the officer grant

Validation-only mode reports that a file was checked but not stored, and blocks application submission. A successful MCP `tools/list` or `initialize` response does not prove that a later tool call, database write, or production authorization check will succeed.

### Evaluation endpoint

| Method and path | Access | Purpose |
| --- | --- | --- |
| `GET /eval-dashboard` | Public page | Displays persisted evaluation runs from `sewasetu_eval`, including scenario status, category summaries, and safe structured assertions. Raw tool transcripts and raw exception details are not shown. |

The dashboard shows an empty state when no evaluation results have been stored. Its displayed history is not seeded or fabricated. The evaluation harness must only be run against an isolated evaluation database; it must never use `seed/seed.sql` against production.

## Databases and saved drafts

The application uses two PostgreSQL databases:

- `sewasetu` stores operational application, account, OTP, audit, and draft data.
- `sewasetu_eval` stores evaluation runs and is the only source for `/eval-dashboard`.

For a hosted configuration, `DATABASE_URL` selects the operational PostgreSQL host and database path. `EVAL_DATABASE_URL` can provide a separate connection URL for `sewasetu_eval`. The app rewrites the requested database name for each connection and requires SSL for non-local database hosts. Keep both values private.

Applicant form details are persisted in the existing `applicant_drafts` table at each saved form step. The admin dashboard displays the applicant name, mobile, block, and last-saved time in a separate draft table. These rows are incomplete form data, not applications. They do not have an application number or status, and they cannot be approved or rejected until a valid application is actually submitted.

In validation-only mode, uploaded documents are never saved. This mode is useful for reviewing the form flow, but it does not support completed applications that require age-proof storage.

## Local SMS and OTP testing

With `DEV_MODE=true`, the app sends local development OTPs through the `smsgw` container. Open the local gateway inbox through [http://localhost:8000/__gateway/](http://localhost:8000/__gateway/) after requesting a code. This gateway is not an SMS provider and is not an internet-facing delivery service.

Demo authentication is different from local SMS testing: demo mode accepts only its configured synthetic mobile allowlist, uses the separately provided demo code, and sends no SMS. A regular mobile number will not receive an OTP in demo mode.

## Configuration reference

`.env.example` contains local-development placeholders. Important variables include:

| Variable | Use |
| --- | --- |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Local Compose PostgreSQL initialization. Existing Docker volumes retain their original database credentials. |
| `DATABASE_URL` | Optional PostgreSQL URL for the operational database, especially for hosted deployments. |
| `EVAL_DATABASE_URL` | Optional connection URL for the isolated evaluation database. |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | Admin login configuration. |
| `SECRET_KEY` | Flask session signing secret. Use a long random value and keep it private. |
| `APP_ENV` | Selects development, demo, or production behavior. |
| `DEV_MODE` | Enables local development features such as the simulated SMS gateway. |
| `DEMO_AUTH_ENABLED`, `DEMO_ALLOWED_MOBILES`, `DEMO_OTP_CODE` | Synthetic-only demo authentication settings. Demo identities must match the seeded synthetic accounts. |
| `UPLOAD_STORAGE_MODE` | `validation_only` validates files without saving them; current demo and production configuration requires this mode. |
| `PUBLIC_BASE_URL` | Canonical public origin used by OAuth metadata and issuer URLs. |
| `CRON_SECRET` | Bearer secret required by `/api/cron/deemed-approval`. |
| `SMS_PROVIDER` and provider credentials | SMS delivery configuration outside the simulated local gateway. Never store real provider credentials in the repository. |
| `MCP_ALLOWED_ORIGINS` | Comma-separated browser origins permitted to call the MCP endpoints. Server-to-server requests may omit `Origin`. |

For the full deployment configuration and startup checks, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Do not paste credentials into issues, logs, screenshots, or source files.

## Tests and evaluation

From the repository root, run the local regression suite with:

```powershell
pytest evals -q
```

Useful additional checks:

```powershell
python -m py_compile app/app.py app/mcp_server.py app/oauth.py app/database.py evals/eval_harness.py
docker compose config --quiet
git diff --check
```

The evaluation harness is run with `python evals/eval_harness.py` only after its database URL has been verified to resolve to the isolated `sewasetu_eval` database. It persists real scenario results and can exercise application workflows; do not point it at the operational or production database.

## Shutdown and documentation

Stop local services without deleting persistent volumes:

```powershell
docker compose stop
```

Related project documents:

- [Deployment notes](docs/DEPLOYMENT.md)
- [Architecture notes](docs/ARCHITECTURE_NOTES.md)
- [Design note](docs/DESIGN_NOTE.md)
- [Implementation review](docs/IMPLEMENTATION_REVIEW.md)
- [Changelog](CHANGELOG.md)
- [Evaluation harness](evals/eval_harness.py)
- [Evaluation personas](evals/personas.md)
