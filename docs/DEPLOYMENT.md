# Zero-cost Render assessment and deployment notes

## Status

This repository is prepared for a Render deployment, but zero-cost hosting is only a partial fit for the challenge. A free web service and a single free PostgreSQL instance can host the application and the public MCP/OAuth surface, but the full production brief still requires features that are not available at $0 on Render without weakening the design.

The safe recommendation is therefore:

- keep the app production-ready and security-hardened,
- use a free web service + one free Postgres instance only for a limited smoke-test or demo,
- do not claim full challenge compliance on free resources,
- do not enable a paid disk, cron job, or database upgrade.

## What the free-tier config can support

The app can run on a single free Render web service with the following constraints:

- HTTPS public web app and health endpoint
- HTTPS OAuth discovery and protected-resource metadata
- two exported MCP HTTP routes at `/mcp/applicant` and `/mcp/officer`
- local dashboard and evaluation harness using a separate database name on the same PostgreSQL instance
- static environment configuration, including `APP_ENV=production`, `DEV_MODE=false`, and Twilio-backed SMS

Important: the application is still designed to use `DATABASE_URL` for the primary app DB and `EVAL_DATABASE_URL` for `sewasetu_eval`. On a free Postgres service, the operator must create the `sewasetu_eval` database on the same server and set `EVAL_DATABASE_URL` manually. The code already enforces that `eval_harness.py` writes only to `sewasetu_eval`. Do not point the eval harness at the application database.

## Exact blockers for $0

The following requirements cannot be met honestly without paying:

1. Persistent uploads and generated artifacts
   - Render free web services have an ephemeral filesystem.
   - Uploaded age-proof documents, acknowledgement PDFs, and generated evaluation outputs are not durable across restarts.
   - This breaks the "persistent evaluation results and uploads" requirement and violates the challenge's expected public workflow.

2. Scheduled approvals
   - Render free tiers do not provide a reliable, durable scheduler equivalent to the required nightly `deemed_approval.py` run.
   - The app should not silently execute approval logic on every request or fake a schedule.
   - The current workflow requires a scheduled job or equivalent background runner.

3. Free database durability and limits
   - Free PostgreSQL on Render is time-limited and not a production-grade durable store.
   - The challenge requires a service that survives longer than the free tier's expiry window and supports repeatable public evaluation.

4. SMS and auth realism
   - Production mode requires Twilio credentials and `SMS_PROVIDER=twilio`.
   - The local simulated gateway is intentionally disabled in production and should not be exposed publicly. Twilio is not free, so the secure SMS flow remains a real costed dependency.

## Recommended safe free-tier layout

Use the following architecture only as a limited demo or smoke-test target:

- one Render Web Service on the free plan
- one Render free Postgres instance
- no persistent disk
- no cron job or background worker
- app DB: `sewasetu`
- evaluation DB: `sewasetu_eval` on the same Postgres server (created manually after provisioning)
- `EVAL_DATABASE_URL` manually set to the same host with the `sewasetu_eval` database selected

This config preserves application architecture and the isolation guard in `evals/eval_harness.py`, but it is not a complete zero-cost public deployment solution for the challenge's durability and scheduled-job requirements.

## Exact Render dashboard steps

1. In Render, create a new Web Service from the repository.
2. Choose the Docker runtime and set the Dockerfile to `./app/Dockerfile`.
3. Set the plan to Free.
4. Create one Postgres database on the Free plan.
5. Set the web service environment variables exactly as required by the app.
6. Set `DATABASE_URL` from the Postgres add-on connection string.
7. After the database is created, connect to it with a psql client and create the second database: `CREATE DATABASE sewasetu_eval;`.
8. Set `EVAL_DATABASE_URL` manually to the same host and credentials, but with `dbname=sewasetu_eval`.
9. Set `APP_ENV=production`, `DEV_MODE=false`, and `SMS_PROVIDER=twilio`.
10. Add the required secrets: `SECRET_KEY`, admin/officer passwords, and Twilio credentials.
11. Deploy the service and confirm `/healthz` loads.
12. Run the public smoke tests for `/eval-dashboard`, OAuth discovery, and both MCP endpoints.
13. Stop before claiming full challenge compliance; the app remains limited by the free-tier persistence and scheduler constraints.

## Required environment variables

Secret values:

- `SECRET_KEY`
- `ADMIN_PASSWORD`
- `OFFICER_SONARI_PASSWORD`
- `OFFICER_RAJAPARA_PASSWORD`
- `OFFICER_DHEMAJI_PASSWORD`
- `OFFICER_BORGAON_PASSWORD`
- `OFFICER_NAMTI_PASSWORD`
- `OFFICER_KHELUA_PASSWORD`
- `TWILIO_ACCOUNT_SID`
- `TWILIO_AUTH_TOKEN`
- `TWILIO_FROM_NUMBER`

Non-secret values:

- `APP_ENV=production`
- `APP_COMPONENT=web`
- `DEV_MODE=false`
- `SMS_PROVIDER=twilio`
- `SMS_COUNTRY_CODE=+91`
- `DATABASE_URL`
- `EVAL_DATABASE_URL`
- `PUBLIC_BASE_URL=https://<render-host>`
- `UPLOAD_DIR=/var/sewasetu/uploads` if needed for local container behavior
- optionally `MCP_ALLOWED_ORIGINS`

## Requirements status

Met:

- secure production app configuration
- HTTPS-only external URL requirement
- `sewasetu_eval` isolation logic remains in place
- MCP/OAuth endpoint structure remains in place

Limited:

- free-tier deployment is only a smoke-test target
- single Postgres instance with separate DB names is possible but not a durable production-grade backend
- free web service can host the public endpoints, but not the full persistence model

Impossible at $0 without weakening the design:

- persistent upload storage
- scheduled nightly deemed approvals
- a durable public evaluation environment
- zero-cost Twilio SMS for real login flow
- indefinite Postgres durability beyond the free-tier expiry window

## Four submission URLs

Fill these only after deployment and verification:

1. `https://<host>/healthz`
2. `https://<host>/eval-dashboard`
3. `https://<host>/mcp/applicant`
4. `https://<host>/mcp/officer`

## Rollback and data export plan

Before the free database or web service expires:

1. export both databases with `pg_dump` for `sewasetu` and `sewasetu_eval`
2. snapshot any generated upload files and evaluation artifacts
3. save the exact environment variable set and secret values in a secure vault
4. keep a local backup of the schema and app config
5. if the free plan expires, rebuild the service from source and restore the dumped database data to a paid or self-hosted Postgres instance

## Safe source strategy for `seed/seed.sql`

Do not publish or import the tracked 35 MB snapshot into a public deployment without review. Keep it local-only and treat it as applicant data. For public demo work, use synthetic records or a scrubbed export. The free-tier deployment should never reference the raw tracked seed file unless it has been reviewed, sanitized, and approved for public use.

## Validation performed locally

- `python -m pytest evals/test_audit_fixes.py -q` passed.
- `python -m py_compile app/database.py` passed.
- `git diff --check` should be run after the final edits and must be clean.

This repository is therefore in a prepared-but-not-publicly-deployed state: the code is hardened and the free-tier path has been audited, but the app is not fully compliant with the challenge's persistency and scheduler requirements on $0.
