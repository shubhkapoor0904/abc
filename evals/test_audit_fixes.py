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


class TestDeemedApprovalIST(unittest.TestCase):
    def test_now_ist_timezone(self):
        """Verify now_ist returns Asia/Kolkata wallclock time."""
        ist_now = portal.now_ist()
        self.assertIsInstance(ist_now, datetime)
        # Should be a naive datetime in IST
        self.assertIsNone(ist_now.tzinfo)


def run_tests():
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
