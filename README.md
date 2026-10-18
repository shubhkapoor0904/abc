# Sewa Setu

Sewa Setu is a local Docker-based Old Age Pension portal for demo and evaluation. It includes the citizen portal, department admin portal, scheduler, simulated SMS gateway, MCP endpoints, and evaluation dashboard.

Important: this repo is for local, in-person evaluation only. It does not claim a public deployment or a live internet-accessible MCP service.

## Prerequisites

- Git
- Docker Desktop installed and running
- A working Docker Compose installation
- Sufficient local disk space for PostgreSQL and the app

## Clone and configure

```powershell
git clone https://github.com/shubhkapoor0904/sewasetu-assistant.git
Set-Location "sewasetu-assistant"
Copy-Item .env.example .env
notepad .env
```

Replace the example values with your own local credentials and save the file as `.env` (not `.env.txt`). The values are local-development-only and not production secrets.

- `POSTGRES_PASSWORD` configures the database password during fresh PostgreSQL initialization.
- `ADMIN_PASSWORD` controls the departmental admin login used by the existing application code.
- `SECRET_KEY` must be a private random secret for Flask session security.
- `DEV_MODE=true` enables the local development behavior used by the Compose stack.

A fresh clone should have a local `.env` file. If a tracked `.env` already exists in a different clone or branch, review it before changing repo history.

## Start the application

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

If startup fails, inspect logs with:

```powershell
docker compose logs --tail=100 app db scheduler smsgw
```

## Local application URLs

After the stack is running, use these local endpoints:

- Citizen status portal: http://localhost:8000/status
- Department admin portal: http://localhost:8000/admin
- Evaluation dashboard: http://localhost:8000/eval-dashboard
- Health check: http://localhost:8000/healthz
- Simulated SMS gateway: http://localhost:8000/__gateway/
- Applicant MCP endpoint: http://localhost:8000/mcp/applicant
- Officer MCP endpoint: http://localhost:8000/mcp/officer

The browser UI routes return HTML pages. The MCP routes are Streamable HTTP JSON-RPC endpoints and are expected to reject a browser GET with HTTP 405; that is not an MCP failure by itself. Use an MCP client such as the evaluation harness or an OAuth-capable client to test the POST flow.

## Shutdown

```powershell
docker compose stop
```

This stops services without deleting the Docker volumes that contain the PostgreSQL data.

Do not use `docker compose down -v` for the normal local workflow.

## Database initialization and seed data

The stack uses PostgreSQL with a normal portal database named `sewasetu` and an isolated evaluation database named `sewasetu_eval`.

Fresh container startup initializes the schema with `app/schema.sql` and then runs `app/scripts/init_database.py`, which creates `sewasetu_eval` and ensures the application schema exists in both databases. The script is intentionally idempotent and does not drop or rewrite existing initialized volumes.

- The app does not automatically change a password stored in an already-initialized PostgreSQL volume.
- If an existing database volume has a password different from the value in `.env`, the safe path is to stop the app, inspect the current Postgres password in the volume, and then update the runtime environment or restore the correct local credentials manually. Do not run destructive reset commands.
- The `seed/seed.sql` file is a local data snapshot and may contain sensitive records. It is not a public dataset and should not be redistributed outside the approved evaluation context. If the authorized dataset is absent, place the provided file in `seed/seed.sql` before starting the database. Without the approved seed file, a full fresh-clone dataset cannot be re-created from the public repo alone.

## Local workflow notes

The portal uses the local simulated SMS gateway for OTPs and notifications. This is intentional for a private local setup and not a public SMS integration.

The public deployment requirement remains separate from the local Docker demo. Local `localhost` URLs are not public MCP endpoints and should not be described as publicly reachable services.

## Documentation index

- `docs/ARCHITECTURE_NOTES.md`
- `docs/DESIGN_NOTE.md`
- `docs/LOOM_SCRIPT.md`
- `docs/IMPLEMENTATION_REVIEW.md`
- `CHANGELOG.md`
- `evals/eval_harness.py`
- `evals/personas.md`
