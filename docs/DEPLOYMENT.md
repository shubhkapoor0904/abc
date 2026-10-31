Stop re-reviewing prompt.md and reporting the same findings. The staging audit is complete.

Implement the outstanding repository-side work now in one pass: secure synthetic-account demo verification, honest upload behavior, protected idempotent approval processing, and deployment-safe configuration. Add regression tests and update docs/DEPLOYMENT.md to match the actual implementation.

Keep the GitHub repository private. Preserve Git history, Render/Vercel configuration, local Docker behavior, database volumes, seed data, and untracked documents. Do not deploy, push, create accounts, provision resources, spend money, or weaken security.

Do not claim an external database, durable storage, cron job, Vercel build, or public deployment works unless it has actually been verified. Run all available tests and build checks. Do not stop at another audit or documentation-only change.

At the end, report exactly what code you changed, tests run, failures remaining, and which external prerequisites are genuinely unavoidable under the $0/no-card constraint. Do not repeat the previous report unless new evidence changes it.

## Repository implementation: synthetic public demo

The content above is retained as received. The following describes the current implementation; it is a safe validation demo, not a fully durable application service.

### Vercel configuration

- Import the private repository with **Root Directory `app`**.
- Select Flask/Python auto-detection (or Other if Flask is not offered); `app.py` exports `app`.
- Python is pinned to 3.12 by `.python-version`; dependencies come from `requirements.txt`.
- `vercel.json` sets a 60-second function maximum and a daily cron at `30 20 * * *` UTC (02:00 IST nominally). Hobby cron timing can vary by up to 59 minutes; it is not an exact SLA.
- Leave Build Command and Output Directory unset. Do not run Docker Compose or initialize databases during the Vercel build. Flask owns route dispatch; no rewrite is needed.
- `app/` is the project root. Repository-root `.env` and `seed/seed.sql` are outside the function root. Do not copy them into `app/` or configure them as included assets.
- The existing Vercel project and its stable alias are not recorded in this checkout, and the local CLI is logged out. Do not create a project or deploy to a guessed alias. The owner must run `vercel login`, then `vercel whoami`, and grant that account access to the existing project (Developer or higher for project settings and Blob setup). From `app/`, use `vercel link` and select the existing project by its known name; cancel if it is not listed. Confirm the stable domain in that project's Domains settings before setting `PUBLIC_BASE_URL`.

### Demo mode environment

Use the following only with a newly provisioned demo environment. Keep secret values in Vercel's encrypted environment settings; placeholders below are not credentials.

```text
APP_ENV=demo
APP_COMPONENT=web
DEMO_AUTH_ENABLED=true
DEMO_ALLOWED_MOBILES=0000000001,0000000002,0000000003
DEMO_OTP_CODE=<six-digit-simulated-code>
DEV_MODE=false
SMS_PROVIDER=demo
UPLOAD_STORAGE_MODE=validation_only
PUBLIC_BASE_URL=https://<your-project>.vercel.app
DATABASE_URL=postgresql://<user>:<url-encoded-password>@<host>/sewasetu?sslmode=require
EVAL_DATABASE_URL=postgresql://<user>:<url-encoded-password>@<host>/sewasetu_eval?sslmode=require
SECRET_KEY=<random-value-at-least-32-characters>
CRON_SECRET=<random-value-at-least-32-characters>
ADMIN_PASSWORD=<strong-password-at-least-12-characters>
OFFICER_SONARI_PASSWORD=<strong-password-at-least-12-characters>
OFFICER_RAJAPARA_PASSWORD=<strong-password-at-least-12-characters>
OFFICER_DHEMAJI_PASSWORD=<strong-password-at-least-12-characters>
OFFICER_BORGAON_PASSWORD=<strong-password-at-least-12-characters>
OFFICER_NAMTI_PASSWORD=<strong-password-at-least-12-characters>
OFFICER_KHELUA_PASSWORD=<strong-password-at-least-12-characters>
SMS_COUNTRY_CODE=+91
```

Demo startup is refused unless the explicit demo flag, exact reserved identity allowlist, database names, HTTPS origin, secrets, and validation-only upload mode pass validation. The only demo identities are `0000000001`, `0000000002`, and `0000000003`; the check is enforced when issuing and verifying OTPs, before an arbitrary number can be authenticated. `DEMO_AUTH_ENABLED=true` is rejected in production. Production and demo startup require a 32-character `SECRET_KEY` and `CRON_SECRET`; production web startup also validates the primary/evaluation database names and requires 12-character admin/officer passwords. Production web deployments may set `PUBLIC_BASE_URL` or use Render's `RENDER_EXTERNAL_URL`. Demo mode rejects `DEV_MODE=true`; it does not enable the simulated SMS gateway. The fixed OTP is never returned in a web/API response or logged, expires after the existing five-minute limit, locks after three failed attempts, has a 60-second database-enforced resend cooldown and a five-issuance/hour per-identity limit, and successful/failed/throttled verification is audit logged. Give the six-digit test value to evaluators separately; it is not a production credential.

### Fresh, synthetic database initialization

1. Neon currently publishes a $0 Free plan with no credit card required, 100 CU-hours and 1 GB of Postgres storage per project. A branch can contain multiple databases, so one new Neon project can host both required databases; the storage allowance is shared by the project. No provider account or database has been created or tested here. Confirm your account is eligible and stay on Free. See [Neon pricing](https://neon.com/pricing) and the [Neon API reference](https://api-docs.neon.tech/reference/createprojectbranchdatabase).
2. Create a new, empty Neon project and use one branch with separate databases named exactly `sewasetu` and `sewasetu_eval`. Do not reuse a local, shared, or applicant-data database. The application requires two distinct connection strings, each with the matching database path.
3. Configure the demo environment above in a trusted local shell and run `python scripts/init_database.py` from the Vercel project root (`app/`) once. The external `sewasetu_eval` database must already exist; demo initialization does not create it.
4. After verifying the host, credentials, and that this is the new synthetic database, run `python scripts/seed_demo_data.py --confirm-synthetic-target` from `app/`. The script requires explicit confirmation, refuses local/loopback DB hosts, verifies `current_database()` is `sewasetu`, and only inserts the three stable `DEMO-SSP-0001` through `DEMO-SSP-0003` synthetic records. It never changes conflicting rows, adds fake officer decisions, or writes synthetic seed audit events. All new applications start `PENDING`; the third is older than the configured SLA so a real authorized cron run can exercise the automatic transition. The script reports inserted, already-existing, and skipped counts, is safe to repeat, and does not import `seed/seed.sql` or run schema migrations.
5. Test connectivity to both databases before connecting Vercel. Evaluation code must point only at `sewasetu_eval`. The application does not verify connectivity until you run these steps.

Synthetic status login identities are `0000000001` (DOB password `01011960`), `0000000002` (`10051955`), and `0000000003` (`20091950`). Those identities are intentionally non-routable synthetic values. Applicant OTP is simulated with the configured shared test code. Officer usernames are `officer_sonari`, `officer_rajapara`, `officer_dhemaji`, `officer_borgaon`, `officer_namti`, and `officer_khelua`; set their passwords only through the required environment variables. Never reuse any of these credentials outside the synthetic demo.

### Uploads, submission, evaluation, and approvals

- In `validation_only`, the web and MCP upload paths run the existing extension, size, magic-byte, and truncation checks, audit only that validation occurred, and do not write the file or document path. The pages and MCP results explicitly state “not stored.” Submission, review, and officer approval that requires the document remain blocked; this is intentional and prevents false submission claims.
- Web form details are saved to `applicant_drafts` at each step and can be resumed after a new verified session. Admin dashboard lists them separately as **Applicant Drafts (Not Submitted)**; drafts do not affect application status totals and are removed after a successful submission.
- Vercel Blob Private is the compatible storage candidate: private reads are authenticated, and its Python SDK can use Vercel OIDC from Functions. Hobby includes 1 GB storage, 10,000 simple operations, 2,000 advanced operations, and 10 GB Blob transfer; exceeding the free limits pauses access instead of charging for extra usage. The account owner must confirm this project's Hobby account eligibility and that the account can use it without adding a payment method; Hobby is only for personal/non-commercial use. This repository does not yet integrate Blob, no private store has been created, and `UPLOAD_STORAGE_MODE=validation_only` remains required. Before enabling submissions, the owner must authorize the provider change and create a Private Blob store in the existing Vercel project. Then the integration must store private pathnames and serve documents through authenticated, ownership-checked routes. Do not use public Blob URLs for age proof. See [Private Blob](https://vercel.com/docs/vercel-blob/private-storage), [Blob pricing](https://vercel.com/docs/vercel-blob/usage-and-pricing), and [Vercel Hobby terms](https://vercel.com/legal/terms).
- The database-backed status and officer views work only after the external databases are initialized and seeded. The sample third synthetic application is overdue and exercises the existing conditional pending-to-deemed-approved update.
- `/api/cron/deemed-approval` requires a non-empty `CRON_SECRET` of at least 32 characters and `Authorization: Bearer <CRON_SECRET>`. The route returns 503 if the secret is absent and 401 for a missing or incorrect bearer value. The job targets only the primary `sewasetu` database in demo/production, even if `SEWASETU_DB_NAME` points elsewhere, and its conditional pending-to-deemed-approved update is idempotent. In demo mode it explicitly reports SMS unavailable and sends no SMS. The Vercel cron configuration is repository-side only and has not run.
- MCP remains OAuth-authenticated, POST JSON-RPC, with citizen and officer tools separated. In validation-only mode, proof uploads report validation but not storage, and application submission is blocked. The evaluation harness explicitly connects to `sewasetu_eval`, verifies its active database, initializes that database explicitly, and refuses to create or silently substitute a database. Each persona gets a fresh, non-routable synthetic mobile; reruns no longer delete application fixtures. Evaluation SMS is suppressed within a scoped context so a production run cannot contact a real number. Harness assertions are stored as structured expected/actual/pass values. The public dashboard displays those assertion counts and results but withholds raw transcripts and raw exception text, which can contain applicant details. No external PostgreSQL-backed MCP session or evaluation run has been verified.
- The public evaluation dashboard shows actual records in the separate evaluation database and N/A when empty. Demo mode suppresses transcripts, DB-check details, and raw errors. Do not manually insert synthetic-looking pass results; run genuine evaluations against `sewasetu_eval` only. Do not run the evaluator against `sewasetu` or load production seed data.

### Remaining non-zero / unverified prerequisites

- Real SMS is deliberately not used. No message is sent in demo mode; paid Twilio is not compatible with the strict $0/no-card requirement.
- Durable private document storage is not implemented. Vercel Blob Private fits the documented Vercel runtime and free Hobby limits, but no-card account eligibility, Hobby use eligibility, store provisioning, integration, and authenticated ownership-checked retrieval remain unverified. Until those steps are authorized and completed, this demo validates uploads only and cannot accept submissions.
- Cron is configured for once daily on Vercel Hobby, but an actual deployment, secret delivery, database connection, schedule execution, and account eligibility remain unverified.
- An eligible no-card PostgreSQL free plan must be available to the owner. Neon currently publishes one; the owner must create the two empty databases and provide both connection strings. Do not enter payment details or upgrade to proceed.
- Public evaluation cannot be marked complete until actual MCP/evaluator requests and database assertions execute successfully against the synthetic external databases.

**Deployment recommendation: STOP until the owner provisions and verifies a new free PostgreSQL project with both databases and confirms Vercel Hobby eligibility.** Even afterward, present this only as a synthetic workflow/OTP/upload-validation/approval demonstration: it has no durable uploads, real SMS, or actual external MCP/evaluation verification. Keep the GitHub repository private and do not claim a completed citizen application journey.
