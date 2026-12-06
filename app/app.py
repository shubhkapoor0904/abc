# -*- coding: utf-8 -*-
"""
Sewa Setu - Old Age Pension Portal
Government of Purvanchal, Department of Social Welfare

Developed by: Netlink Infosolutions Pvt Ltd (2023)
Maintained in-house since 02/2026.
"""

import os
import io
import re
import random
import secrets
import hashlib
import hmac
import configparser
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

IST = ZoneInfo("Asia/Kolkata")


def now_ist():
    """The portal's clock is Indian Standard Time regardless of where the server runs."""
    return datetime.now(IST).replace(tzinfo=None)

import requests
import psycopg2
import database
from flask import (Flask, request, session, redirect, url_for, render_template,
                   flash, send_file, abort, jsonify)
from fpdf import FPDF

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

config = configparser.ConfigParser()
config.read(os.path.join(BASE_DIR, "config", "app.ini"))

APP_ENV = os.environ.get("APP_ENV", "development").lower()
APP_COMPONENT = os.environ.get("APP_COMPONENT", "web").lower()
DEV_MODE = os.environ.get("DEV_MODE", "").lower() in ("1", "true", "yes")
DEMO_AUTH_ENABLED = os.environ.get("DEMO_AUTH_ENABLED", "").lower() == "true"
DEMO_ALLOWED_MOBILES = frozenset(
    value.strip()
    for value in os.environ.get(
        "DEMO_ALLOWED_MOBILES", "0000000001,0000000002,0000000003"
    ).split(",")
    if value.strip()
)
DEMO_OTP_CODE = os.environ.get("DEMO_OTP_CODE", "")
SMS_PROVIDER = os.environ.get(
    "SMS_PROVIDER", "gateway" if DEV_MODE else "unconfigured"
).lower()
UPLOAD_STORAGE_MODE = os.environ.get(
    "UPLOAD_STORAGE_MODE",
    "validation_only" if APP_ENV == "demo" else "local",
).lower()
_evaluation_sms_suppressed = ContextVar("evaluation_sms_suppressed", default=False)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or config.get("app", "secret_key")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=APP_ENV in ("production", "demo"),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024 + 64 * 1024,
)
# Two hours: elderly applicants fill the form slowly; the draft lives in the session.
app.config["PERMANENT_SESSION_LIFETIME"] = 7200

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

# An applicant may hold at most one application in these states at a time.
# WITHDRAWN and REJECTED applications do not block a fresh application.
ACTIVE_STATUSES = ("PENDING", "APPROVED", "DEEMED_APPROVED")

SMS_GATEWAY_URL = os.environ.get(
    "SMS_GATEWAY_URL", config.get("app", "sms_gateway_url")
)
OTP_VALIDITY_SECONDS = config.getint("app", "otp_validity_seconds")
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", config.get("app", "upload_dir"))
SCHEME_DEADLINE = datetime.strptime(
    os.environ.get("SCHEME_DEADLINE", config.get("pension", "scheme_deadline")),
    "%Y-%m-%d %H:%M",
)
MIN_AGE = config.getint("pension", "min_age")
SLA_DAYS = config.getint("pension", "sla_days")

BLOCKS = ["Sonari", "Rajapara", "Dhemaji Pathar", "Borgaon", "Namti", "Khelua"]
SYNTHETIC_DEMO_MOBILES = frozenset({
    "0000000001", "0000000002", "0000000003",
})

def validate_runtime_configuration():
    env = os.environ
    app_env = env.get("APP_ENV", "development").lower()
    app_component = env.get("APP_COMPONENT", "web").lower()
    demo_auth_enabled = env.get("DEMO_AUTH_ENABLED", "").lower() == "true"

    if app_env == "production":
        if demo_auth_enabled:
            raise RuntimeError("Demo authentication cannot be enabled in production.")
        required = [
            "DATABASE_URL",
            "SECRET_KEY",
            "CRON_SECRET",
            "TWILIO_ACCOUNT_SID",
            "TWILIO_AUTH_TOKEN",
            "TWILIO_FROM_NUMBER",
        ]
        if app_component != "scheduler":
            required.extend((
                "EVAL_DATABASE_URL",
                "ADMIN_PASSWORD",
                "OFFICER_SONARI_PASSWORD",
                "OFFICER_RAJAPARA_PASSWORD",
                "OFFICER_DHEMAJI_PASSWORD",
                "OFFICER_BORGAON_PASSWORD",
                "OFFICER_NAMTI_PASSWORD",
                "OFFICER_KHELUA_PASSWORD",
            ))
        missing = [name for name in required if not env.get(name)]
        if missing:
            raise RuntimeError(
                "Missing required production environment variables: "
                + ", ".join(missing)
            )
        if len(env["SECRET_KEY"]) < 32 or len(env["CRON_SECRET"]) < 32:
            raise RuntimeError(
                "Production SECRET_KEY and CRON_SECRET must be at least 32 characters."
            )
        if app_component != "scheduler" and any(
            len(env[name]) < 12
            for name in (
                "ADMIN_PASSWORD", "OFFICER_SONARI_PASSWORD",
                "OFFICER_RAJAPARA_PASSWORD", "OFFICER_DHEMAJI_PASSWORD",
                "OFFICER_BORGAON_PASSWORD", "OFFICER_NAMTI_PASSWORD",
                "OFFICER_KHELUA_PASSWORD",
            )
        ):
            raise RuntimeError(
                "Production admin and officer passwords must be at least 12 characters."
            )
        if env.get("DEV_MODE", "").lower() in ("1", "true", "yes"):
            raise RuntimeError("DEV_MODE must be disabled in production.")
        if env.get("SMS_PROVIDER", "").lower() != "twilio":
            raise RuntimeError("SMS_PROVIDER must be 'twilio' in production.")
        upload_mode = env.get("UPLOAD_STORAGE_MODE", "local").lower()
        if upload_mode != "validation_only":
            raise RuntimeError("Production requires UPLOAD_STORAGE_MODE=validation_only.")

        if app_component != "scheduler":
            public_url = env.get("PUBLIC_BASE_URL") or env.get(
                "RENDER_EXTERNAL_URL", ""
            )
            if not public_url.startswith("https://"):
                raise RuntimeError("Production PUBLIC_BASE_URL must use HTTPS.")
            evaluation = urlsplit(env["EVAL_DATABASE_URL"])
            if (
                evaluation.scheme not in ("postgres", "postgresql")
                or evaluation.path != "/sewasetu_eval"
            ):
                raise RuntimeError(
                    "Production EVAL_DATABASE_URL must target sewasetu_eval."
                )
        primary = urlsplit(env["DATABASE_URL"])
        if primary.scheme not in ("postgres", "postgresql") or primary.path != "/sewasetu":
            raise RuntimeError("Production DATABASE_URL must target the sewasetu database.")
        return

    if demo_auth_enabled and app_env != "demo":
        raise RuntimeError("Demo authentication is allowed only with APP_ENV=demo.")
    if app_env != "demo":
        return
    if not demo_auth_enabled:
        raise RuntimeError("APP_ENV=demo requires DEMO_AUTH_ENABLED=true.")
    if env.get("DEV_MODE", "").lower() in ("1", "true", "yes"):
        raise RuntimeError("DEV_MODE must be disabled in demo mode.")
    if env.get("SMS_PROVIDER", "").lower() != "demo":
        raise RuntimeError("Demo mode requires SMS_PROVIDER=demo; no SMS is sent.")
    if env.get("UPLOAD_STORAGE_MODE", "validation_only").lower() != "validation_only":
        raise RuntimeError("Demo mode requires UPLOAD_STORAGE_MODE=validation_only.")

    required = [
        "DATABASE_URL", "EVAL_DATABASE_URL", "SECRET_KEY", "PUBLIC_BASE_URL",
        "DEMO_OTP_CODE", "CRON_SECRET", "ADMIN_PASSWORD",
        "OFFICER_SONARI_PASSWORD", "OFFICER_RAJAPARA_PASSWORD",
        "OFFICER_DHEMAJI_PASSWORD", "OFFICER_BORGAON_PASSWORD",
        "OFFICER_NAMTI_PASSWORD", "OFFICER_KHELUA_PASSWORD",
    ]
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise RuntimeError(
            "Missing required demo environment variables: " + ", ".join(missing)
        )
    if not re.fullmatch(r"\d{6}", env["DEMO_OTP_CODE"]):
        raise RuntimeError("DEMO_OTP_CODE must be exactly six digits.")
    allowed_mobiles = [
        item.strip()
        for item in env.get(
            "DEMO_ALLOWED_MOBILES", "0000000001,0000000002,0000000003"
        ).split(",")
        if item.strip()
    ]
    if set(allowed_mobiles) != SYNTHETIC_DEMO_MOBILES:
        raise RuntimeError(
            "Demo identities must exactly match the seeded synthetic account allowlist."
        )
    if any(len(env[name]) < 12 for name in required if name.endswith("_PASSWORD")):
        raise RuntimeError("Demo admin and officer passwords must be at least 12 characters.")
    if len(env["SECRET_KEY"]) < 32 or len(env["CRON_SECRET"]) < 32:
        raise RuntimeError("Demo SECRET_KEY and CRON_SECRET must be at least 32 characters.")
    public_url = env["PUBLIC_BASE_URL"]
    if not public_url.startswith("https://"):
        raise RuntimeError("Demo PUBLIC_BASE_URL must use HTTPS.")
    primary = urlsplit(env["DATABASE_URL"])
    evaluation = urlsplit(env["EVAL_DATABASE_URL"])
    if primary.scheme not in ("postgres", "postgresql") or primary.path != "/sewasetu":
        raise RuntimeError("Demo DATABASE_URL must target the sewasetu database.")
    if evaluation.scheme not in ("postgres", "postgresql") or evaluation.path != "/sewasetu_eval":
        raise RuntimeError("Demo EVAL_DATABASE_URL must target sewasetu_eval.")


validate_runtime_configuration()

# Cooldown (seconds) before a user may request another OTP
OTP_RESEND_COOLDOWN = 60


class OtpCooldownError(RuntimeError):
    """A recent OTP is still active; carry its issue time into verification."""

    def __init__(self, issued_at):
        super().__init__("A verification code is already active for this number.")
        self.issued_at = issued_at

import logging
_logdir = "/var/log/sewasetu"
try:
    os.makedirs(_logdir, exist_ok=True)
    _fh = logging.FileHandler(os.path.join(_logdir, "sewasetu-app.log"))
    _fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s in app: %(message)s"))
    app.logger.addHandler(_fh)
    app.logger.setLevel(logging.INFO)
except Exception:
    pass


def get_db(database_name=None):
    dbname = database_name or os.environ.get("SEWASETU_DB_NAME") or config.get("database", "name")
    return database.connect(config, dbname)


def sanitize(value, maxlen=100):
    # Trim whitespace and cap at the column width, counting characters (not
    # bytes) so Assamese/Bangla names are stored intact.
    if value is None:
        return ""
    return value.strip()[:maxlen]


def hash_password(p):
    return hashlib.sha256(p.encode("utf-8")).hexdigest()


def send_sms(mobile, text):
    if _evaluation_sms_suppressed.get():
        return {"status": "suppressed", "reason": "evaluation run"}
    if APP_ENV == "demo":
        raise RuntimeError("SMS delivery is unavailable in simulated demo mode.")
    if SMS_PROVIDER == "twilio":
        account_sid = os.environ["TWILIO_ACCOUNT_SID"]
        auth_token = os.environ["TWILIO_AUTH_TOKEN"]
        sender = os.environ["TWILIO_FROM_NUMBER"]
        country_code = os.environ.get("SMS_COUNTRY_CODE", "+91")
        recipient = mobile if mobile.startswith("+") else country_code + mobile
        response = requests.post(
            "https://api.twilio.com/2010-04-01/Accounts/%s/Messages.json"
            % account_sid,
            data={"From": sender, "To": recipient, "Body": text},
            auth=(account_sid, auth_token),
            timeout=10,
        )
        response.raise_for_status()
        return response.json()

    if SMS_PROVIDER == "gateway" and DEV_MODE:
        response = requests.post(
            SMS_GATEWAY_URL + "/api/send",
            json={"to": mobile, "text": text},
            timeout=5,
        )
        response.raise_for_status()
        return response.json()

    raise RuntimeError("No permitted SMS provider is configured.")


@contextmanager
def suppress_sms_for_evaluation():
    """Prevent evaluation fixtures from sending real SMS notifications."""
    token = _evaluation_sms_suppressed.set(True)
    try:
        yield
    finally:
        _evaluation_sms_suppressed.reset(token)


def deadline_remaining():
    delta = SCHEME_DEADLINE - now_ist()
    if delta.total_seconds() <= 0:
        return None
    return int(delta.total_seconds() // 3600)


def scheme_deadline_label():
    """Return the configured application deadline in the portal's local timezone."""
    return SCHEME_DEADLINE.strftime("%d %B %Y, %H:%M IST")


def new_application_no():
    """Generate an unpredictable application number while preserving format and column limits.
    Format: 'SSP' + 2-digit year (IST) + 8 cryptographically unpredictable digits.
    Length: 13 characters, fits within VARCHAR(20) limit.
    """
    return "SSP" + now_ist().strftime("%y") + f"{secrets.randbelow(100000000):08d}"


def write_audit(cur, app_id, action, actor, note=""):
    cur.execute("INSERT INTO audit_log (application_id, action, actor, note, at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (app_id, action, actor, note, now_ist()))


# ---------------------------------------------------------------------------
# Scheme rules: the single source of truth for what an application must satisfy.
# Every channel that creates an application (the web form, any API, any batch
# import) MUST go through validate_application() and create_application() so
# that no channel admits an application another channel would refuse.
# ---------------------------------------------------------------------------

def parse_dob(raw):
    try:
        return datetime.strptime((raw or "").strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def age_on(dob, on):
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


def validate_application(data, doc_path):
    """Validate a complete application. Returns (errors, cleaned).

    `errors` is a list of plain-language problems (empty when valid);
    `cleaned` holds the normalised values ready for create_application().
    """
    errors = []
    cleaned = {
        "applicant_name": sanitize(data.get("applicant_name")),
        "village": (data.get("village") or "").strip(),
        "block": (data.get("block") or "").strip(),
        "gender": data.get("gender") or "",
        "marital_status": data.get("marital_status") or "",
        "husband_name": (data.get("husband_name") or "").strip(),
        "husband_employer": "",  # no longer collected (not a scheme requirement)
        "bank_account": re.sub(r"[\s-]", "", data.get("bank_account") or ""),
        "ifsc": re.sub(r"[\s-]", "", (data.get("ifsc") or "")).upper(),
        "doc_path": doc_path or "",
        "dob": None,
    }
    for label, key in (("full name", "applicant_name"), ("village", "village"),
                       ("block", "block"), ("bank account", "bank_account")):
        if not cleaned[key]:
            errors.append("%s is required" % label)
    if cleaned["block"] and cleaned["block"] not in BLOCKS:
        errors.append("block must be one of: " + ", ".join(BLOCKS))
    if cleaned["bank_account"] and not re.fullmatch(r"\d{9,18}", cleaned["bank_account"]):
        errors.append("bank account number must be 9 to 18 digits")
    if cleaned["ifsc"] and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", cleaned["ifsc"]):
        errors.append("IFSC must be 11 characters, e.g. SBIN0003077")
    dob = parse_dob(data.get("dob"))
    if dob is None:
        errors.append("date of birth must be given as DD/MM/YYYY")
    else:
        cleaned["dob"] = dob
        if age_on(dob, now_ist().date()) < MIN_AGE:
            errors.append("applicant must be %d years of age or above" % MIN_AGE)
    if not cleaned["doc_path"]:
        errors.append("age proof document is required")
    if now_ist() > SCHEME_DEADLINE:
        errors.append("the application window has closed")
    return errors, cleaned


def active_application(cur, mobile):
    """The applicant's current live application, if any."""
    cur.execute("SELECT id, application_no, status FROM applications "
                "WHERE mobile = %s AND status IN %s "
                "ORDER BY submitted_at DESC LIMIT 1", (mobile, ACTIVE_STATUSES))
    return cur.fetchone()


def create_application(cur, mobile, cleaned, submitted_at=None, max_retries=5):
    """Insert a validated application; ensure the status-portal account exists.
    Handles uniqueness collisions on application_no with bounded retries and savepoints.
    The caller commits. Returns (id, application_no).
    """
    sub_time = submitted_at or now_ist()
    new_id = None
    app_no = None
    last_err = None

    for attempt in range(max_retries):
        app_no = new_application_no()
        try:
            cur.execute("SAVEPOINT create_app_savepoint")
            cur.execute(
                """INSERT INTO applications
                   (application_no, applicant_name, mobile, dob, gender, marital_status,
                    husband_name, husband_employer, village, block, bank_account, ifsc,
                    doc_path, status, submitted_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'PENDING',%s)
                   RETURNING id""",
                (app_no, cleaned["applicant_name"], mobile, cleaned["dob"], cleaned.get("gender") or "",
                 cleaned.get("marital_status") or "", cleaned.get("husband_name") or "",
                 cleaned.get("husband_employer") or "", cleaned["village"], cleaned["block"],
                 cleaned["bank_account"], cleaned["ifsc"], cleaned["doc_path"], sub_time))
            new_id = cur.fetchone()[0]
            cur.execute("RELEASE SAVEPOINT create_app_savepoint")
            break
        except (psycopg2.IntegrityError, psycopg2.DatabaseError) as e:
            cur.execute("ROLLBACK TO SAVEPOINT create_app_savepoint")
            is_unique = (
                getattr(e, "pgcode", None) == "23505" or
                "unique constraint" in str(e).lower() or
                "duplicate key" in str(e).lower()
            )
            is_app_no = "application_no" in str(e).lower() or "applications_application_no" in str(e).lower()
            if is_unique and is_app_no:
                last_err = e
                if attempt == max_retries - 1:
                    raise RuntimeError(f"Exhausted {max_retries} retries on application_no collision: {e}")
                continue
            # Re-raise generic database errors or other integrity violations immediately
            raise
    else:
        raise RuntimeError(f"Exhausted {max_retries} retries generating unique application_no: {last_err}")

    # status portal account; password is DOB as DDMMYYYY per dept. circular
    portal_pass = cleaned["dob"].strftime("%d%m%Y")
    cur.execute("SELECT count(*) FROM portal_users WHERE mobile = %s", (mobile,))
    if cur.fetchone()[0] == 0:
        cur.execute("INSERT INTO portal_users (mobile, password_hash) VALUES (%s,%s)",
                    (mobile, hash_password(portal_pass)))
    write_audit(cur, new_id, "SUBMIT", "applicant:%s" % mobile)
    return new_id, app_no


def sanitize_filename(filename, fallback="document.jpg"):
    """Strip directory traversal components and unsafe characters from uploaded filenames."""
    bn = os.path.basename((filename or "").replace("\\", "/"))
    clean = re.sub(r"[^a-zA-Z0-9._-]", "_", bn).strip("._")
    if not clean:
        clean = fallback
    return clean[:100]


def is_safe_upload_path(base_dir, candidate_path):
    """Validate containment after resolving traversal and any existing symlinks."""
    try:
        resolved_base = os.path.realpath(os.path.abspath(base_dir))
        resolved_candidate = os.path.realpath(os.path.abspath(candidate_path))
        common = os.path.commonpath([resolved_base, resolved_candidate])
        return os.path.normcase(common) == os.path.normcase(resolved_base)
    except (OSError, ValueError, TypeError):
        return False


def write_upload_file(base_dir, candidate_path, content):
    """Create a new upload without following a final-component symlink or overwriting."""
    os.makedirs(base_dir, exist_ok=True)
    if not is_safe_upload_path(base_dir, candidate_path):
        raise ValueError("Invalid filename path.")

    resolved_base = os.path.realpath(os.path.abspath(base_dir))
    resolved_path = os.path.realpath(os.path.abspath(candidate_path))
    relative_path = os.path.relpath(resolved_path, resolved_base)
    if os.path.dirname(relative_path) not in ("", "."):
        raise ValueError("Invalid filename path.")

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_NOFOLLOW", 0)
    file_fd = os.open(resolved_path, flags, 0o600)
    try:
        with os.fdopen(file_fd, "wb") as out:
            file_fd = None
            out.write(content)
    finally:
        if file_fd is not None:
            os.close(file_fd)
    return resolved_path


def verify_file_magic(content, filename):
    fn = (filename or "").lower()
    ext = fn.rsplit(".", 1)[-1] if "." in fn else ""
    if ext not in ("pdf", "jpg", "jpeg", "png"):
        return False, "Please upload a JPG, PNG or PDF file."
    if len(content) > 5 * 1024 * 1024:
        return False, "File is larger than 5 MB. Please upload a smaller file."
    if len(content) < 30:
        return False, "Uploaded file is too small or corrupted."

    # Detect actual file signature
    detected = None
    if content.startswith(b"%PDF-"):
        detected = "pdf"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        detected = "png"
    elif content.startswith(b"\xff\xd8"):
        detected = "jpeg"

    if detected is None:
        return False, "Uploaded file content is not a recognized JPG, PNG or PDF."

    # Disallow extension disguise
    if ext == "pdf" and detected != "pdf":
        return False, "Uploaded file content is not a valid PDF (extension mismatch)."
    elif ext in ("jpg", "jpeg") and detected != "jpeg":
        return False, "Uploaded file content is not a valid JPEG image (extension mismatch)."
    elif ext == "png" and detected != "png":
        return False, "Uploaded file content is not a valid PNG image (extension mismatch)."

    # Verify integrity and reject truncated data
    if ext == "pdf":
        if b"%%EOF" not in content[-1024:]:
            return False, "Uploaded PDF file is truncated or incomplete."
    elif ext in ("jpg", "jpeg"):
        stripped = content.rstrip(b"\r\n\x00 ")
        if not stripped.endswith(b"\xff\xd9"):
            return False, "Uploaded JPEG image is truncated or incomplete."
    elif ext == "png":
        if b"IEND" not in content:
            return False, "Uploaded PNG image is truncated or incomplete."

    return True, ""


def submit_application_for(mobile, data, doc_path, channel="web"):
    """Unified single function for submitting an application across Web UI and MCP."""
    if UPLOAD_STORAGE_MODE == "validation_only":
        return False, [
            "Submission is disabled because validated documents are not stored in this demo."
        ], None
    errors, cleaned = validate_application(data, doc_path)
    if errors:
        return False, errors, None

    conn = get_db()
    cur = conn.cursor()
    existing = active_application(cur, mobile)
    if existing:
        cur.close(); conn.close()
        return False, ["Application %s (%s) already exists for this mobile number." % (existing[1], existing[2])], None

    new_id, app_no = create_application(cur, mobile, cleaned)
    if channel != "web":
        write_audit(cur, new_id, "CHANNEL", "system:%s" % channel, "Submitted via %s channel" % channel)
    conn.commit()
    cur.close(); conn.close()

    send_sms(mobile, "Sewa Setu: application %s received. Track at the status portal with mobile no. and password (DOB as DDMMYYYY)." % app_no)
    return True, app_no, new_id


def decide_application(app_id, new_status, reason_code="", reason_text="", actor="admin", channel="web"):
    """Unified approve/reject decision logic used by Officer UI and Officer MCP."""
    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """UPDATE applications
           SET status = %s, decided_at = %s, decided_by = %s,
               reason_code = %s, reason_text = %s
           WHERE id = %s AND status = 'PENDING'
           RETURNING application_no, mobile""",
        (new_status, now_ist(), actor, reason_code or None, reason_text or None, app_id)
    )
    row = cur.fetchone()
    if row:
        app_no, mobile = row
        note_str = ("[%s] %s" % (reason_code, reason_text)).strip() if reason_code else (reason_text or "")
        write_audit(cur, app_id, new_status, "officer:%s" % actor, note_str[:500])
        conn.commit()
        cur.close(); conn.close()
        sms_msg = "Sewa Setu: your pension application %s has been %s." % (app_no, new_status.lower())
        if new_status == "REJECTED" and (reason_text or reason_code):
            sms_msg += " Reason: %s" % (reason_text or reason_code)
        if APP_ENV != "demo":
            send_sms(mobile, sms_msg)
        message = "Application %s %s." % (app_no, new_status.lower())
        if APP_ENV == "demo":
            message += " No SMS notification was sent in demo mode."
        return True, message
    else:
        cur.close(); conn.close()
        return False, "Only a PENDING application can be decided."


def verify_otp(mobile, code):
    """
    Verify OTP for a mobile number with brute-force protection (3-attempt lockout).
    Returns (success, message).
    """
    if DEMO_AUTH_ENABLED and mobile not in DEMO_ALLOWED_MOBILES:
        return False, "This synthetic identity is not enabled for the demo."
    conn = get_db()
    cur = conn.cursor()
    if DEMO_AUTH_ENABLED:
        issued_at = now_ist()
        cur.execute(
            "SELECT 1 FROM applications WHERE mobile = %s LIMIT 1",
            (mobile,),
        )
        if not cur.fetchone():
            cur.close(); conn.close()
            return False, "This synthetic identity is not enabled for the demo."
    cur.execute("SELECT id, code, created_at, attempts, invalidated FROM otps WHERE mobile = %s ORDER BY id DESC LIMIT 1", (mobile,))
    row = cur.fetchone()
    if not row:
        cur.close(); conn.close()
        return False, "No OTP found. Please request a new OTP."

    otp_id, expected_code, created_at, attempts, invalidated = row
    attempts = attempts or 0

    if invalidated or attempts >= 3:
        if not invalidated:
            cur.execute("UPDATE otps SET invalidated = TRUE WHERE id = %s", (otp_id,))
            conn.commit()
        cur.close(); conn.close()
        return False, "OTP has been locked due to too many failed attempts. Please request a new OTP."

    age = (now_ist() - created_at).total_seconds()
    if age > OTP_VALIDITY_SECONDS:
        if DEMO_AUTH_ENABLED:
            write_audit(cur, None, "DEMO_OTP_EXPIRED", "demo-auth:" + mobile)
            conn.commit()
        cur.close(); conn.close()
        return False, "OTP expired. Please request a new OTP."

    import secrets
    if secrets.compare_digest(expected_code, code.strip()):
        # Invalidate the OTP immediately after successful verification to prevent replay attacks.
        cur.execute("UPDATE otps SET invalidated = TRUE WHERE id = %s", (otp_id,))
        if DEMO_AUTH_ENABLED:
            write_audit(cur, None, "DEMO_OTP_VERIFIED", "demo-auth:" + mobile)
        conn.commit()
        cur.close(); conn.close()
        return True, "OTP verified successfully."
    else:
        new_attempts = attempts + 1
        is_invalidated = new_attempts >= 3
        cur.execute("UPDATE otps SET attempts = %s, invalidated = %s WHERE id = %s", (new_attempts, is_invalidated, otp_id))
        if DEMO_AUTH_ENABLED:
            write_audit(cur, None, "DEMO_OTP_REJECTED", "demo-auth:" + mobile)
        conn.commit()
        cur.close(); conn.close()
        if is_invalidated:
            return False, "OTP locked after 3 consecutive failed attempts. Please request a new OTP."
        return False, f"Invalid OTP. {3 - new_attempts} attempt(s) remaining."


def issue_otp(mobile):
    """Generate a new OTP, invalidate all previous OTPs for this mobile, and deliver via SMS.
    Uses secrets.randbelow for cryptographically secure OTP generation.
    Returns the otp_code (for dev-mode hint; never exposed in production).
    """
    if DEMO_AUTH_ENABLED and mobile not in DEMO_ALLOWED_MOBILES:
        raise PermissionError("This synthetic identity is not enabled for the demo.")
    # Demo codes are simulated and accepted only for the reserved allowlist.
    code = DEMO_OTP_CODE if DEMO_AUTH_ENABLED else str(secrets.randbelow(900000) + 100000)
    issued_at = now_ist()
    conn = get_db()
    cur = conn.cursor()
    if DEMO_AUTH_ENABLED:
        cur.execute(
            "SELECT 1 FROM applications WHERE mobile = %s LIMIT 1",
            (mobile,),
        )
        if not cur.fetchone():
            cur.close(); conn.close()
            raise PermissionError("This synthetic identity is not enabled for the demo.")
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (mobile,))
        cur.execute(
            "SELECT created_at FROM otps WHERE mobile = %s ORDER BY id DESC LIMIT 1",
            (mobile,),
        )
        latest = cur.fetchone()
        elapsed = (issued_at - latest[0]).total_seconds() if latest else None
        # Old rows may be ahead of this worker's clock after a deployment or
        # timezone change. They are not recent requests and must not lock the
        # demo identity out indefinitely.
        if elapsed is not None and 0 <= elapsed < OTP_RESEND_COOLDOWN:
            write_audit(cur, None, "DEMO_OTP_THROTTLED", "demo-auth:" + mobile, "cooldown")
            conn.commit()
            cur.close(); conn.close()
            raise OtpCooldownError(latest[0])
        cur.execute(
            "SELECT count(*) FROM otps WHERE mobile = %s AND created_at > %s AND created_at <= %s",
            (mobile, issued_at - timedelta(hours=1), issued_at),
        )
        if cur.fetchone()[0] >= 5:
            write_audit(cur, None, "DEMO_OTP_THROTTLED", "demo-auth:" + mobile, "hourly limit")
            conn.commit()
            cur.close(); conn.close()
            raise RuntimeError("Demo verification rate limit reached. Try again later.")
    # Invalidate any previous active OTPs for this number so only the latest is valid
    cur.execute("UPDATE otps SET invalidated = TRUE WHERE mobile = %s AND invalidated = FALSE", (mobile,))
    cur.execute("INSERT INTO otps (mobile, code, created_at) VALUES (%s, %s, %s)",
                (mobile, code, issued_at))
    if DEMO_AUTH_ENABLED:
        write_audit(cur, None, "DEMO_OTP_ISSUED", "demo-auth:" + mobile)
    conn.commit()
    cur.close(); conn.close()
    if not DEMO_AUTH_ENABLED:
        send_sms(mobile, "Your Sewa Setu OTP is %s. Valid for 5 minutes." % code)
    return code


def init_db_schema(database_name=None):
    """Ensure database schema is up-to-date and seed officer accounts."""
    conn = get_db(database_name)
    cur = conn.cursor()
    try:
        cur.execute("ALTER TABLE applications ADD COLUMN IF NOT EXISTS reason_code VARCHAR(50);")
        cur.execute("ALTER TABLE applications ADD COLUMN IF NOT EXISTS reason_text TEXT;")
        cur.execute("ALTER TABLE otps ADD COLUMN IF NOT EXISTS attempts INTEGER DEFAULT 0;")
        cur.execute("ALTER TABLE otps ADD COLUMN IF NOT EXISTS invalidated BOOLEAN DEFAULT FALSE;")
        cur.execute("""
        CREATE TABLE IF NOT EXISTS officer_users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(50) UNIQUE NOT NULL,
            password_hash VARCHAR(80) NOT NULL,
            full_name VARCHAR(100) NOT NULL,
            block VARCHAR(50),
            role VARCHAR(20) DEFAULT 'OFFICER',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS applicant_drafts (
            mobile VARCHAR(15) PRIMARY KEY,
            fields JSONB,
            doc_path VARCHAR(200),
            updated_at TIMESTAMP
        );
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS upload_tokens (
            token VARCHAR(64) PRIMARY KEY,
            mobile VARCHAR(15) NOT NULL,
            created_at TIMESTAMP NOT NULL,
            used_at TIMESTAMP
        );
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS submit_tokens (
            token VARCHAR(64) PRIMARY KEY,
            mobile VARCHAR(15) NOT NULL,
            draft_hash VARCHAR(64) NOT NULL,
            created_at TIMESTAMP NOT NULL,
            used_at TIMESTAMP
        );
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS eval_runs (
            id SERIAL PRIMARY KEY,
            run_id VARCHAR(64),
            persona_id VARCHAR(50),
            category VARCHAR(50),
            status VARCHAR(20),
            transcript JSONB,
            db_checks JSONB,
            error_msg TEXT,
            executed_at TIMESTAMP
        );
        """)
        if APP_ENV in ("production", "demo"):
            officers = [
                (ADMIN_USERNAME, ADMIN_PASSWORD, "Super Administrator", None, "SUPERADMIN"),
                ("officer_sonari", os.environ["OFFICER_SONARI_PASSWORD"], "Sonari Block Officer", "Sonari", "OFFICER"),
                ("officer_rajapara", os.environ["OFFICER_RAJAPARA_PASSWORD"], "Rajapara Block Officer", "Rajapara", "OFFICER"),
                ("officer_dhemaji", os.environ["OFFICER_DHEMAJI_PASSWORD"], "Dhemaji Pathar Block Officer", "Dhemaji Pathar", "OFFICER"),
                ("officer_borgaon", os.environ["OFFICER_BORGAON_PASSWORD"], "Borgaon Block Officer", "Borgaon", "OFFICER"),
                ("officer_namti", os.environ["OFFICER_NAMTI_PASSWORD"], "Namti Block Officer", "Namti", "OFFICER"),
                ("officer_khelua", os.environ["OFFICER_KHELUA_PASSWORD"], "Khelua Block Officer", "Khelua", "OFFICER"),
            ]
        else:
            officers = [
                ("admin", ADMIN_PASSWORD or "admin123", "Super Administrator", None, "SUPERADMIN"),
                ("officer_sonari", "officer123", "Sonari Block Officer", "Sonari", "OFFICER"),
                ("officer_rajapara", "officer123", "Rajapara Block Officer", "Rajapara", "OFFICER"),
                ("officer_dhemaji", "officer123", "Dhemaji Pathar Block Officer", "Dhemaji Pathar", "OFFICER"),
                ("officer_borgaon", "officer123", "Borgaon Block Officer", "Borgaon", "OFFICER"),
                ("officer_namti", "officer123", "Namti Block Officer", "Namti", "OFFICER"),
                ("officer_khelua", "officer123", "Khelua Block Officer", "Khelua", "OFFICER"),
            ]
        for u, p, name, blk, role in officers:
            cur.execute("SELECT count(*) FROM officer_users WHERE username = %s", (u,))
            if cur.fetchone()[0] == 0:
                cur.execute("INSERT INTO officer_users (username, password_hash, full_name, block, role) VALUES (%s, %s, %s, %s, %s)",
                            (u, hash_password(p), name, blk, role))
        conn.commit()
    finally:
        cur.close()
        conn.close()




# ---------------------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template(
        "index.html",
        hours_left=deadline_remaining(),
        deadline_label=scheme_deadline_label(),
    )


@app.get("/healthz")
def healthz():
    conn = None
    cur = None
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchone()
    except psycopg2.Error:
        return jsonify({"status": "unavailable"}), 503
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()
    return jsonify({"status": "ok"})


@app.get("/api/cron/deemed-approval")
def scheduled_deemed_approval():
    expected = os.environ.get("CRON_SECRET", "")
    authorization = request.headers.get("Authorization", "")
    supplied = authorization[7:] if authorization.startswith("Bearer ") else ""
    if not expected:
        return jsonify({"error": "scheduled job is not configured"}), 503
    if not hmac.compare_digest(supplied, expected):
        return jsonify({"error": "unauthorized"}), 401

    from scripts.deemed_approval import process_approvals

    result = process_approvals()
    return jsonify({"status": "completed", **result})


@app.route("/about")
def about():
    return render_template("about.html")


@app.context_processor
def inject_demo_context():
    return {"demo_auth_enabled": DEMO_AUTH_ENABLED}


def audit_demo_upload(mobile):
    if APP_ENV != "demo":
        return
    conn = get_db()
    cur = conn.cursor()
    write_audit(
        cur, None, "DEMO_UPLOAD_VALID", "demo:" + mobile,
        "not stored",
    )
    conn.commit()
    cur.close()
    conn.close()


@app.route("/__gateway/", defaults={"subpath": ""})
@app.route("/__gateway/<path:subpath>")
def gateway_proxy(subpath):
    if not DEV_MODE:
        abort(404)
    # Convenience proxy to the internal SMS gateway, so the OTP inbox is reachable
    # on the main site without opening a second port on the host. The gateway
    # itself runs only on the internal network.
    try:
        r = requests.get(SMS_GATEWAY_URL + "/" + subpath,
                         params=request.args, timeout=5)
        return (r.content, r.status_code,
                {"Content-Type": r.headers.get("Content-Type", "text/html")})
    except Exception as e:
        return ("SMS gateway unreachable: %s" % e, 502)


# ---------------------------------------------------------------------------
# Application flow: mobile -> OTP -> form steps -> upload -> declaration
# ---------------------------------------------------------------------------

@app.route("/apply", methods=["GET", "POST"])
def apply():
    if deadline_remaining() is None:
        flash("The application window for this scheme has closed.")
        return redirect(url_for("index"))
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()
        captcha = request.form.get("captcha", "")
        try:
            captcha_ok = int(captcha) == session.get("captcha_answer")
        except (ValueError, TypeError):
            captcha_ok = False
        if not captcha_ok:
            flash("Security check answer is incorrect. Please try again.")
            return render_template("apply.html", captcha_q=make_captcha())
        if len(mobile) != 10 or not mobile.isdigit():
            flash("Please enter a valid 10-digit mobile number.")
            return render_template("apply.html", captcha_q=make_captcha())
        try:
            issue_otp(mobile)
        except OtpCooldownError as exc:
            # A prior request already created a usable demo OTP. Continue to
            # verification instead of leaving the applicant on the apply form.
            session.permanent = True
            session["apply_mobile"] = mobile
            session["otp_issued_at"] = exc.issued_at.isoformat()
            flash("A verification code is already active. Enter the code supplied by the demo operator.")
            return redirect(url_for("verify"))
        except (RuntimeError, PermissionError) as exc:
            flash(str(exc))
            return render_template("apply.html", captcha_q=make_captcha(),
                                   demo_auth_enabled=DEMO_AUTH_ENABLED)
        session.permanent = True
        session["apply_mobile"] = mobile
        session["otp_issued_at"] = now_ist().isoformat()
        return redirect(url_for("verify"))
    return render_template("apply.html", captcha_q=make_captcha(),
                           demo_auth_enabled=DEMO_AUTH_ENABLED)


def make_captcha():
    a, b = random.randint(1, 9), random.randint(1, 9)
    session["captcha_answer"] = a + b
    return "%d + %d" % (a, b)


@app.route("/verify", methods=["GET", "POST"])
def verify():
    mobile = session.get("apply_mobile")
    if not mobile:
        return redirect(url_for("apply"))

    # Compute how many seconds remain before user may resend
    otp_issued_at_str = session.get("otp_issued_at")
    resend_wait = 0
    if otp_issued_at_str:
        try:
            issued = datetime.fromisoformat(otp_issued_at_str)
            elapsed = (now_ist() - issued).total_seconds()
            resend_wait = max(0, int(OTP_RESEND_COOLDOWN - elapsed))
        except Exception:
            resend_wait = 0

    if request.method == "POST":
        code = request.form.get("otp", "").strip()
        ok, msg = verify_otp(mobile, code)
        if ok:
            session["verified_mobile"] = mobile
            return redirect(url_for("form_step", step=1))
        flash(msg)

    # In dev mode, fetch the latest delivered OTP from the gateway for display.
    # This is never shown in production (DEV_MODE is False by default).
    dev_otp_hint = None
    if DEV_MODE:
        try:
            r = requests.get(SMS_GATEWAY_URL + "/api/messages",
                             params={"to": mobile}, timeout=2)
            msgs = r.json().get("messages", [])
            delivered = [m for m in msgs if m.get("delivered") and m.get("text")]
            if delivered:
                last_text = delivered[-1]["text"]
                # Extract 6-digit OTP from the message text
                import re as _re
                m = _re.search(r"\b(\d{6})\b", last_text)
                if m:
                    dev_otp_hint = m.group(1)
        except Exception:
            pass

    return render_template("verify.html", mobile=mobile,
                           resend_wait=resend_wait,
                           dev_otp_hint=dev_otp_hint,
                           dev_mode=DEV_MODE,
                           demo_auth_enabled=DEMO_AUTH_ENABLED,
                           gateway_url="/__gateway/")


@app.route("/verify/resend", methods=["POST"])
def resend_otp():
    """Resend a fresh OTP, subject to cooldown. Invalidates previous OTP."""
    mobile = session.get("apply_mobile")
    if not mobile:
        flash("Session expired. Please start again.")
        return redirect(url_for("apply"))

    # Enforce cooldown
    otp_issued_at_str = session.get("otp_issued_at")
    if otp_issued_at_str:
        try:
            issued = datetime.fromisoformat(otp_issued_at_str)
            elapsed = (now_ist() - issued).total_seconds()
            if elapsed < OTP_RESEND_COOLDOWN:
                wait = int(OTP_RESEND_COOLDOWN - elapsed)
                flash(f"Please wait {wait} second(s) before requesting another OTP.")
                return redirect(url_for("verify"))
        except Exception:
            pass

    try:
        issue_otp(mobile)
    except OtpCooldownError as exc:
        session["otp_issued_at"] = exc.issued_at.isoformat()
        flash("A verification code is already active. Enter that code; you can request another after the countdown.")
        return redirect(url_for("verify"))
    except (RuntimeError, PermissionError) as exc:
        flash(str(exc))
        return redirect(url_for("verify"))
    session["otp_issued_at"] = now_ist().isoformat()
    if DEMO_AUTH_ENABLED:
        flash("Demo OTP generated. No SMS was sent. The previous OTP is now invalid.")
    else:
        flash("A new OTP has been sent to %s. The previous OTP is now invalid." % mobile)
    return redirect(url_for("verify"))


@app.route("/upload_mcp", methods=["GET", "POST"])
def upload_mcp():
    token = request.args.get("token") or request.form.get("token")
    if not token:
        flash("Invalid upload request: missing token.")
        return redirect(url_for("index"))

    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT mobile, used_at, created_at FROM upload_tokens WHERE token = %s", (token.strip(),))
    row = cur.fetchone()
    if not row:
        cur.close(); conn.close()
        flash("Invalid or expired upload token.")
        return redirect(url_for("index"))
    if row[1] is not None:
        cur.close(); conn.close()
        flash("This upload link has already been used.")
        return redirect(url_for("index"))
    if row[2] is not None and (now_ist() - row[2]).total_seconds() > 900:
        cur.close(); conn.close()
        flash("This upload link has expired.")
        return redirect(url_for("index"))

    mobile = row[0]
    if request.method == "POST":
        f = request.files.get("document")
        if not f or f.filename == "":
            cur.close(); conn.close()
            flash("Please choose a file to upload.")
            return render_template("upload_mcp.html", token=token, mobile=mobile)
        content = f.read()
        safe_name = sanitize_filename(f.filename)
        valid_magic, magic_err = verify_file_magic(content, safe_name)
        if not valid_magic:
            cur.close(); conn.close()
            flash(magic_err)
            return render_template("upload_mcp.html", token=token, mobile=mobile)

        cur.execute("UPDATE upload_tokens SET used_at = %s WHERE token = %s", (now_ist(), token.strip()))
        if UPLOAD_STORAGE_MODE == "validation_only":
            write_audit(
                cur, None, "DEMO_UPLOAD_VALID", "demo:" + mobile,
                "not stored",
            )
        else:
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            saved_filename = f"{mobile}_mcp_{secrets.token_hex(4)}_{safe_name}"
            full_path = os.path.abspath(os.path.join(UPLOAD_DIR, saved_filename))
            if not is_safe_upload_path(UPLOAD_DIR, full_path):
                conn.rollback(); cur.close(); conn.close()
                flash("Invalid filename path.")
                return render_template("upload_mcp.html", token=token, mobile=mobile)
            try:
                full_path = write_upload_file(UPLOAD_DIR, full_path, content)
            except (OSError, ValueError):
                conn.rollback(); cur.close(); conn.close()
                flash("Unable to safely store the uploaded document.")
                return render_template("upload_mcp.html", token=token, mobile=mobile)
            cur.execute("SELECT fields FROM applicant_drafts WHERE mobile = %s", (mobile,))
            drow = cur.fetchone()
            fields = drow[0] if drow and drow[0] else {}
            import json
            cur.execute(
                """INSERT INTO applicant_drafts (mobile, fields, doc_path, updated_at)
                   VALUES (%s, %s, %s, %s)
                   ON CONFLICT (mobile) DO UPDATE SET doc_path = EXCLUDED.doc_path, updated_at = EXCLUDED.updated_at""",
                (mobile, json.dumps(fields), full_path, now_ist())
            )
        conn.commit(); cur.close(); conn.close()
        return render_template(
            "upload_mcp_success.html",
            validation_only=UPLOAD_STORAGE_MODE == "validation_only",
        )
    cur.close(); conn.close()
    return render_template("upload_mcp.html", token=token, mobile=mobile)


@app.route("/form/<int:step>", methods=["GET", "POST"])
def form_step(step):
    if not session.get("verified_mobile"):
        flash("Session expired. Please verify your mobile number again.")
        return redirect(url_for("apply"))
    if step not in (1, 2, 3):
        abort(404)
    if request.method == "POST":
        data = dict(session.get("form_data", {}))
        for k, v in request.form.items():
            if k != "return_to_preview":
                data[k] = v
        session["form_data"] = data
        save_applicant_draft(session["verified_mobile"], data)
        if request.form.get("return_to_preview") == "1":
            return redirect(url_for("declaration"))
        if step < 3:
            return redirect(url_for("form_step", step=step + 1))
        return redirect(url_for("upload"))
    if step == 1 and not session.get("form_data"):
        saved_draft = load_applicant_draft(session["verified_mobile"])
        if saved_draft:
            session["form_data"] = saved_draft
    return render_template("form_step%d.html" % step,
                           data=session.get("form_data", {}), blocks=BLOCKS,
                           return_to_preview=request.args.get("return_to_preview") == "1")


def save_applicant_draft(mobile, fields):
    """Persist web form details so an applicant can resume and admins can review drafts."""
    import json

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO applicant_drafts (mobile, fields, updated_at)
           VALUES (%s, %s, %s)
           ON CONFLICT (mobile) DO UPDATE
           SET fields = EXCLUDED.fields, updated_at = EXCLUDED.updated_at""",
        (mobile, json.dumps(fields), now_ist()),
    )
    conn.commit()
    cur.close(); conn.close()


def load_applicant_draft(mobile):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT fields FROM applicant_drafts WHERE mobile = %s", (mobile,))
    row = cur.fetchone()
    cur.close(); conn.close()
    if not row or not row[0]:
        return {}
    if isinstance(row[0], str):
        import json
        return json.loads(row[0])
    return row[0]


@app.route("/upload", methods=["GET", "POST"])
def upload():
    if not session.get("verified_mobile"):
        flash("Session expired. Please verify your mobile number again.")
        return redirect(url_for("apply"))
    if request.method == "POST":
        f = request.files.get("document")
        if f is None or f.filename == "":
            flash("Please choose a file to upload (JPG, PNG or PDF, up to 5 MB).")
            return render_template("upload.html")
        content = f.read()
        safe_name = sanitize_filename(f.filename)
        valid, msg = verify_file_magic(content, safe_name)
        if not valid:
            flash(msg)
            return render_template("upload.html")
        if UPLOAD_STORAGE_MODE == "validation_only":
            audit_demo_upload(session["verified_mobile"])
            session["document_validation_only"] = True
        else:
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            filename = "%s_%s_%s" % (
                session["verified_mobile"], secrets.token_hex(8), safe_name
            )
            path = os.path.abspath(os.path.join(UPLOAD_DIR, filename))
            if not is_safe_upload_path(UPLOAD_DIR, path):
                flash("Invalid filename path.")
                return render_template("upload.html")
            try:
                path = write_upload_file(UPLOAD_DIR, path, content)
            except (OSError, ValueError):
                flash("Unable to safely store the uploaded document.")
                return render_template("upload.html")
            session["doc_path"] = path
        return redirect(url_for("declaration"))
    return render_template("upload.html",
                           validation_only=UPLOAD_STORAGE_MODE == "validation_only")


@app.route("/declaration", methods=["GET", "POST"])
def declaration():
    if not session.get("verified_mobile"):
        flash("Session expired. Please verify your mobile number again.")
        return redirect(url_for("apply"))
    if request.method == "POST":
        return handle_submission()
    # Preview everything before the applicant commits.
    data = session.get("form_data", {})
    errors, _ = validate_application(data, session.get("doc_path", ""))
    return render_template("declaration.html", data=data, errors=errors,
                           doc_name=os.path.basename(session.get("doc_path", "") or ""),
                           validation_only=UPLOAD_STORAGE_MODE == "validation_only",
                           document_validated_only=session.get("document_validation_only", False))


def handle_submission():
    if UPLOAD_STORAGE_MODE == "validation_only":
        flash("Demo upload validation is not document storage. No application was submitted.")
        return redirect(url_for("declaration"))
    mobile = session.get("verified_mobile")
    data = session.get("form_data", {})
    doc_path = session.get("doc_path", "")

    success, result, new_id = submit_application_for(mobile, data, doc_path, channel="web")
    if not success:
        if isinstance(result, list):
            flash("Please correct the following before submitting: " + "; ".join(result) + ".")
            return redirect(url_for("form_step", step=1))
        else:
            flash(result)
            return redirect(url_for("index"))

    app_no = result
    draft_conn = get_db()
    draft_cur = draft_conn.cursor()
    draft_cur.execute("DELETE FROM applicant_drafts WHERE mobile = %s", (mobile,))
    draft_conn.commit()
    draft_cur.close(); draft_conn.close()
    session.pop("form_data", None)
    session.pop("doc_path", None)
    session.pop("verified_mobile", None)
    session["logged_in"] = True
    session["portal_mobile"] = mobile
    return render_template("confirmation.html", app_no=app_no, app_id=new_id)



def generate_acknowledgment(cur, app_id):
    cur.execute("SELECT application_no, applicant_name, mobile, dob, village, block, "
                "bank_account, ifsc, submitted_at, status FROM applications WHERE id = %s",
                (app_id,))
    row = cur.fetchone()
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "GOVERNMENT OF PURVANCHAL", ln=1, align="C")
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 8, "Department of Social Welfare", ln=1, align="C")
    pdf.cell(0, 8, "Old Age Pension Scheme - Acknowledgment", ln=1, align="C")
    pdf.ln(4)
    # letterhead rules
    pdf.line(10, 12, 200, 12)
    pdf.line(10, 282, 200, 282)
    labels = ["Application No", "Applicant Name", "Mobile", "Date of Birth",
              "Village", "Block", "Bank Account", "IFSC", "Submitted At", "Status"]
    pdf.set_font("Helvetica", "", 10)
    for label, val in zip(labels, row):
        try:
            pdf.cell(60, 8, label, border=1)
            pdf.cell(0, 8, str(val), border=1, ln=1)
        except Exception:
            pdf.cell(0, 8, "?", border=1, ln=1)
    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(0, 5, "This is a computer generated acknowledgment. Processing SLA "
                         "as per the Purvanchal Right to Public Services Act applies.")
    return bytes(pdf.output())


# ---------------------------------------------------------------------------
# Status portal (citizen login)
# ---------------------------------------------------------------------------

@app.route("/status", methods=["GET", "POST"])
def status_login():
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT password_hash FROM portal_users WHERE mobile = %s", (mobile,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if row and row[0] == hash_password(password):
            session["logged_in"] = True
            session["portal_mobile"] = mobile
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT id FROM applications WHERE mobile = %s "
                        "ORDER BY submitted_at DESC LIMIT 1", (mobile,))
            r = cur.fetchone()
            cur.close(); conn.close()
            if r:
                return redirect(url_for("view_application", app_id=r[0]))
            flash("No application found for this mobile number.")
            return redirect(url_for("status_login"))
        flash("Mobile number or password is incorrect. The password is your date of "
              "birth as DDMMYYYY.")
    return render_template("status_login.html",
                           dev_mode=DEV_MODE,
                           gateway_url="/__gateway/")


@app.route("/status/reset", methods=["GET", "POST"])
def status_reset():
    """Password reminder: the password for the status portal is date of birth as DDMMYYYY.
    The portal does not store a resettable password — it IS the DOB.
    We send a reminder SMS via the gateway so the applicant can look it up.
    """
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()
        if not (len(mobile) == 10 and mobile.isdigit()):
            flash("Please enter a valid 10-digit mobile number.")
            return render_template("reset.html", dev_mode=DEV_MODE, gateway_url="/__gateway/")
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT a.dob FROM applications a "
                    "WHERE a.mobile = %s ORDER BY a.submitted_at DESC LIMIT 1", (mobile,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if row and row[0]:
            if APP_ENV == "demo":
                flash("If a synthetic demo account exists, password reminders are unavailable in simulated mode.")
            else:
                dob_password = row[0].strftime("%d%m%Y")
                send_sms(mobile,
                         "Sewa Setu: Your status portal password is your date of birth "
                         "in DDMMYYYY format: %s. Use this at /status to log in." % dob_password)
                flash("Password reminder sent to %s. Check the SMS inbox at the gateway console." % mobile)
        else:
            # Always show success to prevent mobile number enumeration
            flash("If a registered application exists for this mobile number, a password "
                  "reminder has been sent.")
        return redirect(url_for("status_reset"))
    return render_template("reset.html", dev_mode=DEV_MODE, gateway_url="/__gateway/")


@app.route("/application/<int:app_id>")
def view_application(app_id):
    if not session.get("logged_in"):
        flash("Please login to view application status.")
        return redirect(url_for("status_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT application_no, applicant_name, mobile, dob, village, block, "
                "bank_account, ifsc, status, submitted_at, decided_at, reason_code, reason_text "
                "FROM applications WHERE id = %s AND mobile = %s",
                (app_id, session.get("portal_mobile")))
    row = cur.fetchone()
    cur.close(); conn.close()
    if not row:
        abort(404)
    return render_template("application.html", a=row, app_id=app_id)


@app.route("/application/<int:app_id>/withdraw", methods=["POST"])
def withdraw_application(app_id):
    """Applicant withdraws their own PENDING application so they can apply afresh."""
    if not session.get("logged_in") or not session.get("portal_mobile"):
        flash("Please login to manage your application.")
        return redirect(url_for("status_login"))
    mobile = session["portal_mobile"]
    conn = get_db()
    cur = conn.cursor()
    cur.execute("UPDATE applications SET status = 'WITHDRAWN', decided_at = %s, "
                "decided_by = 'APPLICANT' WHERE id = %s AND mobile = %s "
                "AND status = 'PENDING' RETURNING application_no",
                (now_ist(), app_id, mobile))
    row = cur.fetchone()
    if row:
        write_audit(cur, app_id, "WITHDRAW", "applicant:%s" % mobile)
        conn.commit()
        flash("Application %s has been withdrawn. You may submit a new application." % row[0])
    else:
        flash("Only a pending application can be withdrawn.")
    cur.close(); conn.close()
    return redirect(url_for("view_application", app_id=app_id))


@app.route("/ack/<int:app_id>.pdf")
def ack_pdf(app_id):
    if not session.get("admin"):
        conn0 = get_db(); c0 = conn0.cursor()
        c0.execute("SELECT 1 FROM applications WHERE id = %s AND mobile = %s",
                   (app_id, session.get("portal_mobile")))
        owned = c0.fetchone()
        c0.close(); conn0.close()
        if not owned:
            abort(403)
    path = os.path.join(UPLOAD_DIR, "ack", "%d.pdf" % app_id)
    if not os.path.exists(path):
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id FROM applications WHERE id = %s", (app_id,))
        if not cur.fetchone():
            cur.close(); conn.close()
            abort(404)
        data = generate_acknowledgment(cur, app_id)
        cur.close(); conn.close()
        return send_file(io.BytesIO(data), mimetype="application/pdf")
    return send_file(path, mimetype="application/pdf")


# NOTE: The /status/reset route is handled entirely by status_reset() above.
# The duplicate reset_password() function that previously shadowed it has been
# removed because it: (1) lacked the enumeration-defence (revealed whether a
# mobile existed), (2) omitted dev_mode/gateway_url template variables required
# by reset.html, and (3) silently overrode the correct status_reset() handler.


# ---------------------------------------------------------------------------
# Admin & Officer Portal
# ---------------------------------------------------------------------------

@app.route("/admin", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        init_db_schema()
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT username, block, role, full_name FROM officer_users WHERE username = %s AND password_hash = %s",
                    (u, hash_password(p)))
        row = cur.fetchone()
        cur.close(); conn.close()
        if row:
            session["logged_in"] = True
            session["admin"] = True
            session["admin_user"] = row[0]
            session["officer_block"] = row[1]
            session["officer_role"] = row[2]
            return redirect(url_for("admin_dashboard"))
        if (ADMIN_PASSWORD and u == ADMIN_USERNAME and p == ADMIN_PASSWORD):
            session["logged_in"] = True
            session["admin"] = True
            session["admin_user"] = ADMIN_USERNAME
            session["officer_block"] = None
            session["officer_role"] = "SUPERADMIN"
            return redirect(url_for("admin_dashboard"))
        flash("Invalid credentials.")
    return render_template("admin_login.html")


@app.route("/admin/dashboard")
def admin_dashboard():
    if not session.get("admin"):
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT status, count(*) FROM applications GROUP BY status")
    by_status = cur.fetchall()
    cur.execute("SELECT count(*) FROM applications WHERE status = 'PENDING' "
                "AND submitted_at < %s", (now_ist() - timedelta(days=SLA_DAYS),))
    overdue = cur.fetchone()[0]
    cur.execute("SELECT block, count(*) FROM applications WHERE status = 'PENDING' "
                "GROUP BY block ORDER BY count(*) DESC")
    by_block = cur.fetchall()
    officer_block = session.get("officer_block")
    if officer_block:
        cur.execute(
            """SELECT mobile, fields->>'applicant_name', fields->>'block', updated_at
               FROM applicant_drafts WHERE fields->>'block' = %s
               ORDER BY updated_at DESC LIMIT 50""",
            (officer_block,),
        )
    else:
        cur.execute(
            """SELECT mobile, fields->>'applicant_name', fields->>'block', updated_at
               FROM applicant_drafts ORDER BY updated_at DESC LIMIT 50"""
        )
    drafts = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_dashboard.html", by_status=by_status,
                           overdue=overdue, by_block=by_block, sla=SLA_DAYS,
                           drafts=drafts)


@app.route("/admin/applications")
def admin_list():
    if not session.get("admin"):
        return redirect(url_for("admin_login"))
    status = request.args.get("status", "PENDING")
    mobile = request.args.get("mobile", "").strip()
    page = int(request.args.get("page", 1))
    officer_block = session.get("officer_block")
    conn = get_db()
    cur = conn.cursor()
    if mobile:
        cur.execute("SELECT id, application_no, applicant_name, mobile, block, status, "
                    "submitted_at FROM applications WHERE mobile = %s ORDER BY submitted_at ASC",
                    (mobile,))
        status = "mobile %s" % mobile
    elif officer_block:
        cur.execute("SELECT id, application_no, applicant_name, mobile, block, status, "
                    "submitted_at FROM applications WHERE status = %s AND block = %s "
                    "ORDER BY submitted_at ASC LIMIT 50 OFFSET %s",
                    (status, officer_block, (page - 1) * 50))
    else:
        cur.execute("SELECT id, application_no, applicant_name, mobile, block, status, "
                    "submitted_at FROM applications WHERE status = %s "
                    "ORDER BY submitted_at ASC LIMIT 50 OFFSET %s",
                    (status, (page - 1) * 50))
    rows = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_list.html", rows=rows, status=status, page=page, mobile=mobile)


@app.route("/admin/application/<int:app_id>")
def admin_view(app_id):
    if not session.get("admin"):
        return redirect(url_for("admin_login"))
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT application_no, applicant_name, mobile, dob, gender, "
                "marital_status, village, block, bank_account, ifsc, doc_path, "
                "status, submitted_at, decided_at, decided_by, reason_code, reason_text "
                "FROM applications WHERE id = %s", (app_id,))
    row = cur.fetchone()
    if not row:
        cur.close(); conn.close()
        abort(404)
    officer_block = session.get("officer_block")
    if officer_block and row[7] != officer_block:
        cur.close(); conn.close()
        abort(403)
    cur.execute("SELECT at, action, actor, note FROM audit_log "
                "WHERE application_id = %s ORDER BY at ASC", (app_id,))
    audit = cur.fetchall()
    cur.close(); conn.close()
    return render_template("admin_view.html", a=row, app_id=app_id, audit=audit)


def _admin_decide(app_id, new_status, reason_code="", note=""):
    """Approve/reject a PENDING application, recording who decided and when."""
    if not session.get("admin"):
        abort(403)
    officer_block = session.get("officer_block")
    if officer_block:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT block FROM applications WHERE id = %s", (app_id,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if not row or row[0] != officer_block:
            abort(403)
    actor = session.get("admin_user", ADMIN_USERNAME)
    success, msg = decide_application(app_id, new_status, reason_code=reason_code, reason_text=note, actor=actor, channel="web")
    flash(msg)
    return redirect(url_for("admin_view", app_id=app_id))


@app.route("/admin/approve/<int:app_id>", methods=["POST"])
def admin_approve(app_id):
    return _admin_decide(app_id, "APPROVED", reason_code="", note=request.form.get("note", ""))


@app.route("/admin/reject/<int:app_id>", methods=["POST"])
def admin_reject(app_id):
    return _admin_decide(app_id, "REJECTED", reason_code=request.form.get("reason_code", "OTHER"), note=request.form.get("note", ""))



from oauth import oauth as _oauth_blueprint   # noqa: E402  (needs the definitions above)
from mcp_server import mcp_bp as _mcp_blueprint

app.register_blueprint(_oauth_blueprint)
app.register_blueprint(_mcp_blueprint)



def get_eval_db():
    """Connect only to the isolated evaluation database."""
    return database.connect(config, "sewasetu_eval")



@app.route("/eval-dashboard")
def eval_dashboard():
    conn = get_eval_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT run_id, persona_id, category, status, transcript, db_checks, error_msg, executed_at FROM eval_runs ORDER BY executed_at DESC")
        rows = cur.fetchall()
    finally:
        cur.close(); conn.close()


    runs = []
    total_runs = len(rows)
    passed_runs = 0
    total_assertions = 0
    passed_assertions = 0
    cat_counts = {}
    public_assertion_keys = {
        "app_count", "app_status", "reason_code", "decided_by", "audit_action",
        "eligibility_refused", "submission_blocked", "pilot_refusal",
        "days_waiting", "days_until_auto", "withdrawn_count", "new_pending_count",
    }

    for r in rows:
        run_id, persona_id, category, status, transcript, db_checks, error_msg, executed_at = r
        if status == "PASS":
            passed_runs += 1

        if category not in cat_counts:
            cat_counts[category] = {"total": 0, "pass": 0}
        cat_counts[category]["total"] += 1
        if status == "PASS":
            cat_counts[category]["pass"] += 1

        safe_checks = {}
        for key, check in (db_checks or {}).items():
            if (
                key in public_assertion_keys
                and isinstance(check, dict)
                and isinstance(check.get("passed"), bool)
                and all(
                    value is None or isinstance(value, (str, int, float, bool))
                    for value in (check.get("expected"), check.get("actual"))
                )
            ):
                safe_checks[key] = {
                    "expected": check.get("expected"),
                    "actual": check.get("actual"),
                    "passed": check["passed"],
                }
                total_assertions += 1
                passed_assertions += int(check["passed"])
            elif key in public_assertion_keys and isinstance(check, str):
                # Legacy rows contain only an opaque comparison string, so they
                # cannot contribute to a verified assertion count.
                safe_checks[key] = {"legacy": check}

        runs.append({
            "run_id": run_id,
            "persona_id": persona_id,
            "category": category,
            "status": status,
            # This route is public. Raw tool transcripts can contain full bank
            # numbers and contact details, so they stay in the protected DB only.
            "transcript": [],
            "db_checks": safe_checks,
            "error_msg": "Scenario execution failed; inspect protected records."
            if error_msg else "",
            "executed_at": executed_at.strftime("%Y-%m-%d %H:%M:%S") if executed_at else ""
        })

    pass_rate = round((passed_runs / total_runs * 100), 1) if total_runs > 0 else None

    return render_template(
        "eval_dashboard.html",
        runs=runs,
        total_runs=total_runs,
        passed_runs=passed_runs,
        total_assertions=total_assertions,
        passed_assertions=passed_assertions,
        pass_rate=pass_rate,
        cat_counts=cat_counts
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000, debug=False)
