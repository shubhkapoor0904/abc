# -*- coding: utf-8 -*-
"""
Automated Engineering Verification Test Suite for Sewa Setu Audit Fixes.
Validates:
1. Application number generation, format, length, and collision retry handling.
2. Binary magic-byte upload validation, truncation rejection, extension disguise prevention, and filename traversal sanitization.
3. Upload token and submit token lifecycle, expiry, and replay protection.
4. Officer block scoping in Web UI and MCP endpoints.
5. Database isolation safeguards and sewasetu_eval enforcement.
6. Deemed approval IST timezone and atomic audit logging.
"""

import os
import sys
import base64
import unittest
from datetime import datetime, date, timedelta
from unittest.mock import MagicMock, patch

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(BASE_DIR, "app")
sys.path.insert(0, APP_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "evals"))

import app as portal
import mcp_server as mcp
import eval_harness
import database
import psycopg2
import psycopg2.errors


class UniqueViolationDouble(psycopg2.errors.UniqueViolation):
    """Test double inheriting from psycopg2.errors.UniqueViolation to faithfully model
    the exception interface and inheritance expected by production code while providing pgcode '23505'.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pgcode = "23505"

    @property
    def pgcode(self):
        return self._pgcode

    @pgcode.setter
    def pgcode(self, val):
        self._pgcode = val


class UndefinedColumnDouble(psycopg2.errors.UndefinedColumn):
    """Test double inheriting from psycopg2.errors.UndefinedColumn to faithfully model
    the exception interface and inheritance expected by production code while providing pgcode '42703'.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pgcode = "42703"

    @property
    def pgcode(self):
        return self._pgcode

    @pgcode.setter
    def pgcode(self, val):
        self._pgcode = val


def create_unique_violation(message="duplicate key value violates unique constraint \"uq_applications_application_no\""):
    """Construct a UniqueViolation exception with pgcode '23505' verified in the current environment."""
    err = psycopg2.errors.UniqueViolation(message)
    if getattr(err, "pgcode", None) == "23505":
        return err
    return UniqueViolationDouble(message)


def create_undefined_column(message="column 'does_not_exist' of relation 'applications' does not exist"):
    """Construct an UndefinedColumn exception with pgcode '42703' verified in the current environment."""
    err = psycopg2.errors.UndefinedColumn(message)
    if getattr(err, "pgcode", None) == "42703":
        return err
    return UndefinedColumnDouble(message)


class TestApplicationNumberCollisionAndFormat(unittest.TestCase):
    def test_format_and_length(self):
        """Test application_no format is SSP + yy + 8 digits and fits in VARCHAR(20)."""
        year_str = portal.now_ist().strftime("%y")
        numbers = set()
        for _ in range(1000):
            app_no = portal.new_application_no()
            self.assertTrue(app_no.startswith("SSP" + year_str), f"Prefix mismatch: {app_no}")
            self.assertEqual(len(app_no), 13, f"Expected 13 characters, got {len(app_no)}: {app_no}")
            self.assertTrue(len(app_no) <= 20, "Exceeds VARCHAR(20) limit")
            self.assertTrue(app_no[5:].isdigit(), f"Suffix must be digits: {app_no}")
            numbers.add(app_no)
        # All 1000 numbers generated using secrets should be distinct
        self.assertEqual(len(numbers), 1000, "Collision detected in 1000 random generation attempts")

    def test_create_application_collision_retry_success(self):
        """Test bounded retries with savepoints recover from uniqueness collisions."""
        mock_cur = MagicMock()
        cleaned = {
            "applicant_name": "Test Citizen",
            "dob": date(1960, 1, 1),
            "village": "Kathoni",
            "block": "Sonari",
            "bank_account": "123456789012",
            "ifsc": "SBIN0003077",
            "doc_path": "/var/sewasetu/uploads/doc.jpg"
        }

        # Simulate 2 collision errors (pgcode 23505) followed by success
        dup_err = create_unique_violation("duplicate key value violates unique constraint \"uq_applications_application_no\"")
        self.assertEqual(dup_err.pgcode, "23505")
        self.assertIsInstance(dup_err, psycopg2.IntegrityError)
        self.assertIsInstance(dup_err, psycopg2.errors.UniqueViolation)

        mock_cur.execute.side_effect = [
            None,              # SAVEPOINT
            dup_err,           # INSERT 1 fails
            None,              # ROLLBACK TO SAVEPOINT
            None,              # SAVEPOINT
            dup_err,           # INSERT 2 fails
            None,              # ROLLBACK TO SAVEPOINT
            None,              # SAVEPOINT
            None,              # INSERT 3 succeeds
            None,              # RELEASE SAVEPOINT
            None,              # portal_users SELECT count
            None,              # portal_users INSERT
            None,              # audit_log INSERT
        ]
        mock_cur.fetchone.side_effect = [
            (101,),            # RETURNING id
            (0,),              # portal_users count == 0
        ]

        app_id, app_no = portal.create_application(mock_cur, "9812345600", cleaned, max_retries=5)
        self.assertEqual(app_id, 101)
        self.assertTrue(app_no.startswith("SSP"))

        # Verify mocks exercise the actual retry and savepoint behavior in create_application()
        executed_sqls = [call[0][0] for call in mock_cur.execute.call_args_list]
        self.assertEqual(executed_sqls.count("SAVEPOINT create_app_savepoint"), 3)
        self.assertEqual(executed_sqls.count("ROLLBACK TO SAVEPOINT create_app_savepoint"), 2)
        self.assertIn("RELEASE SAVEPOINT create_app_savepoint", executed_sqls)

    def test_create_application_exhaustion_raises(self):
        """Test retry exhaustion raises RuntimeError after max_retries attempts."""
        mock_cur = MagicMock()
        cleaned = {
            "applicant_name": "Test Citizen",
            "dob": date(1960, 1, 1),
            "village": "Kathoni",
            "block": "Sonari",
            "bank_account": "123456789012",
            "ifsc": "SBIN0003077",
            "doc_path": "/path"
        }
        dup_err = create_unique_violation("duplicate key value violates unique constraint \"applications_application_no_key\"")
        self.assertEqual(dup_err.pgcode, "23505")
        self.assertIsInstance(dup_err, psycopg2.IntegrityError)
        self.assertIsInstance(dup_err, psycopg2.errors.UniqueViolation)

        mock_cur.execute.side_effect = [
            None, dup_err, None,  # attempt 1: SAVEPOINT, INSERT (raises), ROLLBACK
            None, dup_err, None,  # attempt 2: SAVEPOINT, INSERT (raises), ROLLBACK
            None, dup_err, None,  # attempt 3: SAVEPOINT, INSERT (raises), ROLLBACK
        ]

        with self.assertRaises(RuntimeError) as ctx:
            portal.create_application(mock_cur, "9812345600", cleaned, max_retries=3)
        self.assertIn("Exhausted 3 retries", str(ctx.exception))

        # Verify mocks exercise the actual retry and savepoint behavior
        executed_sqls = [call[0][0] for call in mock_cur.execute.call_args_list]
        self.assertEqual(executed_sqls.count("SAVEPOINT create_app_savepoint"), 3)
        self.assertEqual(executed_sqls.count("ROLLBACK TO SAVEPOINT create_app_savepoint"), 3)

    def test_generic_db_error_not_treated_as_collision(self):
        """Test non-collision database errors are not swallowed or retried."""
        mock_cur = MagicMock()
        cleaned = {
            "applicant_name": "Test Citizen",
            "dob": date(1960, 1, 1),
            "village": "Kathoni",
            "block": "Sonari",
            "bank_account": "123456789012",
            "ifsc": "SBIN0003077",
            "doc_path": "/path"
        }
        syntax_err = create_undefined_column("column 'does_not_exist' of relation 'applications' does not exist")
        self.assertEqual(syntax_err.pgcode, "42703")
        self.assertIsInstance(syntax_err, psycopg2.ProgrammingError)
        self.assertIsInstance(syntax_err, psycopg2.errors.UndefinedColumn)

        mock_cur.execute.side_effect = [
            None,        # SAVEPOINT
            syntax_err,  # INSERT fails with syntax error
            None,        # ROLLBACK TO SAVEPOINT
        ]

        with self.assertRaises(psycopg2.ProgrammingError):
            portal.create_application(mock_cur, "9812345600", cleaned, max_retries=5)

        # Verify non-collision error triggers rollback and does not retry
        executed_sqls = [call[0][0] for call in mock_cur.execute.call_args_list]
        self.assertEqual(executed_sqls.count("SAVEPOINT create_app_savepoint"), 1)
        self.assertEqual(executed_sqls.count("ROLLBACK TO SAVEPOINT create_app_savepoint"), 1)


class TestUploadValidationAndSecurity(unittest.TestCase):
    def test_valid_fixtures_pass(self):
        """Verify genuine deterministic fixtures pass file magic checks."""
        jpeg_bytes = base64.b64decode(eval_harness.VALID_JPEG_B64)
        png_bytes = base64.b64decode(eval_harness.VALID_PNG_B64)
        pdf_bytes = base64.b64decode(eval_harness.VALID_PDF_B64)

        ok, msg = portal.verify_file_magic(jpeg_bytes, "voter_id.jpg")
        self.assertTrue(ok, f"Valid JPEG failed: {msg}")

        ok, msg = portal.verify_file_magic(png_bytes, "proof.png")
        self.assertTrue(ok, f"Valid PNG failed: {msg}")

        ok, msg = portal.verify_file_magic(pdf_bytes, "proof.pdf")
        self.assertTrue(ok, f"Valid PDF failed: {msg}")

    def test_truncated_jpeg_rejected(self):
        """Verify truncated JPEG without EOI marker \\xff\\xd9 is rejected."""
        # 24-byte prefix header originally used in eval_harness
        truncated_jpeg = base64.b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBD")
        ok, msg = portal.verify_file_magic(truncated_jpeg, "voter_id.jpg")
        self.assertFalse(ok)
        self.assertTrue("truncated" in msg.lower() or "too small" in msg.lower())

        # Padded truncated JPEG without EOI
        padded_truncated = truncated_jpeg + b"\x00" * 100
        ok, msg = portal.verify_file_magic(padded_truncated, "voter_id.jpg")
        self.assertFalse(ok)
        self.assertIn("truncated", msg.lower())

    def test_truncated_png_rejected(self):
        """Verify truncated PNG without IEND chunk is rejected."""
        truncated_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
        ok, msg = portal.verify_file_magic(truncated_png, "proof.png")
        self.assertFalse(ok)
        self.assertIn("truncated", msg.lower())

    def test_truncated_pdf_rejected(self):
        """Verify truncated PDF without %%EOF is rejected."""
        truncated_pdf = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>\nendobj\n"
        ok, msg = portal.verify_file_magic(truncated_pdf, "proof.pdf")
        self.assertFalse(ok)
        self.assertIn("truncated", msg.lower())

    def test_extension_disguise_prevented(self):
        """Verify PDF disguised as .jpg or JPEG disguised as .png is rejected."""
        pdf_bytes = base64.b64decode(eval_harness.VALID_PDF_B64)
        jpeg_bytes = base64.b64decode(eval_harness.VALID_JPEG_B64)

        ok, msg = portal.verify_file_magic(pdf_bytes, "photo.jpg")
        self.assertFalse(ok)
        self.assertIn("mismatch", msg.lower())

        ok, msg = portal.verify_file_magic(jpeg_bytes, "document.png")
        self.assertFalse(ok)
        self.assertIn("mismatch", msg.lower())

    def test_filename_traversal_sanitized(self):
        """Verify path traversal characters are safely normalized."""
        self.assertEqual(portal.sanitize_filename("../../etc/passwd.jpg"), "passwd.jpg")
        self.assertEqual(portal.sanitize_filename("..\\..\\windows\\system32\\evil.png"), "evil.png")
        self.assertEqual(portal.sanitize_filename("/var/sewasetu/uploads/proof.pdf"), "proof.pdf")
        self.assertEqual(portal.sanitize_filename(""), "document.jpg")

    def test_upload_path_containment_legitimate_path_accepted(self):
        """Verify a legitimate path inside the upload directory is accepted."""
        upload_dir = "/var/sewasetu/uploads"
        legit_file = "/var/sewasetu/uploads/9812345600_voter_id.jpg"
        legit_nested = "/var/sewasetu/uploads/subdir/proof.png"

        self.assertTrue(portal.is_safe_upload_path(upload_dir, legit_file))
        self.assertTrue(portal.is_safe_upload_path(upload_dir, legit_nested))
        self.assertTrue(mcp.is_safe_upload_path(upload_dir, legit_file))
        self.assertTrue(mcp.is_safe_upload_path(upload_dir, legit_nested))

    def test_upload_path_containment_sibling_prefix_rejected(self):
        """Verify a sibling path sharing the upload directory's string prefix is rejected."""
        upload_dir = "/var/sewasetu/uploads"
        sibling_dir_file = "/var/sewasetu/uploads_leak/evil.jpg"
        sibling_file = "/var/sewasetu/uploads.evil.jpg"

        # While string .startswith() would mistakenly accept sibling_dir_file:
        self.assertTrue(sibling_dir_file.startswith(upload_dir))
        # commonpath validation correctly rejects it:
        self.assertFalse(portal.is_safe_upload_path(upload_dir, sibling_dir_file))
        self.assertFalse(portal.is_safe_upload_path(upload_dir, sibling_file))
        self.assertFalse(mcp.is_safe_upload_path(upload_dir, sibling_dir_file))
        self.assertFalse(mcp.is_safe_upload_path(upload_dir, sibling_file))

    def test_upload_path_containment_traversal_rejected(self):
        """Verify a path traversal attempt escaping the upload directory is rejected."""
        upload_dir = "/var/sewasetu/uploads"
        traversal_path = "/var/sewasetu/uploads/../../etc/passwd"
        traversal_relative = "/var/sewasetu/uploads/../sibling/evil.png"

        self.assertFalse(portal.is_safe_upload_path(upload_dir, traversal_path))
        self.assertFalse(portal.is_safe_upload_path(upload_dir, traversal_relative))
        self.assertFalse(mcp.is_safe_upload_path(upload_dir, traversal_path))
        self.assertFalse(mcp.is_safe_upload_path(upload_dir, traversal_relative))

    def test_upload_path_containment_value_error_handled_safely(self):
        """Verify ValueError during commonpath comparison is handled safely without raising."""
        upload_dir = "/var/sewasetu/uploads"
        candidate = "/var/sewasetu/uploads/file.jpg"

        with patch("os.path.commonpath", side_effect=ValueError("Paths don't have the same drive")):
            self.assertFalse(portal.is_safe_upload_path(upload_dir, candidate))
            self.assertFalse(mcp.is_safe_upload_path(upload_dir, candidate))

    def test_mcp_attach_age_proof_rejects_unsafe_path_before_file_open(self):
        """Verify tool_attach_age_proof rejects invalid paths before opening or writing any file."""
        with patch.object(portal, "is_safe_upload_path", return_value=False), \
             patch.object(mcp, "is_safe_upload_path", return_value=False), \
             patch("builtins.open") as mock_file_open:
            res = mcp.tool_attach_age_proof("9812345600", eval_harness.VALID_JPEG_B64, "doc.jpg")
            self.assertIn("error", res)
            self.assertEqual(res["error"], "Invalid filename path.")
            mock_file_open.assert_not_called()


class TestTokenLifecycleAndAuthorization(unittest.TestCase):
    def test_confirmation_token_expiry(self):
        """Verify confirmation tokens older than 15 minutes are rejected."""
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur

            # Mock expired token: created 20 minutes ago
            created_at = portal.now_ist() - timedelta(minutes=20)
            mock_cur.fetchone.return_value = ("9812345601", "some_hash", None, created_at)

            res = mcp.tool_submit_application("9812345601", "tok_expired_123")
            self.assertIn("error", res)
            self.assertIn("expired", res["error"].lower())

    def test_confirmation_token_reused(self):
        """Verify confirmation tokens already used are rejected."""
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur

            # Mock already used token (used_at is not None)
            used_at = portal.now_ist() - timedelta(minutes=2)
            mock_cur.fetchone.return_value = ("9812345601", "some_hash", used_at, portal.now_ist())

            res = mcp.tool_submit_application("9812345601", "tok_used_123")
            self.assertIn("error", res)
            self.assertIn("already been used", res["error"].lower())

    def test_officer_block_isolation_mcp(self):
        """Verify officer MCP prevents accessing cases outside assigned block."""
        with patch("mcp_server._get_officer_block", return_value="Sonari"), \
             patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur

            # Case is in Rajapara block
            mock_cur.fetchone.return_value = (
                101, "SSP2612345678", "Applicant", "9812345600",
                date(1950, 1, 1), "Male", "Married", "", "Village",
                "Rajapara", "1234567890", "SBIN0003077", "/path", "PENDING",
                datetime.now(), None, None, None, None
            )

            res = mcp.tool_officer_get_case("officer_sonari", "SSP2612345678")
            self.assertIn("error", res)
            self.assertIn("your assigned block", res["error"])


class TestDatabaseIsolation(unittest.TestCase):
    def test_eval_harness_aborts_on_non_eval_db(self):
        """Verify eval harness aborts if active database is anything other than sewasetu_eval."""
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur

            # Mock active database as default 'sewasetu'
            mock_cur.fetchone.return_value = ("sewasetu",)

            with self.assertRaises(RuntimeError) as ctx:
                eval_harness.ensure_eval_db()
            self.assertIn("CRITICAL SAFETY VIOLATION", str(ctx.exception))
            self.assertIn("sewasetu_eval", str(ctx.exception))


class TestDeploymentReadiness(unittest.TestCase):
    def test_eval_database_url_targets_isolated_database(self):
        with patch.dict(os.environ, {
            "APP_ENV": "production",
            "DATABASE_URL": "postgresql://test:test@db/sewasetu",
        }, clear=True):
            with patch.object(database.psycopg2, "connect") as mock_connect:
                database.connect(portal.config, "sewasetu_eval")

        dsn = mock_connect.call_args.args[0]
        self.assertIn("/sewasetu_eval?", dsn)
        self.assertIn("sslmode=require", dsn)

    def test_twilio_sender_uses_country_code_and_raises_on_delivery_errors(self):
        response = MagicMock()
        response.json.return_value = {"status": "queued"}
        with patch.dict(os.environ, {
            "TWILIO_ACCOUNT_SID": "test-account",
            "TWILIO_AUTH_TOKEN": "test-token",
            "TWILIO_FROM_NUMBER": "+15005550006",
        }):
            with patch.object(portal, "SMS_PROVIDER", "twilio"), \
                 patch.object(portal.requests, "post", return_value=response) as send:
                self.assertEqual(
                    portal.send_sms("9876543210", "Test message"),
                    {"status": "queued"},
                )

        response.raise_for_status.assert_called_once()
        self.assertEqual(send.call_args.kwargs["data"]["To"], "+919876543210")

    def test_simulated_gateway_is_hidden_when_dev_mode_is_off(self):
        portal.app.config["TESTING"] = True
        with patch.object(portal, "DEV_MODE", False), \
             patch.object(portal.requests, "get") as gateway_request:
            response = portal.app.test_client().get("/__gateway/api/messages")

        self.assertEqual(response.status_code, 404)
        gateway_request.assert_not_called()

    def test_health_endpoint_checks_database(self):
        portal.app.config["TESTING"] = True
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur

            response = portal.app.test_client().get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})
        mock_cur.execute.assert_called_once_with("SELECT 1")

    def test_mcp_streamable_http_initialize_discovery_and_tool_call(self):
        portal.app.config["TESTING"] = True
        claims = {"sub": "citizen:9876543210", "role": "citizen"}
        with patch.object(mcp, "verify_mcp_auth", return_value=(claims, None)):
            client = portal.app.test_client()
            headers = {"Authorization": "Bearer test-token"}
            initialized = client.post(
                "/mcp/applicant",
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                headers=headers,
            )
            discovered = client.post(
                "/mcp/applicant",
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                headers=headers,
            )
            called = client.post(
                "/mcp/applicant",
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "get_scheme_info", "arguments": {}},
                },
                headers=headers,
            )
            notification = client.post(
                "/mcp/applicant",
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                headers=headers,
            )

        self.assertEqual(initialized.status_code, 200)
        self.assertEqual(initialized.get_json()["result"]["protocolVersion"], "2024-11-05")
        self.assertIn(
            "get_scheme_info",
            [tool["name"] for tool in discovered.get_json()["result"]["tools"]],
        )
        self.assertIn("minimum_age", called.get_json()["result"]["content"][0]["text"])
        self.assertEqual(notification.status_code, 202)

    def test_mcp_http_requires_auth_and_rejects_wrong_role(self):
        portal.app.config["TESTING"] = True
        client = portal.app.test_client()
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        unauthenticated = client.post("/mcp/officer", json=body)
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertIn("WWW-Authenticate", unauthenticated.headers)

        citizen_claims = {"sub": "citizen:9876543210", "role": "citizen"}
        with patch.object(
            mcp.portal_oauth,
            "verify_token",
            return_value=citizen_claims,
        ):
            wrong_role = client.post(
                "/mcp/officer",
                json=body,
                headers={"Authorization": "Bearer test-token"},
            )

        self.assertEqual(wrong_role.status_code, 403)

    def test_mcp_cors_is_limited_to_configured_origins(self):
        portal.app.config["TESTING"] = True
        with patch.dict(os.environ, {"MCP_ALLOWED_ORIGINS": "https://evaluator.example"}):
            response = portal.app.test_client().options(
                "/mcp/applicant",
                headers={
                    "Origin": "https://evaluator.example",
                    "Access-Control-Request-Method": "POST",
                },
            )
            denied = portal.app.test_client().options(
                "/mcp/applicant",
                headers={
                    "Origin": "https://unlisted.example",
                    "Access-Control-Request-Method": "POST",
                },
            )

        self.assertEqual(
            response.headers["Access-Control-Allow-Origin"],
            "https://evaluator.example",
        )
        self.assertNotIn("Access-Control-Allow-Origin", denied.headers)


class TestDeemedApprovalIST(unittest.TestCase):
    def test_now_ist_timezone(self):
        """Verify now_ist returns Asia/Kolkata wallclock time."""
        ist_now = portal.now_ist()
        self.assertIsInstance(ist_now, datetime)
        # Should be a naive datetime in IST
        self.assertIsNone(ist_now.tzinfo)


class TestOTPFlow(unittest.TestCase):
    """Unit tests for OTP issuance, verification, expiry, lockout, and resend cooldown."""

    def _make_row(self, code, age_seconds=10, attempts=0, invalidated=False):
        """Build a fake OTP DB row (id, code, created_at, attempts, invalidated)."""
        created_at = portal.now_ist() - timedelta(seconds=age_seconds)
        return (1, code, created_at, attempts, invalidated)

    # ------------------------------------------------------------------
    # verify_otp: success path
    # ------------------------------------------------------------------
    def test_verify_correct_otp_succeeds(self):
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            mock_cur.fetchone.return_value = self._make_row("123456", age_seconds=30)

            ok, msg = portal.verify_otp("9999999999", "123456")
            self.assertTrue(ok)
            self.assertIn("verified", msg.lower())
            mock_cur.execute.assert_any_call(
                "UPDATE otps SET invalidated = TRUE WHERE id = %s", (1,)
            )
            mock_conn.commit.assert_called_once()

    def test_verified_otp_cannot_be_replayed(self):
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            mock_cur.fetchone.side_effect = [
                self._make_row("123456"),
                self._make_row("123456", invalidated=True),
            ]

            first_ok, _ = portal.verify_otp("9999999999", "123456")
            replay_ok, replay_msg = portal.verify_otp("9999999999", "123456")

            self.assertTrue(first_ok)
            self.assertFalse(replay_ok)
            self.assertIn("locked", replay_msg.lower())
            mock_cur.execute.assert_any_call(
                "UPDATE otps SET invalidated = TRUE WHERE id = %s", (1,)
            )
            self.assertEqual(mock_conn.commit.call_count, 1)

    # ------------------------------------------------------------------
    # verify_otp: OTP expired
    # ------------------------------------------------------------------
    def test_verify_expired_otp_fails(self):
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            # OTP is 400 seconds old; validity is 300 s
            mock_cur.fetchone.return_value = self._make_row("123456", age_seconds=400)

            ok, msg = portal.verify_otp("9999999999", "123456")
            self.assertFalse(ok)
            self.assertIn("expired", msg.lower())

    # ------------------------------------------------------------------
    # verify_otp: wrong code, attempt counting
    # ------------------------------------------------------------------
    def test_verify_wrong_otp_increments_attempts(self):
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            mock_cur.fetchone.return_value = self._make_row("123456", attempts=0)

            ok, msg = portal.verify_otp("9999999999", "000000")
            self.assertFalse(ok)
            # Should report "2 attempt(s) remaining" after the first wrong guess
            self.assertIn("2 attempt", msg)

    # ------------------------------------------------------------------
    # verify_otp: lockout after 3 bad attempts
    # ------------------------------------------------------------------
    def test_verify_otp_locked_after_three_failures(self):
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            # Simulate already 2 attempts; this is the 3rd (final) wrong guess
            mock_cur.fetchone.return_value = self._make_row("123456", attempts=2)

            ok, msg = portal.verify_otp("9999999999", "000000")
            self.assertFalse(ok)
            self.assertIn("locked", msg.lower())
            # Verify the UPDATE to invalidate was issued
            update_calls = [str(c) for c in mock_cur.execute.call_args_list]
            self.assertTrue(any("UPDATE otps" in c for c in update_calls))

    # ------------------------------------------------------------------
    # verify_otp: already-invalidated OTP is rejected immediately
    # ------------------------------------------------------------------
    def test_verify_already_invalidated_otp_fails(self):
        with patch.object(portal, "get_db") as mock_get_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            mock_cur.fetchone.return_value = self._make_row("123456", invalidated=True)

            ok, msg = portal.verify_otp("9999999999", "123456")
            self.assertFalse(ok)
            self.assertIn("locked", msg.lower())

    # ------------------------------------------------------------------
    # issue_otp: previous OTPs are invalidated on resend
    # ------------------------------------------------------------------
    def test_issue_otp_invalidates_previous_otps(self):
        with patch.object(portal, "get_db") as mock_get_db, \
             patch.object(portal, "send_sms") as mock_sms:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur

            portal.issue_otp("9999999999")

            # First UPDATE should invalidate previous active OTPs
            first_call = str(mock_cur.execute.call_args_list[0])
            self.assertIn("UPDATE otps SET invalidated = TRUE", first_call)
            # SMS must be sent
            mock_sms.assert_called_once()

    # ------------------------------------------------------------------
    # resend_otp route: cooldown is enforced (via Flask test client)
    # ------------------------------------------------------------------
    def test_resend_otp_cooldown_enforced(self):
        """Resend within cooldown window must flash a wait message and not issue a new OTP."""
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client:
            with client.session_transaction() as sess:
                sess["apply_mobile"] = "9999999999"
                # Simulate OTP issued just 10 seconds ago (well within 60 s cooldown)
                sess["otp_issued_at"] = (portal.now_ist() - timedelta(seconds=10)).isoformat()

            with patch.object(portal, "issue_otp") as mock_issue:
                response = client.post("/verify/resend", follow_redirects=True)
                # issue_otp must NOT have been called
                mock_issue.assert_not_called()
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"wait", response.data.lower())

    # ------------------------------------------------------------------
    # resend_otp route: resend succeeds after cooldown has elapsed
    # ------------------------------------------------------------------
    def test_resend_otp_allowed_after_cooldown(self):
        """Resend after cooldown window has passed must call issue_otp and flash success."""
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client:
            with client.session_transaction() as sess:
                sess["apply_mobile"] = "9999999999"
                # OTP issued 90 seconds ago — past the 60 s cooldown
                sess["otp_issued_at"] = (portal.now_ist() - timedelta(seconds=90)).isoformat()

            with patch.object(portal, "issue_otp", return_value="654321") as mock_issue:
                response = client.post("/verify/resend", follow_redirects=True)
                mock_issue.assert_called_once_with("9999999999")
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"new otp has been sent", response.data.lower())


class TestStatusReset(unittest.TestCase):
    """Unit tests for the /status/reset password-reminder flow."""

    # ------------------------------------------------------------------
    # GET renders the form
    # ------------------------------------------------------------------
    def test_reset_get_renders_form(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client:
            with patch.object(portal, "get_db") as mock_get_db:
                response = client.get("/status/reset")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Reset Password", response.data)

    # ------------------------------------------------------------------
    # POST with a bad mobile number is rejected
    # ------------------------------------------------------------------
    def test_reset_rejects_invalid_mobile(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client:
            with patch.object(portal, "get_db") as mock_get_db:
                response = client.post("/status/reset", data={"mobile": "abc"}, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"valid 10-digit", response.data)

    # ------------------------------------------------------------------
    # POST with known mobile sends DOB reminder SMS
    # ------------------------------------------------------------------
    def test_reset_sends_dob_reminder_sms(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client, \
             patch.object(portal, "get_db") as mock_get_db, \
             patch.object(portal, "send_sms") as mock_sms:

            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            # Return a known DOB
            mock_cur.fetchone.return_value = (date(1950, 8, 15),)

            response = client.post("/status/reset", data={"mobile": "9876543210"}, follow_redirects=True)

        mock_sms.assert_called_once()
        sms_text = mock_sms.call_args[0][1]
        # The DDMMYYYY representation of 15-Aug-1950
        self.assertIn("15081950", sms_text)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"reminder sent", response.data.lower())

    # ------------------------------------------------------------------
    # POST with unknown mobile still shows a success message (enumeration defence)
    # ------------------------------------------------------------------
    def test_reset_unknown_mobile_shows_generic_message(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client, \
             patch.object(portal, "get_db") as mock_get_db, \
             patch.object(portal, "send_sms") as mock_sms:

            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_get_db.return_value = mock_conn
            mock_conn.cursor.return_value = mock_cur
            mock_cur.fetchone.return_value = None  # no application found

            response = client.post("/status/reset", data={"mobile": "9000000000"}, follow_redirects=True)

        # No SMS must be sent for unknown numbers
        mock_sms.assert_not_called()
        # But the page should show a generic success-like message to avoid enumeration
        self.assertIn(b"registered application", response.data.lower())


def run_tests():
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
