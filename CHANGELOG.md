# CHANGELOG — Sewa Setu Assistant

All notable changes, evaluation findings, and bug fixes for Sewa Setu are documented in this file.

---

### [1.0.1] - 2026-10-16

#### Fixes

- **security fix** `verify_otp()` did not invalidate the OTP after a successful match, allowing replay of the same 6-digit code within its 5-minute validity window. Fixed by issuing `UPDATE otps SET invalidated = TRUE WHERE id = %s` immediately after `secrets.compare_digest()` succeeds. All existing `TestOTPFlow` tests pass; the mock infrastructure handles the additional `execute` and `commit` calls transparently.

---


### [1.0.0] - 2026-10-07

#### Findings & Fixes ("eval found X, so I changed Y")

- **eval found** deemed approval nightly job was using `datetime.now()` container local time causing timezone drift against IST date calculations, **so I changed** `app/scripts/deemed_approval.py` to use `now_ist()` (Indian Standard Time `Asia/Kolkata`) consistently across all queries and audit timestamps.
- **eval found** rejection reasons were not stored in the database or displayed on the status portal for citizens, **so I changed** `applications` schema to add `reason_code` (VARCHAR) and `reason_text` (TEXT) columns, updated `decide_application()` to record them, and updated `/application/<id>` view template to display rejection explanations to applicants.
- **eval found** single superuser `admin` had no block scoping allowing cross-block approvals, **so I changed** `schema.sql` to add `officer_users` table with block assignments (`officer_sonari`, `officer_rajapara`, etc.), and enforced block scoping in both the Officer UI and Officer MCP `get_queue` / `get_case` / `decide_case` tools.
- **eval found** file uploads relied solely on extension checks allowing potential path traversal and fake extension uploads, **so I changed** `upload()` and `attach_age_proof` to use `werkzeug.utils.secure_filename` and added binary magic-byte validation (`verify_file_magic`) for PDF, JPEG, and PNG files.
- **eval found** static training memory caused LLMs to guess pension scheme facts (amount, deadline, SLA), **so I changed** `get_scheme_info()` MCP tool to read `amount=250`, `min_age=60`, `sla_days=15`, `scheme_deadline`, and `blocks` dynamically from `app.ini` and instructed the assistant to always query the tool.
- **eval found** OTP verification lacked brute force attempt limits and rate limiting, **so I changed** `otps` table to track attempt counts and invalidated state, locking out OTP verification after 3 consecutive failures.
- **eval found** potential application number collisions during concurrent or high-volume submissions caused uncaught unique constraint crashes, **so I changed** `new_application_no()` to generate cryptographically unpredictable numbers with 8 random digits and updated `create_application()` to handle `23505` uniqueness violations with bounded retries (5 attempts) and PostgreSQL transaction savepoint rollbacks (`ROLLBACK TO SAVEPOINT create_app_savepoint`).
- **eval found** existing installations lacked an idempotent schema migration tool for unique application numbers, **so I added** `app/scripts/migrate_unique_application_no.py` which safely detects any duplicate rows, aborts with clear diagnostic reporting without deleting production records, and applies `uq_applications_application_no` if clean.
- **eval found** file upload verification in `verify_file_magic()` only checked opening signatures allowing truncated images and extension disguising, **so I changed** validation to require valid header and footer binary markers (`\xff\xd8` and `\xff\xd9` for JPEG, `\x89PNG` and `IEND` for PNG, `%PDF-` and `%%EOF` for PDF), enforced file size boundaries (30B - 5MB), and blocked MIME/extension disguising.
- **eval found** upload tokens had unbounded lifetimes and filenames could contain traversal sequences, **so I changed** `upload` and `upload_mcp` routes to enforce a 15-minute token expiry, sanitize filenames, and assert that storage paths reside strictly within `UPLOAD_DIR`.
- **eval found** evaluation test fixtures used a truncated 24-byte JPEG prefix string (`/9j/4AAQSkZJRgABAQAAAQABAAD/2wBD`), **so I changed** `evals/eval_harness.py` to use genuine, small, deterministic binary test fixtures for JPEG, PNG, and PDF (`VALID_JPEG_B64`, `VALID_PNG_B64`, `VALID_PDF_B64`) with automatic temporary file cleanup.
- **eval found** OAuth session revocation query in `mcp_server.py` checked all historical revocations indefinitely locking out users after any logout, **so I changed** `verify_mcp_auth()` to strictly compare `revoked_at >= to_timestamp(token_iat)`.
- **eval found** officer block scoping was enforced on MCP tools but lacked validation in the Flask administrative web interface, **so I changed** `admin_view` and `_admin_decide` in `app/app.py` to abort with HTTP 403 if an officer attempts to view or decide applications outside their assigned block.
- **eval found** evaluation executions could run against non-isolated databases if misconfigured, **so I added** `ensure_eval_db()` in `evals/eval_harness.py` aborting immediately if the database is anything other than `sewasetu_eval`, and hardened `/eval-dashboard` to query `sewasetu_eval` in read-only mode without destructive on-demand executions.
- **eval found** Docker build context included large non-runtime assets (`seed/`, audio notes, git history), **so I added** `.dockerignore` at repository root to optimize build performance and context isolation.

---
