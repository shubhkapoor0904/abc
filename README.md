# Sewa Setu — Old Age Pension Portal

Department of Social Welfare, Government of Purvanchal. Maintained in-house.

## Running

```
ADMIN_PASSWORD=pick-something docker compose up --build
```

- Portal: http://localhost:8000
- Status portal: http://localhost:8000/status (mobile number + password; the
  password is the applicant's date of birth as DDMMYYYY)
- Departmental login: http://localhost:8000/admin (user `admin`, password from
  `ADMIN_PASSWORD`)
- SMS gateway console (simulated telecom): http://localhost:8000/__gateway/ —
  OTPs and notifications appear here once "delivered" (1–4 s carrier latency).
  The gateway's inbox is also readable as JSON at
  `/__gateway/api/messages?to=<mobile>`.
- Database: Postgres, loaded from `seed/seed.sql` on first boot (~100k applications).

## Deploying on a server

Set `PUBLIC_BASE_URL` to the address people will use (for example
`https://sewasetu.example.in`). It is stamped into sign-in tokens and the discovery documents
described below, so a wrong value means other applications cannot find the sign-in page. Put
the portal behind HTTPS; some applications refuse to sign in over plain HTTP.

```
PUBLIC_BASE_URL=https://sewasetu.example.in ADMIN_PASSWORD=pick-something docker compose up --build -d
```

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
seed/         seed.sql — production data snapshot
smsgw/        simulated SMS gateway
```

## MCP Endpoints & Evaluation Dashboard

Sewa Setu exposes two RFC 9728 protected MCP HTTP endpoints:

- **Applicant MCP Endpoint:** `https://<host>/mcp/applicant` (Scope: `citizen`)
- **Officer MCP Endpoint:** `https://<host>/mcp/officer` (Scope: `officer`)
- **Protected Resource Metadata:** `https://<host>/.well-known/oauth-protected-resource`
- **Public Evaluation Dashboard:** `http://localhost:8000/eval-dashboard` (or `https://<host>/eval-dashboard`)

### How a Client Signs In

1. **Citizen Sign-In:**
   - Client initiates OAuth 2.1 PKCE authorization request to `/oauth/authorize?scope=citizen&resource=https://<host>/mcp/applicant`.
   - Citizen enters 10-digit mobile number on portal login page.
   - Portal dispatches 6-digit OTP via SMS gateway console (`/__gateway/api/messages?to=<mobile>`).
   - Client/User verifies OTP and approves consent.
   - Client exchanges authorization code for RS256 Bearer JWT token at `/oauth/token`.

2. **Officer Sign-In (Grader / Local Demo Credentials):**
   > [!NOTE]
   > The usernames and passwords below are seeded local development/grader defaults for local demonstration and evaluation only. In production environments, passwords must be provisioned via strong, unique credentials and environment variables (`ADMIN_PASSWORD`).
   - Client initiates OAuth 2.1 PKCE authorization request to `/oauth/authorize?scope=officer&resource=https://<host>/mcp/officer`.
   - Officer logs in with departmental credentials:
     - **Superadmin:** Username: `admin` / Password: `${ADMIN_PASSWORD}` (or `admin123` in local demo)
     - **Sonari Block Officer:** Username: `officer_sonari` / Password: `officer123`
     - **Rajapara Block Officer:** Username: `officer_rajapara` / Password: `officer123`
     - **Dhemaji Pathar Block Officer:** Username: `officer_dhemaji` / Password: `officer123`
     - **Borgaon Block Officer:** Username: `officer_borgaon` / Password: `officer123`
     - **Namti Block Officer:** Username: `officer_namti` / Password: `officer123`
     - **Khelua Block Officer:** Username: `officer_khelua` / Password: `officer123`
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

