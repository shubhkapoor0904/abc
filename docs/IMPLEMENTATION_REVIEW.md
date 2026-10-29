# Sewa Setu — Prompt.txt Implementation Review

## Status: ✅ All Requirements Already Implemented

After a thorough code review of all files specified in `prompt.txt`, all six requirements are already correctly implemented.

## Requirement Checklist

### 1. Demo OTPs/credentials in dev mode only — VERIFIED ✅
- `DEV_MODE = os.environ.get("DEV_MODE", "").lower() in ("1", "true", "yes")` (app.py:62)
- NOT in docker-compose.yml or Dockerfile — off in production by default
- Dev OTP hint only shown in verify.html when `dev_mode=True`
- Dev credential hint in status_login.html only when `dev_mode=True`
- Never bypasses OTP verification — only shows hint via SMS gateway

### 2. Resend invalidates old OTP, cooldown, attempt limits, expiry — VERIFIED ✅
- issue_otp() (app.py:418): `UPDATE otps SET invalidated=TRUE WHERE mobile=%s AND invalidated=FALSE` before inserting new
- resend_otp() (app.py:634): enforces 60s cooldown, calls issue_otp(), flashes "The previous OTP is now invalid"
- verify_otp() (app.py:375): 3-attempt lockout, expiry at 300s, secrets.compare_digest()
- verify.html: countdown timer, disabled resend button during cooldown

### 3. Password reset no enumeration, credentials via SMS — VERIFIED ✅
- status_reset() (app.py:875): known mobile sends DOB DDMMYYYY via SMS
- Unknown mobile: shows identical generic message "If a registered application exists..."
- No observable difference between known/unknown mobile for attacker
- Reminder readable via /__gateway/ SMS inbox

### 4. Test coverage — VERIFIED ✅
TestOTPFlow (test_audit_fixes.py):
- test_verify_correct_otp_succeeds
- test_verify_expired_otp_fails
- test_verify_wrong_otp_increments_attempts
- test_verify_otp_locked_after_three_failures
- test_verify_already_invalidated_otp_fails
- test_issue_otp_invalidates_previous_otps
- test_resend_otp_cooldown_enforced
- test_resend_otp_allowed_after_cooldown

TestStatusReset (test_audit_fixes.py):
- test_reset_get_renders_form
- test_reset_rejects_invalid_mobile
- test_reset_sends_dob_reminder_sms
- test_reset_unknown_mobile_shows_generic_message

### 5. Run tests (run manually):

# Inside Docker:
docker compose up --build -d
docker compose exec app python -m pytest evals/test_audit_fixes.py -v

# Locally (with DB running):
cd D:\sewasetu-ai-handout\sewasetu-ai-handout
python -m pytest evals/test_audit_fixes.py -v
