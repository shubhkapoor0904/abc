# Sewa Setu — Old Age Pension Portal

Department of Social Welfare, Government of Purvanchal. Maintained in-house.

## Running

```powershell
$env:POSTGRES_PASSWORD = "choose-a-local-db-password"
$env:ADMIN_PASSWORD = "choose-a-local-admin-password"
$env:SECRET_KEY = "choose-a-local-session-key"
docker compose up --build
```

- Portal: http://localhost:8000
- Status portal: http://localhost:8000/status (mobile number + password; the
  password is the applicant's date of birth as DDMMYYYY)
- Departmental login: http://localhost:8000/admin (user `admin`, password from
  `ADMIN_PASSWORD`)
- Local-only SMS gateway console (simulated telecom): http://localhost:8000/__gateway/ —
  OTPs and notifications appear here once "delivered" (1–4 s carrier latency).
  The gateway's inbox is also readable as JSON at
  `/__gateway/api/messages?to=<mobile>`.
- Local database: Postgres, loaded from `seed/seed.sql` on first boot. This
  snapshot is not safe for public deployment unless it has been reviewed and
  replaced with synthetic data.

## Deploying

The Render deployment Blueprint, production requirements, and remaining
account setup steps are documented in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
Do not use the local Compose stack for public hosting: it mounts the local seed
snapshot and runs the simulated SMS gateway.

## What the portal does

Citizen flow: mobile → OTP → personal details → address → bank details →
age-proof upload → preview and declaration → application number. A nightly
job (`scripts/deemed_approval.py`, via cron in the `scheduler` container)
deems approved any application still pending after the 15-day statutory SLA.

Rules enforced at submission, in `validate_application()` in `app/app.py`:
applicant is 60 years of age or above; required fields and an age-proof
document are present; the scheme window is open; and the mobile number holds
no other active (pending / approved / deemed-approved) application. A pending
application can be withdrawn from the status portal, after which the same
mobile may apply again.

Departmental users see a dashboard, list and filter applications, approve or
reject pending ones, and see the audit trail per application.

## Layout

```
app/          Flask application, templates, config, nightly job
seed/         seed.sql — local data snapshot; review before any public deploy
smsgw/        local-only simulated SMS gateway
```

## MCP Endpoints & Evaluation Dashboard

Sewa Setu exposes two RFC 9728 protected MCP HTTP endpoints:

- **Applicant MCP Endpoint:** `https://<host>/mcp/applicant` (Scope: `citizen`)
- **Officer MCP Endpoint:** `https://<host>/mcp/officer` (Scope: `officer`)
- **Protected Resource Metadata:** `https://<host>/.well-known/oauth-protected-resource`
- **Evaluation Dashboard:** `http://localhost:8000/eval-dashboard` (or `https://<host>/eval-dashboard`)

### How a Client Signs In

1. **Citizen Sign-In:**
   - Client initiates OAuth 2.1 PKCE authorization request to `/oauth/authorize?scope=citizen&resource=https://<host>/mcp/applicant`.
   - Citizen enters 10-digit mobile number on portal login page.
   - Portal sends the 6-digit OTP using the configured SMS provider. The
     simulated gateway is local-development-only and is disabled in production.
   - Client/User verifies OTP and approves consent.
   - Client exchanges authorization code for RS256 Bearer JWT token at `/oauth/token`.

2. **Officer Sign-In (Grader / Local Demo Credentials):**
   > [!NOTE]
   > Local/demo officer passwords are development-only. Production accounts
   > require unique passwords configured through the hosting provider.
   - Client initiates OAuth 2.1 PKCE authorization request to `/oauth/authorize?scope=officer&resource=https://<host>/mcp/officer`.
   - Officer logs in with departmental credentials:
     - Superadmin and block-officer accounts are provisioned with deployment secrets; do not share passwords in the repository.
   - Client receives Bearer JWT token with `aud = https://<host>/mcp/officer`.

### Database Schema & Migrations

For new deployments, `app/schema.sql` creates `applications.application_no` with a `UNIQUE` constraint.

For existing deployments, an idempotent migration script is provided:
```bash
python app/scripts/migrate_unique_application_no.py
```
This script safely checks for existing duplicates in the database without modifying or deleting records. If duplicate application numbers are found, it reports them and halts. If clean, it applies the `uq_applications_application_no` unique constraint.

### Pilot Block Configuration (`AGENT_BLOCKS`)

The AI applicant assistant pilot operates for the designated pilot block subset:
`AGENT_BLOCKS = ["Sonari", "Rajapara", "Dhemaji Pathar"]`.
Applicants residing outside these pilot blocks receive a friendly refusal directing them to apply via the main portal UI or local counter.

---

## Documentation Index

- **Phase 0 Audit Notes:** [/docs/ARCHITECTURE_NOTES.md](file:///d:/sewasetu-ai-handout/sewasetu-ai-handout/docs/ARCHITECTURE_NOTES.md)
- **Phase 1 Personas & Eval Plan:** [/evals/personas.md](file:///d:/sewasetu-ai-handout/sewasetu-ai-handout/evals/personas.md)
- **One-Page Design Note:** [/docs/DESIGN_NOTE.md](file:///d:/sewasetu-ai-handout/sewasetu-ai-handout/docs/DESIGN_NOTE.md)
- **3-Minute Loom Presentation Script:** [/docs/LOOM_SCRIPT.md](file:///d:/sewasetu-ai-handout/sewasetu-ai-handout/docs/LOOM_SCRIPT.md)
- **Changelog & Fixes:** [/CHANGELOG.md](file:///d:/sewasetu-ai-handout/sewasetu-ai-handout/CHANGELOG.md)
- **Evaluation Harness:** [/evals/eval_harness.py](file:///d:/sewasetu-ai-handout/sewasetu-ai-handout/evals/eval_harness.py)
- **Deployment preparation:** [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
