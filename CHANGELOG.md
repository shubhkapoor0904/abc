# CHANGELOG — Sewa Setu Assistant

All notable changes, evaluation findings, and bug fixes for Sewa Setu are documented in this file.

---

### [1.0.0] - 2026-10-07

#### Findings & Fixes ("eval found X, so I changed Y")

- **eval found** deemed approval nightly job was using `datetime.now()` container local time causing timezone drift against IST date calculations, **so I changed** `app/scripts/deemed_approval.py` to use `now_ist()` (Indian Standard Time `Asia/Kolkata`) consistently across all queries and audit timestamps.
- **eval found** rejection reasons were not stored in the database or displayed on the status portal for citizens, **so I changed** `applications` schema to add `reason_code` (VARCHAR) and `reason_text` (TEXT) columns, updated `decide_application()` to record them, and updated `/application/<id>` view template to display rejection explanations to applicants.
- **eval found** single superuser `admin` had no block scoping allowing cross-block approvals, **so I changed** `schema.sql` to add `officer_users` table with block assignments (`officer_sonari`, `officer_rajapara`, etc.), and enforced block scoping in both the Officer UI and Officer MCP `get_queue` / `get_case` / `decide_case` tools.
- **eval found** file uploads relied solely on extension checks allowing potential path traversal and fake extension uploads, **so I changed** `upload()` and `attach_age_proof` to use `werkzeug.utils.secure_filename` and added binary magic-byte validation (`verify_file_magic`) for PDF, JPEG, and PNG files.
- **eval found** static training memory caused LLMs to guess pension scheme facts (amount, deadline, SLA), **so I changed** `get_scheme_info()` MCP tool to read `amount=250`, `min_age=60`, `sla_days=15`, `scheme_deadline`, and `blocks` dynamically from `app.ini` and instructed the assistant to always query the tool.
- **eval found** OTP verification lacked brute force attempt limits and rate limiting, **so I changed** `otps` table to track attempt counts and invalidated state, locking out OTP verification after 3 consecutive failures.
- **eval found** applicants could attempt to submit drafts without confirming read-back summaries, **so I changed** `review_application()` to generate a content-bound `confirmation_token` hash required by `submit_application()`.

---
