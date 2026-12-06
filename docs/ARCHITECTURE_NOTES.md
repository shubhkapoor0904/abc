# Phase 0: Architecture Notes & Code Base Audit

**Date:** 2026-10-07  
**Project:** Sewa Setu Assistant (Old Age Pension Portal & MCP Integration)

---

## 1. Core Rule Layer & Validation Scope

The portal functions as the single system of record for the Sewa Setu Old Age Pension Scheme.
Every submission channel (Web UI, Applicant MCP, or Batch import) must execute through the exact same validation and creation pipeline to prevent rule drift.

### Scheme Validation Rules (`validate_application`):
- **Applicant Name:** Required, sanitized, whitespace trimmed, max length 100.
- **Village:** Required, whitespace trimmed, max length 100.
- **Block:** Required. Must be one of the 6 official blocks: `Sonari`, `Rajapara`, `Dhemaji Pathar`, `Borgaon`, `Namti`, `Khelua`.
- **Bank Account Number:** Required. Must contain 9 to 18 digits (`\d{9,18}`).
- **IFSC Code:** Required. Format must match `[A-Z]{4}0[A-Z0-9]{6}` (11 characters).
- **Date of Birth & Age:** Must be formatted as `DD/MM/YYYY`. Age calculated against `now_ist().date()` on TODAY (2026-10-07 IST). Age must be **>= 60 years**.
- **Age Proof Document:** Required (`doc_path` non-empty).
- **Scheme Window:** `now_ist()` must be <= `SCHEME_DEADLINE` (defaults to `2027-03-31 23:59 IST`; configurable with `SCHEME_DEADLINE`).
- **Active Application Limit:** Max 1 active application (`PENDING`, `APPROVED`, `DEEMED_APPROVED`) per mobile number. `WITHDRAWN` and `REJECTED` applications do not block fresh applications.

---

## 2. Refactoring `handle_submission()` -> Shared `submit_application_for()`

Currently, `handle_submission()` in `app/app.py` handles active application checking, validation, creation, audit logging, session cleanup, and SMS acknowledgment dispatch.

### Refactored Specification:
Create a single shared entry point:
```python
def submit_application_for(mobile, data, doc_path, channel="web"):
    """
    Unified application submission function for Web UI and Applicant MCP.
    Returns (success: bool, app_no_or_errors, app_id).
    """
```
- Performs advisory lock on `mobile` to prevent concurrent double-submits.
- Verifies scheme window open.
- Checks active application using `active_application(cur, mobile)`.
- Calls `validate_application(data, doc_path)`.
- Executes `create_application(cur, mobile, cleaned)`.
- Writes audit log entry with `action='SUBMIT'` and `actor='applicant:<mobile>'`, recording `channel` in note or metadata.
- Sends SMS notification containing application number and tracking credentials.

---

## 3. OAuth 2.1 Authorization Server & Token Validation

The portal acts as an RFC 8414 compliant OAuth 2.1 Authorization Server:
- **Endpoints:**
  - Metadata: `/.well-known/oauth-authorization-server`
  - Discovery JWKS: `/.well-known/jwks.json`
  - Registration: `/oauth/register` (DCR) or CIMD URLs
  - Authorize: `/oauth/authorize` (PKCE S256 required)
  - Token: `/oauth/token` (authorization_code, refresh_token rotation)
  - Revoke: `/oauth/revoke` (RFC 7009)
- **Token Characteristics:**
  - RS256 JWTs signed by portal RSA private key.
  - `iss` = `PUBLIC_BASE_URL` (e.g., `https://<host>`).
  - `aud` = Canonical MCP endpoint URL (e.g., `https://<host>/mcp/applicant` or `https://<host>/mcp/officer`). Tokens minted for one endpoint MUST be rejected by the other (audience mismatch).
  - Scope `citizen`: Subject `citizen:<mobile>`, 2-hour hard session ceiling, 20-minute access token.
  - Scope `officer`: Subject `officer:<username>`, 8-hour hard session ceiling, 30-minute access token.
  - Program Tokens: Long-lived officer tokens issued at `/admin/tokens`. Program tokens on citizen endpoint are rejected.
- **Grant & Session Revocation Verification:**
  - Token verification must check active status against `oauth_refresh_tokens` or revocation grants table to ensure revoked sessions cannot be reused even within token TTL.

---

## 4. Officer Scoping & Unified Decision Engine

### Problems Identified:
1. The baseline portal only contained a single superuser (`admin`), without block assignment.
2. Officers had no block scoping; any admin could see and decide all cases.
3. Decision logic was inline in `_admin_decide()` without uniform reason tracking.

### Architecture Enhancement:
1. **Officer Accounts (`officer_users` table):**
   ```sql
   CREATE TABLE IF NOT EXISTS officer_users (
       id SERIAL PRIMARY KEY,
       username VARCHAR(50) UNIQUE NOT NULL,
       password_hash VARCHAR(80) NOT NULL,
       full_name VARCHAR(100) NOT NULL,
       block VARCHAR(50), -- NULL for superuser admin
       role VARCHAR(20) DEFAULT 'OFFICER', -- OFFICER | SUPERADMIN
       created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
   );
   ```
2. **Seed Officer Accounts:**
   - `officer_sonari` -> Block `Sonari`
   - `officer_rajapara` -> Block `Rajapara`
   - `officer_dhemaji` -> Block `Dhemaji Pathar`
   - `officer_borgaon` -> Block `Borgaon`
   - `officer_namti` -> Block `Namti`
   - `officer_khelua` -> Block `Khelua`
   - `admin` -> Superadmin (access to all blocks)
3. **Unified Decision Function (`decide_application`):**
   ```python
   def decide_application(app_id, new_status, reason_code, reason_text, actor, channel="web"):
       """
       Approve or reject a PENDING application atomically.
       Atomic SQL: UPDATE applications SET status=%s, decided_at=%s, decided_by=%s, reason_code=%s, reason_text=%s
                  WHERE id=%s AND status='PENDING'
       """
   ```

---

## 5. Rejection Reason & Status Portal Enhancements

- **Database Migration:**
  - Added `reason_code` VARCHAR(50) and `reason_text` TEXT to `applications` table.
- **Reason Standard Codes:**
  - `UNDER_AGE`: Applicant is under 60 years of age.
  - `MISSING_DOC`: Age proof document missing or illegible.
  - `INVALID_BANK`: Bank account or IFSC code invalid.
  - `DUPLICATE_CLAIM`: Active application already exists.
  - `OUTSIDE_PILOT`: Block not covered in pilot scheme.
  - `OTHER`: Custom officer explanation.
- **Status Portal & Audit Trail:**
  - Status portal (`/application/<id>`) renders `reason_code` and `reason_text` for rejected applications so citizens get complete clarity.
  - Audit trail logs `action='REJECTED'`, `actor`, and note formatted as `[code] text`.

---

## 6. Deemed Approval Nightly Job Audit

- **Script:** `app/scripts/deemed_approval.py`
- **Rule:** Any application in status `PENDING` with `submitted_at` older than 15 days (`SLA_DAYS = 15`) is updated to `DEEMED_APPROVED` with `decided_by = 'RTPS-AUTO'`.
- **Observed Defect:** Script used `datetime.now()` (container OS time zone) instead of Indian Standard Time (`now_ist()`). If the container runs in UTC, `submitted_at` comparisons can drift by 5.5 hours.
- **Fix:** Update `deemed_approval.py` to use `now_ist()` consistently across all queries and timestamps.

---

## 7. Upload Validation & Security Safeguards

- **Baseline Flaws:**
  - File extension check only (`pdf`, `jpg`, `png`).
  - Stored path used raw uploaded filename: `os.path.join(UPLOAD_DIR, "%s_%s" % (mobile, filename))` -> vulnerability to path traversal.
  - No file content / magic bytes verification.
- **Safeguards Implemented:**
  - **Filename Sanitization:** Use `werkzeug.utils.secure_filename` or explicit regex stripping (`[^a-zA-Z0-9._-]`).
  - **Magic Byte Verification:**
    - PDF: Begins with `b"%PDF-"`
    - PNG: Begins with `b"\x89PNG\r\n\x1a\n"`
    - JPEG: Begins with `b"\xff\xd8\xff"`
  - **Size Limit:** Max 5 MB (`5 * 1024 * 1024` bytes).
  - **MCP Upload Link:** Support base64 upload AND generation of short-lived tokenized upload URLs for mobile web upload.

---

## 8. OTP Rate Limiting & Security Defenses

- **Baseline Flaws:**
  - 6-digit OTP stored in `otps` table.
  - No attempt limit (vulnerable to brute-force enumerations).
  - No resend rate limit (vulnerable to SMS spam/exhaustion).
- **Security Controls:**
  - **Attempt Limit:** Max 3 incorrect OTP entries per mobile within 5 minutes. After 3 failures, OTP is invalidated.
  - **Resend Cooldown & Limit:** Minimum 60 seconds between resends, max 3 OTP requests per mobile per hour.

---

## 9. Pension Scheme Configuration Update

- Added `amount = 250` under `[pension]` section in `app/config/app.ini`.
- `get_scheme_info()` MCP tool reads all parameters (`min_age=60`, `sla_days=15`, `amount=250`, `scheme_deadline`, `blocks`) directly from configuration.

---

## 10. Status Portal Auth Vulnerability Note

- **Observed Issue:** Status portal password is applicant's Date of Birth formatted as `DDMMYYYY`. This is easily guessable.
- **Policy Compliance:** The MCP Assistant MUST NEVER request, store, or output this DOB password to users. The agent relies strictly on OAuth 2.1 PKCE bearer tokens (`sub: citizen:<mobile>`).

---

## 11. Seed Database Profile & Anomalies Report

Profiling analysis of `seed/seed.sql` (~100,000 application records):

| Anomaly / Metric | Finding / Count | Description & Handling Strategy |
| :--- | :--- | :--- |
| **Total Applications** | ~100,000 | Snapshot of historical & live data. |
| **Pending > 15 Days** | Identified | Applications submitted >15 days ago remaining `PENDING`. Nightly deemed approval job must process these. |
| **Under-60 DOBs** | Present | Historical rows with age < 60 at submission date. Officer MCP must flag `UNDER_AGE` warning. |
| **Missing Proof Documents** | Present | Records with empty `doc_path`. Officer MCP must flag `MISSING_DOC` flag. |
| **Outside Valid Blocks** | Present | Rows with block names outside official `BLOCKS`. Officer MCP must flag block mismatch. |
| **Duplicate Mobiles** | Present | Multiple applications associated with a single mobile number (e.g. historical rejected/withdrawn + active). |
| **Duplicate Bank Accounts** | Present | Multiple distinct applicants sharing the exact same bank account number. Flagged as `DUPLICATE_BANK` anomaly for officer review. |
| **Status Values** | `PENDING`, `APPROVED`, `DEEMED_APPROVED`, `REJECTED`, `WITHDRAWN` | Standardized state set. |
| **`decided_by` Actors** | `admin`, `RTPS-AUTO`, `APPLICANT` | Expanded to include per-officer usernames (`officer_sonari`, etc.). |

---
