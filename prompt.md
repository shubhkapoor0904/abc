# SEWA SETU: MAKE MCP SERVERS AND EVALUATION DASHBOARD WORK

Take ownership of completing and verifying the existing Sewa Setu MCP integration and evaluation dashboard.

Repository:
`D:\sewasetu-ai-handout\sewasetu-ai-handout`

Existing production Vercel project:
`sewasetu-assistant-app`

Existing production URL:
`https://sewasetu-assistant-app-eta.vercel.app`

Existing Neon project and databases:
- `sewasetu` = operational database
- `sewasetu_eval` = evaluation database

## NON-NEGOTIABLE SCOPE

Do not introduce new infrastructure.

Do not migrate hosting providers.
Do not create another Neon project.
Do not introduce another database provider.
Do not implement document storage.
Do not redesign the application.
Do not rewrite working Flask workflows.
Do not change the existing Vercel project or stable deployment URL.
Do not expose, print, or commit secrets.
Do not modify `prompt.md`.
Do not force-push or rewrite Git history.
Do not deploy until local verification is complete and deployment is explicitly authorized.

Reuse the existing infrastructure and implementation.

# PART 1: FIX AND VERIFY BOTH MCP SERVERS

Inspect:
- `app/mcp_server.py`
- `app/oauth.py`
- `app/app.py`
- `app/database.py`
- Existing MCP-related tests
- Existing authentication and role definitions

The two MCP endpoints are:

Applicant:
`/mcp/applicant`

Officer:
`/mcp/officer`

Expected server identities:
- `sewasetu-applicant-mcp`
- `sewasetu-officer-mcp`

Protocol version currently expected:
`2025-11-25`

## Requirements

1. Both MCP endpoints must initialize correctly using Streamable HTTP.
2. Both must respond correctly to `tools/list`.
3. Tool schemas must be valid and accurately describe their inputs and outputs.
4. Tool calls must execute actual application functionality, not merely return placeholder responses.
5. Authentication must work with the existing JWT/OAuth implementation.
6. Token verification must work across separate serverless requests and instances.
7. Revoked or expired tokens must be rejected.
8. Applicant tools must enforce applicant ownership.
9. Officer tools must enforce officer authorization.
10. Applicant credentials must never authorize officer-only operations.
11. Officer credentials must not bypass application-level permissions.
12. Errors must be structured, safe and useful.
13. Never expose secrets, database connection strings or sensitive applicant data in errors.

Investigate whether the current authentication design is compatible with MCP's HTTP authentication flow. Fix the actual incompatibility rather than weakening authentication.

Do not interpret an unauthenticated HTTP 401 as an MCP failure. Test authenticated requests.

## MCP test matrix

Create automated tests for:

- Applicant initialize.
- Officer initialize.
- Both tools/list responses.
- Valid applicant token.
- Valid officer token.
- Expired token.
- Invalid token.
- Revoked token.
- Applicant accessing their own application.
- Applicant attempting to access another applicant's application.
- Applicant attempting officer-only tools.
- Officer performing authorized operations.
- Officer attempting unauthorized operations.
- Multiple independent HTTP requests using the same valid token.
- Malformed JSON-RPC requests.
- Unsupported protocol versions.

Use synthetic identities and mock or isolated databases for regression tests.

Also test the actual deployed endpoints using legitimate credentials through a secure execution environment. Never print credentials or tokens.

# PART 2: FIX THE EVALUATION PIPELINE

Inspect:
- `evals/eval_harness.py`
- `evals/test_audit_fixes.py`
- `app/database.py`
- `app/app.py`
- `/eval-dashboard`
- Evaluation database initialization and schema.
- All evaluation result persistence and dashboard queries.

There are two separate databases:

Operational:
`sewasetu`

Evaluation:
`sewasetu_eval`

This separation is mandatory.

## Critical issue to investigate

Previously, `ensure_eval_db()` in the evaluation harness appeared to use:

`portal.get_db()`

This may incorrectly route evaluation initialization or writes to the operational database.

Verify every database call in the evaluation pipeline.

Use `get_eval_db()` for:
- Evaluation schema initialization.
- Evaluation runs.
- Scenario results.
- Persona results.
- Evaluation history.
- Evaluation dashboard queries.

Use `get_db()` only for operational application data.

Do not assume the issue is fixed. Trace the complete database flow and correct it.

## Dashboard requirements

The dashboard at:

`/eval-dashboard`

must display actual persisted evaluation results from `sewasetu_eval`.

It must show:

- Total evaluation runs.
- Latest run timestamp.
- Overall pass rate.
- Total scenarios.
- Passed scenarios.
- Failed scenarios.
- Persona-level results.
- Category-level results.
- Historical evaluation runs.
- Individual scenario failures and useful failure explanations.

Requirements:

1. Empty database must display a genuine empty state, not fabricated history.
2. Missing results must show N/A or zero appropriately.
3. Pass rate must be calculated from actual scenario results.
4. Historical runs must come from persisted database records.
5. Refreshing the page must preserve the results.
6. A failed evaluation must be visible, not silently omitted.
7. Dashboard must never display hardcoded demo results as real results.
8. Dashboard must not query the operational database for evaluation metrics.
9. Database errors must be handled without exposing sensitive configuration.
10. Existing UI should be retained unless a change is necessary to make the data accurate.

## Evaluation harness requirements

Preserve the existing 10 persona scenarios unless code inspection establishes a genuine defect.

Ensure:
- Every run receives a unique identifier.
- Each scenario result is persisted.
- Persona and category are correctly associated.
- Failed scenarios persist failure information.
- Run status and completion timestamps are accurate.
- Partial runs are distinguishable from completed runs.
- Dashboard calculations match the persisted records.

Avoid running the evaluation harness against production until database isolation and the execution method have been verified.

Never use `seed/seed.sql` against production.

# PART 3: TEST THE COMPLETE SYSTEM

Run:

`pytest evals -q`

Run any additional MCP-specific tests.

Run:

`python -m py_compile app/app.py app/mcp_server.py app/oauth.py app/database.py evals/eval_harness.py`

Run:

`docker compose config --quiet`

Run:

`git diff --check`

Do not stop at passing unit tests.

Demonstrate this complete flow using an isolated test database:

1. Initialize both MCP servers.
2. Authenticate an applicant.
3. List available applicant tools.
4. Execute a valid applicant operation.
5. Verify applicant ownership enforcement.
6. Authenticate an officer.
7. List available officer tools.
8. Execute an authorized officer operation.
9. Verify role boundaries.
10. Execute the evaluation harness.
11. Persist the results in `sewasetu_eval`.
12. Load `/eval-dashboard`.
13. Verify that the dashboard numbers match the actual database records.
14. Refresh the dashboard and confirm the results remain visible.

# PART 4: PRODUCTION VERIFICATION

The existing Vercel and Neon resources are already provisioned.

Do not recreate them.

Inspect the existing production deployment and configuration without exposing secret values.

Determine whether:
- Both MCP routes are deployed.
- The production database configuration points to the intended databases.
- The evaluation dashboard reads from `sewasetu_eval`.
- JWT verification and revocation work in production.
- MCP authentication works across independent production requests.

If credentials are unavailable, state precisely which production checks remain blocked.

Do not claim authenticated production MCP functionality merely because unauthenticated requests return 401.

Do not claim the dashboard works merely because it returns HTTP 200.

Do not execute destructive or write-heavy tests against production.

# PART 5: FINAL REPORT

Give me a concise but evidence-based report with these headings:

1. MCP applicant server: implemented and tested.
2. MCP officer server: implemented and tested.
3. Authentication and authorization: verified / not verified.
4. Evaluation database routing: exact corrected flow.
5. Evaluation harness: actual test results.
6. Evaluation dashboard: actual metrics and data source.
7. Production verification: exact checks completed.
8. Remaining blockers.
9. Files changed.
10. Git status and recommended commit breakdown.

Clearly distinguish:
- IMPLEMENTED
- TESTED LOCALLY
- VERIFIED IN PRODUCTION
- BLOCKED

Do not say everything works unless the complete flow has actually passed.

The goal is a working applicant MCP, a working officer MCP, and a dashboard that accurately reports real evaluation results using the existing deployment and databases.