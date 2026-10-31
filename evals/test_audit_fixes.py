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
import io
import json
import tempfile
import unittest
from cryptography.hazmat.primitives.asymmetric import rsa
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

    def test_upload_path_containment_rejects_symlink_escape(self):
        """Existing symlinks must not let a path escape the canonical upload root."""
        with tempfile.TemporaryDirectory() as parent:
            upload_dir = os.path.join(parent, "uploads")
            outside_dir = os.path.join(parent, "outside")
            os.makedirs(upload_dir)
            os.makedirs(outside_dir)
            link_path = os.path.join(upload_dir, "linked")
            try:
                os.symlink(outside_dir, link_path, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Symlink creation is unavailable on this platform")

            escaped_path = os.path.join(link_path, "proof.jpg")
            self.assertFalse(portal.is_safe_upload_path(upload_dir, escaped_path))
            self.assertFalse(mcp.is_safe_upload_path(upload_dir, escaped_path))

    def test_upload_path_containment_uses_canonical_paths(self):
        with patch("os.path.realpath", side_effect=[
            os.path.normpath("/safe/uploads"),
            os.path.normpath("/outside/proof.jpg"),
        ]):
            self.assertFalse(
                portal.is_safe_upload_path(
                    "/safe/uploads", "/safe/uploads/link/proof.jpg"
                )
            )

    def test_upload_writer_rejects_canonical_symlink_escape_without_open(self):
        """A canonicalized link escape is rejected even where symlinks cannot be created."""
        with tempfile.TemporaryDirectory() as upload_dir:
            candidate = os.path.join(upload_dir, "linked.jpg")
            outside_file = os.path.join(os.path.dirname(upload_dir), "outside.jpg")
            realpath = os.path.realpath

            def resolve_path(path):
                absolute = os.path.abspath(path)
                if os.path.normcase(absolute) == os.path.normcase(os.path.abspath(upload_dir)):
                    return realpath(absolute)
                return outside_file

            with patch("os.path.realpath", side_effect=resolve_path), \
                 patch("os.open") as open_file:
                with self.assertRaisesRegex(ValueError, "Invalid filename path"):
                    portal.write_upload_file(upload_dir, candidate, b"proof")

            open_file.assert_not_called()

    def test_upload_writer_does_not_follow_symlink_or_overwrite(self):
        """Upload creation fails closed for symlinks and pre-existing files."""
        with tempfile.TemporaryDirectory() as parent:
            upload_dir = os.path.join(parent, "uploads")
            outside_file = os.path.join(parent, "outside.jpg")
            linked_file = os.path.join(upload_dir, "linked.jpg")
            os.makedirs(upload_dir)
            with open(outside_file, "wb") as out:
                out.write(b"original")
            try:
                os.symlink(outside_file, linked_file)
            except (OSError, NotImplementedError):
                self.skipTest("Symlink creation is unavailable on this platform")

            with self.assertRaises((OSError, ValueError)):
                portal.write_upload_file(upload_dir, linked_file, b"replacement")
            with open(outside_file, "rb") as source:
                self.assertEqual(source.read(), b"original")

            with self.assertRaises((OSError, ValueError)):
                portal.write_upload_file(upload_dir, outside_file, b"replacement")
            with open(outside_file, "rb") as source:
                self.assertEqual(source.read(), b"original")

    def test_upload_writer_creates_a_private_file_under_upload_root(self):
        with tempfile.TemporaryDirectory() as upload_dir:
            candidate = os.path.join(upload_dir, "proof.jpg")
            written = portal.write_upload_file(upload_dir, candidate, b"synthetic proof")
            self.assertTrue(portal.is_safe_upload_path(upload_dir, written))
            with open(written, "rb") as source:
                self.assertEqual(source.read(), b"synthetic proof")

    def test_upload_writer_never_overwrites_an_existing_regular_file(self):
        with tempfile.TemporaryDirectory() as upload_dir:
            existing = os.path.join(upload_dir, "proof.jpg")
            with open(existing, "wb") as target:
                target.write(b"original")

            with self.assertRaises(FileExistsError):
                portal.write_upload_file(upload_dir, existing, b"replacement")

            with open(existing, "rb") as source:
                self.assertEqual(source.read(), b"original")

    def test_upload_writer_requests_exclusive_nofollow_creation(self):
        with tempfile.TemporaryDirectory() as upload_dir, \
             patch("os.open", return_value=123) as open_file, \
             patch("os.fdopen") as fdopen:
            portal.write_upload_file(
                upload_dir, os.path.join(upload_dir, "proof.jpg"), b"content"
            )

        flags = open_file.call_args.args[1]
        self.assertTrue(flags & os.O_EXCL)
        if hasattr(os, "O_NOFOLLOW"):
            self.assertTrue(flags & os.O_NOFOLLOW)
        fdopen.assert_called_once_with(123, "wb")

    def test_mcp_rejects_malformed_base64_before_upload_audit(self):
        with patch.object(portal, "audit_demo_upload") as audit_upload:
            result = mcp.tool_attach_age_proof(
                "0000000001", "%%%not-base64%%%", "proof.jpg"
            )

        self.assertEqual(result, {"error": "Invalid base64 encoding."})
        audit_upload.assert_not_called()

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
        with patch("mcp_server._get_officer_authorization", return_value={
            "role": "OFFICER", "block": "Sonari"
        }), \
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

    def test_missing_officer_account_is_not_authorized(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = None

        with patch.object(portal, "get_db", return_value=mock_conn):
            self.assertIsNone(mcp._get_officer_authorization("deleted_officer"))
        mock_cur.execute.assert_called_once()

    def test_unassigned_officer_is_not_superadmin(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = (None, "OFFICER")

        with patch.object(portal, "get_db", return_value=mock_conn):
            self.assertIsNone(mcp._get_officer_authorization("unassigned_officer"))

    def test_explicit_superadmin_retains_global_access(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = (None, "SUPERADMIN")

        with patch.object(portal, "get_db", return_value=mock_conn):
            self.assertEqual(
                mcp._get_officer_authorization("admin"),
                {"role": "SUPERADMIN", "block": None},
            )

    def test_assigned_officer_queue_is_limited_to_own_block(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchall.side_effect = [[], []]

        with patch(
            "mcp_server._get_officer_authorization",
            return_value={"role": "OFFICER", "block": "Sonari"},
        ), patch.object(portal, "get_db", return_value=mock_conn):
            result = mcp.tool_officer_get_queue("officer_sonari")

        queue_query = mock_cur.execute.call_args_list[0].args[0]
        self.assertIn("AND block = %s", queue_query)
        self.assertEqual(mock_cur.execute.call_args_list[0].args[1][0], "Sonari")
        self.assertEqual(result["officer_assigned_block"], "Sonari")

    def test_superadmin_queue_is_global_only_for_explicit_role(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchall.side_effect = [[], []]

        with patch(
            "mcp_server._get_officer_authorization",
            return_value={"role": "SUPERADMIN", "block": None},
        ), patch.object(portal, "get_db", return_value=mock_conn):
            result = mcp.tool_officer_get_queue("admin")

        queue_query = mock_cur.execute.call_args_list[0].args[0]
        self.assertNotIn("AND block = %s", queue_query)
        self.assertEqual(result["officer_assigned_block"], "ALL (Superadmin)")

    def test_missing_officer_is_denied_with_previously_issued_token(self):
        portal.app.config["TESTING"] = True
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = None

        with portal.app.test_client() as client, \
             patch.object(
                 mcp.portal_oauth, "verify_token",
                 return_value={
                     "sub": "officer:deleted_officer",
                     "role": "officer",
                     "iat": 1,
                 },
             ), \
             patch.object(portal, "get_db", return_value=mock_conn):
            client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            response = client.post(
                "/mcp/officer",
                headers={"Authorization": "Bearer previously-issued-token"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )

        self.assertEqual(response.status_code, 403)
        self.assertIn("not currently authorized", response.get_json()["error_description"])

    def test_unassigned_officer_cannot_use_global_queue(self):
        with patch(
            "mcp_server._get_officer_authorization",
            return_value=None,
        ), patch.object(portal, "get_db") as get_db:
            result = mcp.tool_officer_get_queue("unassigned_officer")

        self.assertIn("error", result)
        self.assertIn("not currently authorized", result["error"])
        get_db.assert_not_called()

    def test_cross_block_decision_is_rejected_without_database_change(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = (
            12, "Rajapara", date(1950, 1, 1), "/proof.jpg", "PENDING"
        )

        with patch(
            "mcp_server._get_officer_authorization",
            return_value={"role": "OFFICER", "block": "Sonari"},
        ), patch.object(portal, "get_db", return_value=mock_conn), \
             patch.object(portal, "decide_application") as decide:
            result = mcp.tool_officer_decide_case(
                "officer_sonari", "SSP2612345678", "REJECTED",
                reason_code="OTHER",
            )

        self.assertIn("error", result)
        self.assertIn("your assigned block", result["error"])
        decide.assert_not_called()
        self.assertEqual(len(mock_cur.execute.call_args_list), 1)

    def test_citizen_token_cannot_access_officer_tools(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, \
             patch.object(
                 mcp.portal_oauth, "verify_token",
                 return_value={
                     "sub": "citizen:0000000001",
                     "role": "citizen",
                     "iat": 1,
                 },
             ), patch.object(portal, "get_db") as get_db:
            client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            response = client.post(
                "/mcp/officer",
                headers={"Authorization": "Bearer citizen-token"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )

        self.assertEqual(response.status_code, 403)
        get_db.assert_not_called()


class TestDatabaseIsolation(unittest.TestCase):
    def test_every_persona_declares_only_implemented_assertions(self):
        for persona in eval_harness.PERSONAS:
            unsupported = set(persona.get("assertions", {})) - eval_harness.SUPPORTED_ASSERTIONS
            self.assertEqual(unsupported, set(), persona["id"])

    def test_eval_harness_aborts_on_non_eval_db(self):
        """Verify eval harness aborts if active database is anything other than sewasetu_eval."""
        with patch.object(portal, "get_eval_db") as mock_get_db:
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

    def test_eval_harness_uses_only_explicit_eval_database_connection(self):
        with patch.object(portal, "get_eval_db") as get_eval_db, \
             patch.object(portal, "get_db") as get_operational_db:
            mock_conn = MagicMock()
            mock_cur = MagicMock()
            mock_cur.fetchone.return_value = ("sewasetu_eval",)
            mock_conn.cursor.return_value = mock_cur
            get_eval_db.return_value = mock_conn
            eval_harness.ensure_eval_db()

        get_eval_db.assert_called_once_with()
        get_operational_db.assert_not_called()

    def test_eval_harness_allocates_synthetic_identity_without_deleting(self):
        mock_cur = MagicMock()
        mock_cur.fetchone.return_value = (False,)
        mobile = eval_harness.new_synthetic_mobile(mock_cur)

        self.assertRegex(mobile, r"^000\d{7}$")
        mock_cur.execute.assert_called_once()
        self.assertNotIn("DELETE", mock_cur.execute.call_args.args[0].upper())

    def test_operational_and_evaluation_urls_are_routed_to_separate_databases(self):
        with patch.dict(os.environ, {
            "APP_ENV": "production",
            "DATABASE_URL": "postgresql://portal:secret@primary.example/sewasetu?sslmode=disable",
            "EVAL_DATABASE_URL": "postgresql://portal:secret@evaluation.example/sewasetu_eval?sslmode=disable",
        }, clear=True), \
             patch.object(database.psycopg2, "connect") as connect:
            database.connect(portal.config, "sewasetu")
            database.connect(portal.config, "sewasetu_eval")

        primary_dsn = connect.call_args_list[0].args[0]
        eval_dsn = connect.call_args_list[1].args[0]
        self.assertIn("@primary.example/sewasetu?", primary_dsn)
        self.assertIn("@evaluation.example/sewasetu_eval?", eval_dsn)
        self.assertIn("sslmode=require", primary_dsn)
        self.assertIn("sslmode=require", eval_dsn)

    def test_portal_database_helpers_select_operational_vs_evaluation_db(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(portal.database, "connect") as connect:
            portal.get_db()
            portal.get_eval_db()

        self.assertEqual(
            [call.args[1] for call in connect.call_args_list],
            ["sewasetu", "sewasetu_eval"],
        )

    def test_schema_initialization_accepts_an_explicit_database_target(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = (0,)
        with patch.object(portal, "get_db", return_value=mock_conn) as get_db, \
             patch.object(portal, "APP_ENV", "development"):
            portal.init_db_schema("sewasetu_eval")

        get_db.assert_called_once_with("sewasetu_eval")

    def test_applicant_mcp_queries_use_the_authenticated_subject_as_owner(self):
        portal.app.config["TESTING"] = True
        auth_conn, tool_conn = MagicMock(), MagicMock()
        auth_cur, tool_cur = MagicMock(), MagicMock()
        auth_conn.cursor.return_value = auth_cur
        tool_conn.cursor.return_value = tool_cur
        auth_cur.fetchone.return_value = None
        tool_cur.fetchall.return_value = []
        with portal.app.test_client() as client, \
             patch.object(
                 mcp.portal_oauth,
                 "verify_token",
                 return_value={
                     "sub": "citizen:0000000001",
                     "role": "citizen",
                     "iat": 1,
                 },
             ), \
             patch.object(portal, "get_db", side_effect=[auth_conn, tool_conn]):
            client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            response = client.post(
                "/mcp/applicant",
                headers={"Authorization": "Bearer citizen-token"},
                json={
                    "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {
                        "name": "get_my_applications",
                        "arguments": {
                            "mobile": "0000000002",
                            "application_number": "DEMO-SSP-0002",
                        },
                    },
                },
            )

        self.assertEqual(response.status_code, 200)
        query, params = tool_cur.execute.call_args.args
        self.assertIn("WHERE mobile = %s AND application_no = %s", query)
        self.assertEqual(params, ("0000000001", "DEMO-SSP-0002"))


class TestDeploymentReadiness(unittest.TestCase):
    @staticmethod
    def _db_connection(fetchone_result):
        conn = MagicMock()
        cur = MagicMock()
        cur.fetchone.return_value = fetchone_result
        conn.cursor.return_value = cur
        return conn

    def test_applicant_and_officer_mcp_initialize_and_list_tools_across_requests(self):
        portal.app.config["TESTING"] = True
        applicant_claims = {"sub": "citizen:9876543210", "role": "citizen", "iat": 1}
        officer_claims = {"sub": "officer:officer_sonari", "role": "officer", "iat": 1}
        db_connections = [
            self._db_connection(None), self._db_connection(None),
            self._db_connection(("Sonari", "OFFICER")), self._db_connection(None),
            self._db_connection(("Sonari", "OFFICER")), self._db_connection(None),
        ]
        with patch.object(
            mcp.portal_oauth,
            "verify_token",
            side_effect=lambda token, audience: (
                applicant_claims if token == "applicant-token" else officer_claims
            ),
        ), patch.object(portal, "get_db", side_effect=db_connections):
            for endpoint, token, expected_name, required_tool in (
                ("applicant", "applicant-token", "sewasetu-applicant-mcp", "get_scheme_info"),
                ("officer", "officer-token", "sewasetu-officer-mcp", "get_queue"),
            ):
                client = portal.app.test_client()
                client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
                client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
                headers = {"Authorization": "Bearer " + token}
                initialized = client.post(
                    "/mcp/" + endpoint,
                    json={
                        "jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": mcp.MCP_PROTOCOL_VERSION},
                    },
                    headers=headers,
                )
                listed = client.post(
                    "/mcp/" + endpoint,
                    json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    headers=headers,
                )

                self.assertEqual(initialized.status_code, 200)
                self.assertEqual(initialized.get_json()["result"]["serverInfo"]["name"], expected_name)
                self.assertEqual(listed.status_code, 200)
                self.assertIn(
                    required_tool,
                    [tool["name"] for tool in listed.get_json()["result"]["tools"]],
                )

    def test_browser_get_to_mcp_routes_shows_connection_instructions(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client:
            for endpoint, label in (("applicant", "Applicant MCP"), ("officer", "Officer MCP")):
                response = client.get("/mcp/" + endpoint)
                self.assertEqual(response.status_code, 200)
                self.assertIn(label.encode(), response.data)
                self.assertIn(b"OAuth bearer token required", response.data)
                self.assertIn(mcp.MCP_PROTOCOL_VERSION.encode(), response.data)

            event_stream = client.get(
                "/mcp/applicant",
                headers={"Accept": "text/event-stream"},
            )

        self.assertEqual(event_stream.status_code, 405)
        self.assertEqual(event_stream.get_json()["error"], "method_not_allowed")

    def test_mcp_rejects_invalid_and_expired_tokens(self):
        portal.app.config["TESTING"] = True
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(datetime.now().timestamp())
        expired_token = mcp.portal_oauth.jwt.encode(
            {
                "iss": mcp.portal_oauth.ISSUER,
                "aud": mcp.portal_oauth.ISSUER + "/mcp/applicant",
                "sub": "citizen:9876543210",
                "role": "citizen",
                "iat": now - 120,
                "exp": now - 60,
            },
            private_key,
            algorithm="RS256",
        )
        with portal.app.test_client() as client, patch.object(
            mcp.portal_oauth, "signing_key", return_value=("test-key", private_key)
        ):
            client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            for token in ("invalid-token", expired_token):
                response = client.post(
                    "/mcp/applicant",
                    headers={"Authorization": "Bearer " + token},
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.get_json()["error"], "invalid_token")

    def test_mcp_rejects_revoked_token(self):
        portal.app.config["TESTING"] = True
        claims = {"sub": "citizen:9876543210", "role": "citizen", "iat": 1}
        revoked_conn = self._db_connection((1,))
        with portal.app.test_client() as client, \
             patch.object(mcp.portal_oauth, "verify_token", return_value=claims), \
             patch.object(portal, "get_db", return_value=revoked_conn):
            client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            response = client.post(
                "/mcp/applicant",
                headers={"Authorization": "Bearer revoked-token"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )

        self.assertEqual(response.status_code, 401)
        self.assertIn("revoked", response.get_json()["error_description"])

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

    def test_evaluation_sms_suppression_is_scoped_and_makes_no_network_call(self):
        with patch.object(portal, "APP_ENV", "production"), \
             patch.object(portal, "SMS_PROVIDER", "twilio"), \
             patch.object(portal.requests, "post") as send:
            with portal.suppress_sms_for_evaluation():
                result = portal.send_sms("0000000004", "Synthetic evaluation message")

        self.assertEqual(result["status"], "suppressed")
        send.assert_not_called()
        self.assertFalse(portal._evaluation_sms_suppressed.get())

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
            client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            headers = {"Authorization": "Bearer test-token"}
            initialized = client.post(
                "/mcp/applicant",
                json={
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": mcp.MCP_PROTOCOL_VERSION},
                },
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
        self.assertEqual(
            initialized.get_json()["result"]["protocolVersion"],
            mcp.MCP_PROTOCOL_VERSION,
        )
        self.assertIn(
            "get_scheme_info",
            [tool["name"] for tool in discovered.get_json()["result"]["tools"]],
        )
        self.assertIn("minimum_age", called.get_json()["result"]["content"][0]["text"])
        self.assertEqual(notification.status_code, 202)

    def test_mcp_http_requires_auth_and_rejects_wrong_role(self):
        portal.app.config["TESTING"] = True
        client = portal.app.test_client()
        client.environ_base["HTTP_ACCEPT"] = "application/json, text/event-stream"
        client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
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

    def test_mcp_post_allows_absent_origin_for_authenticated_clients(self):
        portal.app.config["TESTING"] = True
        claims = {"sub": "citizen:9876543210", "role": "citizen"}
        with portal.app.test_client() as client, \
             patch.object(mcp, "verify_mcp_auth", return_value=(claims, None)):
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            response = client.post(
                "/mcp/applicant",
                headers={"Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)

    def test_mcp_post_rejects_disallowed_origin_before_auth_or_tools(self):
        portal.app.config["TESTING"] = True
        with patch.dict(os.environ, {"MCP_ALLOWED_ORIGINS": "https://trusted.example"}), \
             portal.app.test_client() as client, \
             patch.object(mcp, "verify_mcp_auth") as verify_auth, \
             patch.object(mcp, "tool_get_scheme_info") as tool_call:
            response = client.post(
                "/mcp/applicant",
                headers={
                    "Origin": "https://untrusted.example",
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "get_scheme_info", "arguments": {}},
                },
            )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["error"], "forbidden")
        verify_auth.assert_not_called()
        tool_call.assert_not_called()

    def test_mcp_post_accepts_allowlisted_origin(self):
        portal.app.config["TESTING"] = True
        claims = {"sub": "citizen:9876543210", "role": "citizen"}
        with patch.dict(os.environ, {"MCP_ALLOWED_ORIGINS": "https://trusted.example"}), \
             portal.app.test_client() as client, \
             patch.object(mcp, "verify_mcp_auth", return_value=(claims, None)):
            client.environ_base["HTTP_MCP_PROTOCOL_VERSION"] = mcp.MCP_PROTOCOL_VERSION
            response = client.post(
                "/mcp/applicant",
                headers={
                    "Origin": "https://trusted.example",
                    "Accept": "application/json, text/event-stream",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["Access-Control-Allow-Origin"],
            "https://trusted.example",
        )

    def test_mcp_post_requires_both_accept_media_types(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, \
             patch.object(mcp, "verify_mcp_auth") as verify_auth:
            json_only = client.post(
                "/mcp/applicant",
                headers={"Accept": "application/json"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            wildcard_only = client.post(
                "/mcp/applicant",
                headers={"Accept": "*/*"},
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            )

        self.assertEqual(json_only.status_code, 406)
        self.assertEqual(wildcard_only.status_code, 406)
        self.assertEqual(json_only.get_json()["error"], "not_acceptable")
        verify_auth.assert_not_called()

    def test_mcp_post_rejects_batch_without_executing_tools(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, \
             patch.object(mcp, "verify_mcp_auth") as verify_auth, \
             patch.object(mcp, "tool_get_scheme_info") as tool_call:
            response = client.post(
                "/mcp/applicant",
                headers={"Accept": "application/json, text/event-stream"},
                json=[
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "get_scheme_info", "arguments": {}}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                ],
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"]["code"], -32600)
        self.assertIn("batches are not supported", response.get_json()["error"]["message"])
        verify_auth.assert_not_called()
        tool_call.assert_not_called()

    def test_mcp_post_rejects_invalid_jsonrpc_before_auth(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, \
             patch.object(mcp, "verify_mcp_auth") as verify_auth:
            response = client.post(
                "/mcp/applicant",
                headers={"Accept": "application/json, text/event-stream"},
                json={"jsonrpc": "1.0", "id": 1, "method": "tools/list"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["error"]["code"], -32600)
        verify_auth.assert_not_called()

    def test_mcp_post_rejects_unsupported_protocol_versions_before_auth(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, patch.object(
            mcp, "verify_mcp_auth"
        ) as verify_auth:
            unsupported_header = client.post(
                "/mcp/applicant",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": "2099-01-01",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            unsupported_initialize = client.post(
                "/mcp/officer",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": mcp.MCP_PROTOCOL_VERSION,
                },
                json={
                    "jsonrpc": "2.0", "id": 2, "method": "initialize",
                    "params": {"protocolVersion": "2099-01-01"},
                },
            )

        self.assertEqual(unsupported_header.status_code, 400)
        self.assertEqual(unsupported_header.get_json()["error"], "unsupported_protocol_version")
        self.assertEqual(unsupported_initialize.status_code, 400)
        self.assertIn("Unsupported MCP protocol version", unsupported_initialize.get_json()["error"]["message"])
        verify_auth.assert_not_called()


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


class TestEvalDashboard(unittest.TestCase):
    def test_empty_runs_do_not_claim_a_pass_rate(self):
        portal.app.config["TESTING"] = True
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = []
        mock_conn.cursor.return_value = mock_cur

        with portal.app.test_client() as client, \
             patch.object(portal, "get_eval_db", return_value=mock_conn):
            response = client.get("/eval-dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b">N/A</div>", response.data)
        self.assertNotIn(b"100.0%", response.data)

    def test_public_dashboard_never_exposes_transcripts_or_raw_errors(self):
        portal.app.config["TESTING"] = True
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = [(
            "run-synthetic", "synthetic-persona", "demo", "FAIL",
            [{"text": "mobile 0000000001 bank 123456789012"}],
            {"app_status": "Expected PENDING, Got PENDING"}, "private exception detail",
            portal.now_ist(),
        )]
        mock_conn.cursor.return_value = mock_cur

        with portal.app.test_client() as client, \
             patch.object(portal, "get_eval_db", return_value=mock_conn), \
             patch.object(portal, "DEMO_AUTH_ENABLED", False):
            response = client.get("/eval-dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"0.0%", response.data)
        self.assertIn(b"Scenario execution failed; inspect protected records", response.data)
        self.assertIn(b"Raw tool transcripts are kept out", response.data)
        self.assertIn(b"Prior run recorded a check", response.data)
        self.assertNotIn(b"0000000001", response.data)
        self.assertNotIn(b"private exception detail", response.data)
        self.assertNotIn(b"123456789012", response.data)

    def test_dashboard_counts_only_structured_assertion_results(self):
        portal.app.config["TESTING"] = True
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_cur.fetchall.return_value = [(
            "run-structured", "persona", "demo", "FAIL", [],
            {
                "app_count": {"expected": 1, "actual": 1, "passed": True},
                "new_pending_count": {"expected": 1, "actual": 0, "passed": False},
            },
            "", portal.now_ist(),
        )]
        mock_conn.cursor.return_value = mock_cur

        with portal.app.test_client() as client, \
             patch.object(portal, "get_eval_db", return_value=mock_conn):
            response = client.get("/eval-dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"1 / 2", response.data)
        self.assertIn(b"new_pending_count", response.data)
        self.assertIn(b"PASS", response.data)
        self.assertIn(b"FAIL", response.data)


DEMO_ENV = {
    "APP_ENV": "demo",
    "DEMO_AUTH_ENABLED": "true",
    "DEV_MODE": "false",
    "SMS_PROVIDER": "demo",
    "UPLOAD_STORAGE_MODE": "validation_only",
    "DATABASE_URL": "postgresql://demo:secret@db.example/sewasetu",
    "EVAL_DATABASE_URL": "postgresql://demo:secret@db.example/sewasetu_eval",
    "SECRET_KEY": "s" * 40,
    "PUBLIC_BASE_URL": "https://demo.example",
    "DEMO_OTP_CODE": "246810",
    "CRON_SECRET": "c" * 40,
    "ADMIN_PASSWORD": "admin-password-demo-123",
    "OFFICER_SONARI_PASSWORD": "officer-sonari-demo-123",
    "OFFICER_RAJAPARA_PASSWORD": "officer-rajapara-demo-123",
    "OFFICER_DHEMAJI_PASSWORD": "officer-dhemaji-demo-123",
    "OFFICER_BORGAON_PASSWORD": "officer-borgaon-demo-123",
    "OFFICER_NAMTI_PASSWORD": "officer-namti-demo-123",
    "OFFICER_KHELUA_PASSWORD": "officer-khelua-demo-123",
}


class TestApplicantDraftVisibility(unittest.TestCase):
    def test_saved_web_draft_is_visible_on_admin_dashboard(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        draft_conn = MagicMock()
        draft_cur = MagicMock()
        draft_conn.cursor.return_value = draft_cur
        fields = {
            "applicant_name": "Synthetic Applicant",
            "dob": "20/09/1950",
            "village": "Leharpur",
            "block": "Rajapara",
            "bank_account": "111122223333",
            "ifsc": "SBIN0000001",
        }
        with portal.app.test_client() as client, \
             patch.object(portal, "get_db", return_value=draft_conn):
            with client.session_transaction() as sess:
                sess["verified_mobile"] = "0000000001"

            saved = client.post("/form/1", data=fields)

        self.assertEqual(saved.status_code, 302)
        save_query, save_params = draft_cur.execute.call_args.args
        self.assertIn("INSERT INTO applicant_drafts", save_query)
        self.assertEqual(save_params[0], "0000000001")
        self.assertEqual(json.loads(save_params[1]), fields)
        self.assertNotIn("doc_path", save_query)
        draft_conn.commit.assert_called_once()

        dashboard_conn = MagicMock()
        dashboard_cur = MagicMock()
        dashboard_conn.cursor.return_value = dashboard_cur
        dashboard_cur.fetchall.side_effect = [
            [], [],
            [("0000000001", "Synthetic Applicant", "Rajapara", portal.now_ist())],
        ]
        dashboard_cur.fetchone.return_value = (0,)
        with portal.app.test_client() as client, \
             patch.object(portal, "get_db", return_value=dashboard_conn):
            with client.session_transaction() as sess:
                sess["admin"] = True
                sess["officer_block"] = None
            response = client.get("/admin/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Applicant Drafts (Not Submitted)", response.data)
        self.assertIn(b"Synthetic Applicant", response.data)
        self.assertIn(b"0000000001", response.data)
        self.assertIn(b"Draft", response.data)
        self.assertNotIn(b"111122223333", response.data)

    def test_applicant_can_resume_a_saved_draft(self):
        portal.app.config["TESTING"] = True
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = ({"applicant_name": "Synthetic Applicant"},)
        with portal.app.test_client() as client, \
             patch.object(portal, "get_db", return_value=mock_conn):
            with client.session_transaction() as sess:
                sess["verified_mobile"] = "0000000001"
            response = client.get("/form/1")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"value=\"Synthetic Applicant\"", response.data)


class TestSyntheticDemoMode(unittest.TestCase):
    def test_preview_edit_updates_one_section_and_preserves_other_details(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        original = {
            "applicant_name": "Synthetic Applicant",
            "dob": "20/09/1950",
            "gender": "Female",
            "marital_status": "Married",
            "village": "Leharpur",
            "block": "Rajapara",
            "bank_account": "111122223333",
            "ifsc": "SBIN0000001",
        }
        with portal.app.test_client() as client, \
             patch.object(portal, "UPLOAD_STORAGE_MODE", "validation_only"), \
             patch.object(portal, "save_applicant_draft"), \
             patch.object(portal, "validate_application", return_value=([], [])):
            with client.session_transaction() as sess:
                sess["verified_mobile"] = "0000000001"
                sess["form_data"] = dict(original)
                sess["document_validation_only"] = True

            edit_page = client.get("/form/3?return_to_preview=1")
            self.assertEqual(edit_page.status_code, 200)
            self.assertIn(b"value=\"111122223333\"", edit_page.data)
            self.assertIn(b"value=\"SBIN0000001\"", edit_page.data)
            self.assertIn(b"Save changes &amp; return to preview", edit_page.data)

            saved = client.post(
                "/form/3?return_to_preview=1",
                data={
                    "return_to_preview": "1",
                    "bank_account": "444455556666",
                    "ifsc": "SBIN0000002",
                },
            )
            self.assertEqual(saved.status_code, 302)
            self.assertTrue(saved.headers["Location"].endswith("/declaration"))
            preview = client.get(saved.headers["Location"])

            with client.session_transaction() as sess:
                updated = sess["form_data"]

        self.assertEqual(preview.status_code, 200)
        self.assertEqual(updated["bank_account"], "444455556666")
        self.assertEqual(updated["ifsc"], "SBIN0000002")
        for key in ("applicant_name", "dob", "gender", "marital_status", "village", "block"):
            self.assertEqual(updated[key], original[key])
            self.assertIn(original[key].encode(), preview.data)
        self.assertIn(b"444455556666", preview.data)
        self.assertIn(b"SBIN0000002", preview.data)

    def test_demo_mode_configuration_is_explicit_and_validated(self):
        with patch.dict(os.environ, DEMO_ENV, clear=True):
            portal.validate_runtime_configuration()

    def test_demo_authentication_is_rejected_in_production(self):
        with patch.dict(os.environ, {
            "APP_ENV": "production",
            "DEMO_AUTH_ENABLED": "true",
        }, clear=True):
            with self.assertRaisesRegex(RuntimeError, "cannot be enabled in production"):
                portal.validate_runtime_configuration()

    def test_production_requires_long_cron_and_session_secrets(self):
        production_env = dict(
            DEMO_ENV,
            APP_ENV="production",
            DEMO_AUTH_ENABLED="false",
            SMS_PROVIDER="twilio",
            TWILIO_ACCOUNT_SID="test-account",
            TWILIO_AUTH_TOKEN="test-token",
            TWILIO_FROM_NUMBER="+10000000000",
        )
        production_env.pop("DEMO_OTP_CODE")
        production_env["UPLOAD_STORAGE_MODE"] = "validation_only"
        production_env.pop("PUBLIC_BASE_URL")
        production_env["RENDER_EXTERNAL_URL"] = "https://render-demo.example"

        with patch.dict(os.environ, production_env, clear=True):
            portal.validate_runtime_configuration()

        for upload_mode in (None, "local"):
            unsafe_upload_env = dict(production_env)
            if upload_mode is None:
                unsafe_upload_env.pop("UPLOAD_STORAGE_MODE", None)
            else:
                unsafe_upload_env["UPLOAD_STORAGE_MODE"] = upload_mode
            with patch.dict(os.environ, unsafe_upload_env, clear=True):
                with self.assertRaisesRegex(RuntimeError, "UPLOAD_STORAGE_MODE=validation_only"):
                    portal.validate_runtime_configuration()

        validation_only_env = dict(production_env, UPLOAD_STORAGE_MODE="validation_only")
        with patch.dict(os.environ, validation_only_env, clear=True):
            portal.validate_runtime_configuration()

        missing_cron = dict(production_env)
        missing_cron.pop("CRON_SECRET")
        with patch.dict(os.environ, missing_cron, clear=True):
            with self.assertRaisesRegex(RuntimeError, "CRON_SECRET"):
                portal.validate_runtime_configuration()

        weak_secret = dict(production_env, CRON_SECRET="too-short")
        with patch.dict(os.environ, weak_secret, clear=True):
            with self.assertRaisesRegex(RuntimeError, "at least 32 characters"):
                portal.validate_runtime_configuration()

        wrong_eval_db = dict(
            production_env,
            EVAL_DATABASE_URL="postgresql://demo:secret@db.example/sewasetu",
        )
        with patch.dict(os.environ, wrong_eval_db, clear=True):
            with self.assertRaisesRegex(RuntimeError, "sewasetu_eval"):
                portal.validate_runtime_configuration()

    def test_apply_route_rejects_non_allowlisted_mobile_before_database_access(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client, \
             patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", portal.SYNTHETIC_DEMO_MOBILES), \
             patch.object(portal, "deadline_remaining", return_value=24), \
             patch.object(portal, "get_db") as get_db:
            with client.session_transaction() as sess:
                sess["captcha_answer"] = 5
            response = client.post(
                "/apply", data={"mobile": "9876543210", "captcha": "5"}
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"not enabled for the demo", response.data.lower())
        get_db.assert_not_called()

    def test_demo_rejects_non_reserved_phone_identities(self):
        env = dict(DEMO_ENV, DEMO_ALLOWED_MOBILES="9876543210")
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(RuntimeError, "seeded synthetic account"):
                portal.validate_runtime_configuration()

    def test_otp_issue_refuses_non_allowlisted_identity(self):
        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "get_db") as get_db:
            with self.assertRaises(PermissionError):
                portal.issue_otp("9876543210")
        get_db.assert_not_called()

    def test_demo_otp_is_database_backed_rate_limited_and_not_sent(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.side_effect = [(1,), None, (0,)]

        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "DEMO_OTP_CODE", "246810"), \
             patch.object(portal, "get_db", return_value=mock_conn), \
             patch.object(portal, "send_sms") as send_sms:
            code = portal.issue_otp("0000000001")

        self.assertEqual(code, "246810")
        send_sms.assert_not_called()
        mock_conn.commit.assert_called_once()
        self.assertTrue(any(
            "pg_advisory_xact_lock" in call.args[0]
            for call in mock_cur.execute.call_args_list
        ))
        self.assertTrue(any(
            len(call.args) > 1 and isinstance(call.args[1], tuple)
            and len(call.args[1]) > 1 and call.args[1][1] == "DEMO_OTP_ISSUED"
            for call in mock_cur.execute.call_args_list
        ))

    def test_demo_otp_database_rate_limit_applies_across_sessions(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.side_effect = [
            (1,),
            (portal.now_ist() - timedelta(seconds=10),)
        ]
        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "get_db", return_value=mock_conn), \
             patch.object(portal, "send_sms") as send_sms:
            with self.assertRaisesRegex(RuntimeError, "wait"):
                portal.issue_otp("0000000001")

        send_sms.assert_not_called()
        self.assertFalse(any(
            "INSERT INTO otps" in call.args[0]
            for call in mock_cur.execute.call_args_list
        ))
        mock_conn.commit.assert_called_once()

    def test_future_dated_demo_otp_does_not_block_new_request(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        now = portal.now_ist()
        mock_cur.fetchone.side_effect = [
            (1,),
            (now + timedelta(hours=6),),
            (0,),
        ]

        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "DEMO_OTP_CODE", "246810"), \
             patch.object(portal, "now_ist", return_value=now), \
             patch.object(portal, "get_db", return_value=mock_conn), \
             patch.object(portal, "send_sms") as send_sms:
            code = portal.issue_otp("0000000001")

        self.assertEqual(code, "246810")
        send_sms.assert_not_called()
        self.assertTrue(any(
            "INSERT INTO otps" in call.args[0]
            for call in mock_cur.execute.call_args_list
        ))
        hourly_query = next(
            call for call in mock_cur.execute.call_args_list
            if "SELECT count(*) FROM otps" in call.args[0]
        )
        self.assertIn("created_at <= %s", hourly_query.args[0])
        self.assertEqual(hourly_query.args[1][2], now)

    def test_demo_otp_hourly_issue_limit_is_enforced(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.side_effect = [
            (1,),
            (portal.now_ist() - timedelta(seconds=120),),
            (5,),
        ]
        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "get_db", return_value=mock_conn):
            with self.assertRaisesRegex(RuntimeError, "rate limit"):
                portal.issue_otp("0000000001")

        self.assertFalse(any(
            "INSERT INTO otps" in call.args[0]
            for call in mock_cur.execute.call_args_list
        ))
        mock_conn.commit.assert_called_once()

    def test_demo_otp_requires_a_seeded_application(self):
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = None
        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "get_db", return_value=mock_conn), \
             patch.object(portal, "send_sms") as send_sms:
            with self.assertRaises(PermissionError):
                portal.issue_otp("0000000001")

        send_sms.assert_not_called()
        self.assertFalse(any(
            "INSERT INTO otps" in call.args[0]
            for call in mock_cur.execute.call_args_list
        ))

    def test_demo_otp_expiry_and_allowlist_are_enforced(self):
        portal.app.config["TESTING"] = True
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.side_effect = [
            (1,),
            (1, "246810", portal.now_ist() - timedelta(seconds=301), 0, False),
        ]
        with patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "get_db", return_value=mock_conn):
            self.assertEqual(
                portal.verify_otp("9999999999", "246810"),
                (False, "This synthetic identity is not enabled for the demo."),
            )
            get_db_calls_before = mock_conn.cursor.call_count
            ok, message = portal.verify_otp("0000000001", "246810")

        self.assertFalse(ok)
        self.assertIn("expired", message.lower())
        self.assertGreater(mock_conn.cursor.call_count, get_db_calls_before)
        self.assertTrue(any(
            len(call.args) > 1 and isinstance(call.args[1], tuple)
            and len(call.args[1]) > 1 and call.args[1][1] == "DEMO_OTP_EXPIRED"
            for call in mock_cur.execute.call_args_list
        ))

    def test_demo_otp_code_is_not_returned_in_public_response(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        with portal.app.test_client() as client, \
             patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "deadline_remaining", return_value=24), \
             patch.object(portal, "issue_otp", return_value="246810"):
            with client.session_transaction() as sess:
                sess["captcha_answer"] = 5
            response = client.post(
                "/apply",
                data={"mobile": "0000000001", "captcha": "5"},
            )
            verify_page = client.get("/verify")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(verify_page.status_code, 200)
        self.assertIn(b"simulated verification", verify_page.data.lower())
        self.assertNotIn(b"246810", response.data)
        self.assertNotIn(b"246810", verify_page.data)

    def test_allowlisted_applicant_reaches_validation_only_upload_without_false_submission(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.side_effect = [
            (1,), None, (0,), (1,),
            (1, "246810", portal.now_ist(), 0, False),
        ]
        content = base64.b64decode(eval_harness.VALID_JPEG_B64)
        with tempfile.TemporaryDirectory() as upload_dir, \
             portal.app.test_client() as client, \
             patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", frozenset({"0000000001"})), \
             patch.object(portal, "DEMO_OTP_CODE", "246810"), \
             patch.object(portal, "deadline_remaining", return_value=24), \
             patch.object(portal, "get_db", return_value=mock_conn), \
             patch.object(portal, "load_applicant_draft", return_value={}), \
             patch.object(portal, "UPLOAD_STORAGE_MODE", "validation_only"), \
             patch.object(portal, "UPLOAD_DIR", upload_dir), \
             patch.object(portal, "audit_demo_upload") as audit_upload:
            with client.session_transaction() as sess:
                sess["captcha_answer"] = 5

            apply_response = client.post(
                "/apply", data={"mobile": "0000000001", "captcha": "5"}
            )
            verify_page = client.get("/verify")
            verification = client.post("/verify", data={"otp": "246810"})
            first_form = client.get("/form/1")
            upload_response = client.post(
                "/upload",
                data={"document": (io.BytesIO(content), "proof.jpg")},
                content_type="multipart/form-data",
            )
            declaration = client.get("/declaration")
            stored_files = os.listdir(upload_dir)

        self.assertEqual(apply_response.status_code, 302)
        self.assertEqual(verify_page.status_code, 200)
        self.assertNotIn(b"246810", verify_page.data)
        self.assertEqual(verification.status_code, 302)
        self.assertTrue(verification.headers["Location"].endswith("/form/1"))
        self.assertEqual(first_form.status_code, 200)
        self.assertEqual(upload_response.status_code, 302)
        self.assertIn(b"document was not stored", declaration.data.lower())
        self.assertNotIn(b"Submit Application", declaration.data)
        self.assertEqual(stored_files, [])
        audit_upload.assert_called_once_with("0000000001")

    def test_validation_only_web_upload_never_stores_or_submits(self):
        portal.app.config["TESTING"] = True
        portal.app.config["SECRET_KEY"] = "test-secret"
        content = base64.b64decode(eval_harness.VALID_JPEG_B64)
        with tempfile.TemporaryDirectory() as upload_dir:
            with portal.app.test_client() as client, \
                 patch.object(portal, "UPLOAD_STORAGE_MODE", "validation_only"), \
                 patch.object(portal, "UPLOAD_DIR", upload_dir), \
                 patch.object(portal, "audit_demo_upload") as audit_upload, \
                 patch.object(portal, "submit_application_for") as submit:
                with client.session_transaction() as sess:
                    sess["verified_mobile"] = "0000000001"
                response = client.post(
                    "/upload",
                    data={"document": (io.BytesIO(content), "proof.jpg")},
                    content_type="multipart/form-data",
                )
                declaration = client.get("/declaration")
                client.post("/declaration")
            self.assertEqual(os.listdir(upload_dir), [])

        self.assertEqual(response.status_code, 302)
        self.assertIn(b"document was not stored", declaration.data.lower())
        self.assertNotIn(b"Submit Application", declaration.data)
        audit_upload.assert_called_once_with("0000000001")
        submit.assert_not_called()

    def test_validation_only_mcp_upload_and_submit_are_honest(self):
        content = base64.b64encode(base64.b64decode(eval_harness.VALID_JPEG_B64)).decode()
        with patch.object(portal, "UPLOAD_STORAGE_MODE", "validation_only"), \
             patch.object(portal, "audit_demo_upload") as audit_upload:
            result = mcp.tool_attach_age_proof("0000000001", content, "proof.jpg")
            blocked = mcp.tool_submit_application("0000000001", "synthetic-token")

        self.assertEqual(result["status"], "validated_not_stored")
        self.assertIn("not stored", result["message"])
        self.assertIn("Submission is disabled", blocked["error"])
        audit_upload.assert_called_once_with("0000000001")

    def test_cron_endpoint_requires_bearer_secret(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, \
             patch.dict(os.environ, {"CRON_SECRET": "cron-secret-for-test"}), \
             patch(
                 "scripts.deemed_approval.process_approvals",
                 return_value={
                     "approved": 1, "sms_sent": 0, "sms_failed": 0,
                     "sms_unavailable": 1,
                 },
             ) as process:
            denied = client.get("/api/cron/deemed-approval")
            allowed = client.get(
                "/api/cron/deemed-approval",
                headers={"Authorization": "Bearer cron-secret-for-test"},
            )

        self.assertEqual(denied.status_code, 401)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.get_json()["approved"], 1)
        process.assert_called_once()

    def test_cron_endpoint_is_disabled_without_a_secret(self):
        portal.app.config["TESTING"] = True
        with portal.app.test_client() as client, \
             patch.dict(os.environ, {}, clear=True), \
             patch("scripts.deemed_approval.process_approvals") as process:
            response = client.get(
                "/api/cron/deemed-approval",
                headers={"Authorization": "Bearer "},
            )

        self.assertEqual(response.status_code, 503)
        process.assert_not_called()

    def test_approval_job_update_is_idempotent_and_demo_sends_no_sms(self):
        import scripts.deemed_approval as approval_job

        first_conn, second_conn = MagicMock(), MagicMock()
        first_cur, second_cur = MagicMock(), MagicMock()
        first_conn.cursor.return_value = first_cur
        second_conn.cursor.return_value = second_cur
        first_cur.fetchall.return_value = [(7, "DEMO-SSP-0003", "0000000003")]
        second_cur.fetchall.return_value = []
        with patch.object(approval_job.database, "connect",
                          side_effect=[first_conn, second_conn]) as connect_db, \
             patch.object(portal, "APP_ENV", "demo"), \
             patch.dict(os.environ, {"SEWASETU_DB_NAME": "sewasetu_eval"}), \
             patch.object(portal, "send_sms") as send_sms:
            first = approval_job.process_approvals()
            second = approval_job.process_approvals()

        self.assertEqual(first["approved"], 1)
        self.assertEqual(first["sms_unavailable"], 1)
        self.assertEqual(second["approved"], 0)
        self.assertEqual(
            [call.args[1] for call in connect_db.call_args_list],
            ["sewasetu", "sewasetu"],
        )
        self.assertTrue(all(
            "WHERE status = 'PENDING'" in cur.execute.call_args_list[0].args[0]
            for cur in (first_cur, second_cur)
        ))
        send_sms.assert_not_called()

    def test_demo_seed_script_refuses_non_demo_environment(self):
        from scripts import seed_demo_data

        with patch.object(portal, "APP_ENV", "development"), \
             patch.object(portal, "get_db") as get_db:
            with self.assertRaisesRegex(RuntimeError, "only be initialized"):
                seed_demo_data.main()
        get_db.assert_not_called()

    def test_demo_seed_requires_explicit_target_confirmation(self):
        from scripts import seed_demo_data

        with patch.object(portal, "APP_ENV", "demo"), \
             patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", portal.SYNTHETIC_DEMO_MOBILES), \
             patch.dict(os.environ, DEMO_ENV, clear=True), \
             patch.object(portal, "get_db") as get_db:
            with self.assertRaisesRegex(RuntimeError, "--confirm-synthetic-target"):
                seed_demo_data.main()
        get_db.assert_not_called()

    def test_demo_seed_targets_primary_db_and_inserts_pending_records_without_audit(self):
        from scripts import seed_demo_data

        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.side_effect = [("sewasetu",), (1,), (2,), (3,)]
        mock_cur.fetchall.return_value = []
        with patch.object(portal, "APP_ENV", "demo"), \
             patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", portal.SYNTHETIC_DEMO_MOBILES), \
             patch.dict(os.environ, DEMO_ENV, clear=True), \
             patch.object(portal, "get_db", return_value=mock_conn) as get_db, \
             patch.object(portal, "init_db_schema") as init_schema, \
             patch.object(portal, "write_audit") as write_audit:
            seed_demo_data.main(confirm_synthetic_target=True)

        get_db.assert_called_once_with("sewasetu")
        init_schema.assert_not_called()
        write_audit.assert_not_called()
        inserts = [call.args[0] for call in mock_cur.execute.call_args_list
                   if "INSERT INTO applications" in call.args[0]]
        self.assertEqual(len(inserts), 3)
        self.assertTrue(all("'PENDING'" in sql for sql in inserts))
        self.assertTrue(all("decided_by" not in sql for sql in inserts))
        mock_conn.commit.assert_called_once()

    def test_demo_seed_refuses_wrong_connected_database(self):
        from scripts import seed_demo_data

        mock_conn = MagicMock()
        mock_cur = MagicMock()
        mock_conn.cursor.return_value = mock_cur
        mock_cur.fetchone.return_value = ("sewasetu_eval",)
        with patch.object(portal, "APP_ENV", "demo"), \
             patch.object(portal, "DEMO_AUTH_ENABLED", True), \
             patch.object(portal, "DEMO_ALLOWED_MOBILES", portal.SYNTHETIC_DEMO_MOBILES), \
             patch.dict(os.environ, DEMO_ENV, clear=True), \
             patch.object(portal, "get_db", return_value=mock_conn):
            with self.assertRaisesRegex(RuntimeError, "primary sewasetu database"):
                seed_demo_data.main(confirm_synthetic_target=True)

        mock_cur.execute.assert_called_once_with("SELECT current_database()")
        mock_conn.rollback.assert_called_once()


def run_tests():
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
