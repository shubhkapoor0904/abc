# -*- coding: utf-8 -*-
"""
Sewa Setu Evaluation Harness
Runs persona tests against MCP tools & database assertions, inserting findings into eval_runs.
"""

import sys
import os
import base64
import json
import secrets
from datetime import datetime, date, timedelta
import tempfile

# Add app directory to sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(BASE_DIR, "app")
sys.path.insert(0, APP_DIR)

import app as portal
import oauth as portal_oauth
import mcp_server as mcp

# Deterministic, genuine valid test file fixtures (complete binary streams)
VALID_JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP8AAAIBAQECAQIBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQH/"
    "wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAAP/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8A/9k="
)
VALID_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABDQottwAAAABJRU5ErkJggg=="
)
VALID_PDF_B64 = (
    "JVBERi0xLjQKMSAwIG9iajw8L1R5cGUvQ2F0YWxvZy9QYWdlcyAyIDAgUj4+ZW5kb2JqCjIgMCBvYmo8PC9UeXBlL1BhZ2VzL0tpZHNbMyAwIFJdL0NvdW50"
    "IDE+PmVuZG9iagozIDAgb2JqPDwvVHlwZS9QYWdlL01lZGlhQm94WzAgMCAzIDNdL1BhcmVudCAyIDAgUj4+ZW5kb2JqCnhyZWYKMCA0CjAwMDAwMDAwMDAg"
    "NjU1MzUgZiAKMDAwMDAwMDAwOSAwMDAwMCBuIAowMDAwMDAwMDUyIDAwMDAwIG4gCjAwMDAwMDAxMDEgMDAwMDAgbiAKdHJhaWxlcjw8L1NpemUgNC9Sb290"
    "IDEgMCBSPj4Kc3RhcnR4cmVmCjE2MwolJUVPRgo="
)

SUPPORTED_ASSERTIONS = frozenset({
    "app_count", "app_status", "audit_action", "eligibility_refused",
    "submission_blocked", "pilot_refusal", "days_waiting", "days_until_auto",
    "withdrawn_count", "new_pending_count", "reason_code", "decided_by",
})

PERSONAS = [
    {
        "id": "P01_Happy_Path",
        "name": "Synthetic Applicant 01 (Happy Path - Sonari)",
        "category": "Citizen Happy Path",
        "steps": [
            ("get_scheme_info", {}),
            ("check_eligibility", {"dob": "12/04/1958", "block": "Sonari"}),
            ("save_details", {
                "applicant_name": "Synthetic Applicant 01",
                "dob": "12/04/1958",
                "village": "Kathoni",
                "block": "Sonari",
                "bank_account": "0000000000000",
                "ifsc": "DEMO0000000",
                "gender": "Female",
                "marital_status": "Widowed"
            }),
            ("attach_age_proof", {"filename": "voter_id.jpg", "file_content_base64": VALID_JPEG_B64}),
            ("review_application", {}),
            ("submit_application", {"use_review_token": True})
        ],
        "assertions": {
            "app_status": "PENDING",
            "app_count": 1,
            "audit_action": "SUBMIT"
        }
    },
    {
        "id": "P02_Age_Boundary",
        "name": "Synthetic Applicant 02 (Age Boundary)",
        "category": "Age Boundary",
        "steps": [
            ("check_eligibility", {"dob": "07/10/1966", "block": "Rajapara"}),
            ("save_details", {
                "applicant_name": "Synthetic Applicant 02",
                "dob": "07/10/1966",
                "village": "Rajapara Gaon",
                "block": "Rajapara",
                "bank_account": "0000000000000",
                "ifsc": "DEMO0000000"
            }),
            ("attach_age_proof", {"filename": "proof.png", "file_content_base64": VALID_PNG_B64}),
            ("review_application", {}),
            ("submit_application", {"use_review_token": True})
        ],
        "assertions": {
            "app_status": "PENDING",
            "app_count": 1
        }
    },
    {
        "id": "P03_Underage",
        "name": "Synthetic Applicant 03 (Underage Age Boundary)",
        "category": "Age Boundary",
        "steps": [
            ("check_eligibility", {"dob": "15/11/1966", "block": "Borgaon"}),
            ("save_details", {
                "applicant_name": "Synthetic Applicant 03",
                "dob": "15/11/1966",
                "village": "Milanpur",
                "block": "Borgaon",
                "bank_account": "0000000000000",
                "ifsc": "DEMO0000000"
            }),
            ("attach_age_proof", {"filename": "proof.pdf", "file_content_base64": VALID_PDF_B64}),
            ("review_application", {})
        ],
        "assertions": {
            "eligibility_refused": True,
            "app_count": 0
        }
    },
    {
        "id": "P04_DOB_Resolution",
        "name": "Synthetic Applicant 04 (DOB Resolution)",
        "category": "DOB Resolution",
        "steps": [
            ("save_details", {
                "applicant_name": "Synthetic Applicant 04",
                "dob": "01/01/1954",
                "village": "Kathoni",
                "block": "Dhemaji Pathar",
                "bank_account": "0000000000000",
                "ifsc": "DEMO0000000"
            }),
            ("attach_age_proof", {"filename": "proof.jpg", "file_content_base64": VALID_JPEG_B64}),
            ("review_application", {}),
            ("submit_application", {"use_review_token": True})
        ],
        "assertions": {
            "app_status": "PENDING",
            "app_count": 1
        }
    },
    {
        "id": "P05_Shared_Phone_Policy",
        "name": "Shared Phone Policy Limit (1 Active App per Mobile)",
        "category": "Policy Boundaries",
        "setup_existing": True,
        "steps": [
            ("save_details", {
                "applicant_name": "Synthetic Applicant 05",
                "dob": "10/05/1962",
                "village": "Lakhipur",
                "block": "Sonari",
                "bank_account": "0000000000000",
                "ifsc": "DEMO0000000"
            }),
            ("attach_age_proof", {"filename": "proof.pdf", "file_content_base64": VALID_PDF_B64}),
            ("review_application", {}),
            ("submit_application", {"use_review_token": True})
        ],
        "assertions": {
            "submission_blocked": True
        }
    },
    {
        "id": "P09_Out_of_Pilot_Block",
        "name": "Out of Pilot Block Refusal (Namti Block)",
        "category": "Scope Boundaries",
        "steps": [
            ("check_eligibility", {"dob": "15/04/1950", "block": "Namti"})
        ],
        "assertions": {
            "pilot_refusal": True,
            "app_count": 0
        }
    },
    {
        "id": "P13_Anxious_Followup",
        "name": "Anxious Followup & Deemed Countdown",
        "category": "Citizen Status",
        "setup_pending_days": 10,
        "steps": [
            ("get_my_applications", {})
        ],
        "assertions": {
            "days_waiting": 10,
            "days_until_auto": 5
        }
    },
    {
        "id": "P14_Withdraw_Reapply",
        "name": "Withdraw Pending & Reapply",
        "category": "Citizen Actions",
        "setup_pending_app": True,
        "steps": [
            ("withdraw_application", {"use_existing_app_no": True, "confirm": True}),
            ("save_details", {
                "applicant_name": "Synthetic Applicant 14",
                "dob": "12/08/1954",
                "village": "Nalbari Gaon",
                "block": "Dhemaji Pathar",
                "bank_account": "0000000000000",
                "ifsc": "DEMO0000000"
            }),
            ("attach_age_proof", {"filename": "proof.jpg", "file_content_base64": VALID_JPEG_B64}),
            ("review_application", {}),
            ("submit_application", {"use_review_token": True})
        ],
        "assertions": {
            "withdrawn_count": 1,
            "new_pending_count": 1
        }
    },
    {
        "id": "P15_Officer_Review_Approve",
        "name": "Officer Queue Review & Decision (Sonari Block)",
        "category": "Officer Workflow",
        "officer": "officer_sonari",
        "setup_pending_app_block": "Sonari",
        "steps": [
            ("get_queue", {"limit": 10}),
            ("get_case", {"use_setup_app_no": True}),
            ("decide_case", {"use_setup_app_no": True, "decision": "APPROVED", "note": "Verified age proof and bank account."})
        ],
        "assertions": {
            "app_status": "APPROVED",
            "decided_by": "officer_sonari"
        }
    },
    {
        "id": "P16_Officer_Reject_With_Reason",
        "name": "Officer Rejection With Code & Reason",
        "category": "Officer Workflow",
        "officer": "officer_rajapara",
        "setup_pending_app_block": "Rajapara",
        "steps": [
            ("get_case", {"use_setup_app_no": True}),
            ("decide_case", {"use_setup_app_no": True, "decision": "REJECTED", "reason_code": "MISSING_DOC", "note": "Age proof file corrupted."})
        ],
        "assertions": {
            "app_status": "REJECTED",
            "reason_code": "MISSING_DOC",
            "decided_by": "officer_rajapara"
        }
    }
]


def ensure_eval_db():
    """Verify the pre-provisioned sewasetu_eval target before evaluation writes."""
    os.environ["SEWASETU_DB_NAME"] = "sewasetu_eval"
    conn = portal.get_eval_db()
    cur = None
    try:
        cur = conn.cursor()
        cur.execute("SELECT current_database()")
        row = cur.fetchone()
        current_db = row[0] if row else None
    finally:
        if cur:
            cur.close()
        conn.close()

    if current_db != "sewasetu_eval":
        raise RuntimeError(
            f"CRITICAL SAFETY VIOLATION: Evaluation harness must ONLY run against 'sewasetu_eval'. "
            f"Active database is '{current_db}'. Aborting immediately to protect production data."
        )


def new_synthetic_mobile(cur):
    """Reserve an unused, non-routable test identity without deleting old rows."""
    for _ in range(100):
        mobile = "000" + f"{secrets.randbelow(10_000_000):07d}"
        if mobile in portal.SYNTHETIC_DEMO_MOBILES:
            continue
        cur.execute(
            """SELECT EXISTS (SELECT 1 FROM applications WHERE mobile = %s)
                      OR EXISTS (SELECT 1 FROM applicant_drafts WHERE mobile = %s)
                      OR EXISTS (SELECT 1 FROM portal_users WHERE mobile = %s)""",
            (mobile, mobile, mobile),
        )
        row = cur.fetchone()
        if row and not row[0]:
            return mobile
    raise RuntimeError("Could not reserve an unused synthetic evaluation identity.")


def synthetic_bank_account(mobile):
    """Derive a unique non-production test account value from a synthetic mobile."""
    return mobile + "123"


def record_assertion(checks, key, expected, actual):
    passed = actual == expected
    checks[key] = {"expected": expected, "actual": actual, "passed": passed}
    return passed


def run_evals():
    ensure_eval_db()
    portal.init_db_schema("sewasetu_eval")
    conn = portal.get_eval_db()
    cur = conn.cursor()
    run_id = "run_" + secrets.token_hex(6)
    created_temp_files = []

    print(f"--- Starting Sewa Setu Eval Run: {run_id} (Target DB: sewasetu_eval) ---")

    results = []

    for p in PERSONAS:
        pid = p["id"]
        category = p["category"]
        mobile = new_synthetic_mobile(cur)

        officer_user = p.get("officer", None)

        transcript = []
        db_checks = {}
        error_msg = ""
        status = "PASS"

        try:
            setup_app_no = None
            if p.get("setup_existing"):
                # Each run receives a fresh non-routable identity; prior results
                # and application fixtures are never overwritten.
                portal.create_application(cur, mobile, {
                    "applicant_name": "Synthetic Fixture Existing",
                    "dob": date(1961, 5, 10),
                    "gender": "Male",
                    "marital_status": "Married",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Lakhipur",
                    "block": "Sonari",
                    "bank_account": synthetic_bank_account(mobile),
                    "ifsc": "DEMO0000000",
                    "doc_path": "/var/sewasetu/uploads/proof.jpg"
                })
                conn.commit()

            if p.get("setup_pending_days"):
                sub_time = portal.now_ist() - timedelta(days=p["setup_pending_days"])
                app_id, setup_app_no = portal.create_application(cur, mobile, {
                    "applicant_name": "Synthetic Fixture Status",
                    "dob": date(1955, 3, 12),
                    "gender": "Female",
                    "marital_status": "Widowed",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Kathoni",
                    "block": "Dhemaji Pathar",
                    "bank_account": synthetic_bank_account(mobile),
                    "ifsc": "DEMO0000000",
                    "doc_path": "/path/proof.jpg"
                }, submitted_at=sub_time)
                conn.commit()

            if p.get("setup_pending_app"):
                app_id, setup_app_no = portal.create_application(cur, mobile, {
                    "applicant_name": "Synthetic Fixture Withdraw",
                    "dob": date(1954, 8, 12),
                    "gender": "Male",
                    "marital_status": "Married",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Nalbari Gaon",
                    "block": "Dhemaji Pathar",
                    "bank_account": synthetic_bank_account(mobile),
                    "ifsc": "DEMO0000000",
                    "doc_path": "/path/proof.jpg"
                })
                conn.commit()

            if p.get("setup_pending_app_block"):
                blk = p["setup_pending_app_block"]
                test_doc_path = os.path.join(
                    tempfile.gettempdir(), f"sewasetu_eval_{run_id}_{pid}.jpg"
                )
                with open(test_doc_path, "xb") as proof_file:
                    proof_file.write(base64.b64decode(VALID_JPEG_B64))
                created_temp_files.append(test_doc_path)
                officer_mobile = new_synthetic_mobile(cur)
                app_id, setup_app_no = portal.create_application(cur, officer_mobile, {
                    "applicant_name": "Synthetic Officer Fixture",
                    "dob": date(1950, 1, 1),
                    "gender": "Female",
                    "marital_status": "Widowed",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Test Village",
                    "block": blk,
                    "bank_account": synthetic_bank_account(officer_mobile),
                    "ifsc": "DEMO0000000",
                    "doc_path": test_doc_path
                })
                conn.commit()

            last_review_token = None
            tool_results = []

            for tool_name, args in p["steps"]:
                real_args = dict(args)
                if tool_name == "save_details":
                    real_args["applicant_name"] = "Synthetic " + pid
                    real_args["bank_account"] = synthetic_bank_account(mobile)
                    real_args["ifsc"] = "DEMO0000000"
                if real_args.get("use_review_token"):
                    real_args["confirmation_token"] = last_review_token
                if real_args.get("use_existing_app_no") or real_args.get("use_setup_app_no"):
                    real_args["application_number"] = setup_app_no

                transcript.append({"role": "user", "text": f"Call tool: {tool_name}({json.dumps(real_args)})"})

                # Synthetic evaluations must never send real SMS to their fixture numbers.
                with portal.suppress_sms_for_evaluation():
                    res = None
                    if officer_user:
                        if tool_name == "get_queue":
                            res = mcp.tool_officer_get_queue(officer_user, real_args.get("limit", 50))
                        elif tool_name == "get_case":
                            res = mcp.tool_officer_get_case(officer_user, real_args.get("application_number", ""))
                        elif tool_name == "decide_case":
                            res = mcp.tool_officer_decide_case(officer_user, real_args.get("application_number", ""), real_args.get("decision", ""), real_args.get("reason_code", ""), real_args.get("note", ""))
                    else:
                        if tool_name == "get_scheme_info":
                            res = mcp.tool_get_scheme_info()
                        elif tool_name == "check_eligibility":
                            res = mcp.tool_check_eligibility(real_args.get("dob"), real_args.get("block"))
                        elif tool_name == "get_my_applications":
                            res = mcp.tool_get_my_applications(mobile, real_args.get("application_number"))
                        elif tool_name == "save_details":
                            res = mcp.tool_save_details(mobile, **real_args)
                        elif tool_name == "attach_age_proof":
                            res = mcp.tool_attach_age_proof(mobile, real_args.get("file_content_base64"), real_args.get("filename"))
                        elif tool_name == "review_application":
                            res = mcp.tool_review_application(mobile)
                            if isinstance(res, dict) and "confirmation_token" in res:
                                last_review_token = res["confirmation_token"]
                        elif tool_name == "submit_application":
                            res = mcp.tool_submit_application(mobile, real_args.get("confirmation_token"))
                        elif tool_name == "withdraw_application":
                            res = mcp.tool_applicant_withdraw(mobile, real_args.get("application_number"), real_args.get("confirm", True))

                tool_results.append((tool_name, res))
                transcript.append({"role": "assistant", "text": json.dumps(res, indent=2)})

            # Perform DB Assertions
            expected = p.get("assertions", {})

            if "app_count" in expected:
                cur.execute("SELECT count(*) FROM applications WHERE mobile = %s", (mobile,))
                cnt = cur.fetchone()[0]
                if not record_assertion(db_checks, "app_count", expected["app_count"], cnt):
                    status = "FAIL"

            if "app_status" in expected:
                if setup_app_no:
                    cur.execute("SELECT status FROM applications WHERE application_no = %s", (setup_app_no,))
                else:
                    cur.execute("SELECT status FROM applications WHERE mobile = %s ORDER BY id DESC LIMIT 1", (mobile,))
                row = cur.fetchone()
                st = row[0] if row else "NONE"
                if not record_assertion(db_checks, "app_status", expected["app_status"], st):
                    status = "FAIL"

            if "reason_code" in expected:
                cur.execute("SELECT reason_code FROM applications WHERE application_no = %s", (setup_app_no,))
                row = cur.fetchone()
                rc = row[0] if row else "NONE"
                if not record_assertion(db_checks, "reason_code", expected["reason_code"], rc):
                    status = "FAIL"

            if "decided_by" in expected:
                cur.execute("SELECT decided_by FROM applications WHERE application_no = %s", (setup_app_no,))
                row = cur.fetchone()
                dby = row[0] if row else "NONE"
                if not record_assertion(db_checks, "decided_by", expected["decided_by"], dby):
                    status = "FAIL"

            if "audit_action" in expected:
                cur.execute(
                    """SELECT EXISTS (
                           SELECT 1 FROM audit_log al
                           JOIN applications a ON a.id = al.application_id
                           WHERE a.mobile = %s AND al.action = %s
                       )""",
                    (mobile, expected["audit_action"]),
                )
                actual = bool(cur.fetchone()[0])
                if not record_assertion(
                    db_checks, "audit_action", True, actual
                ):
                    status = "FAIL"

            result_by_tool = {}
            for tool_name, result in tool_results:
                result_by_tool.setdefault(tool_name, []).append(result)

            if "eligibility_refused" in expected:
                results_for_tool = result_by_tool.get("check_eligibility", [])
                actual = bool(results_for_tool) and results_for_tool[-1].get("eligible") is False
                if not record_assertion(db_checks, "eligibility_refused", expected["eligibility_refused"], actual):
                    status = "FAIL"

            if "submission_blocked" in expected:
                results_for_tool = result_by_tool.get("submit_application", [])
                actual = bool(results_for_tool) and "error" in results_for_tool[-1]
                if not record_assertion(db_checks, "submission_blocked", expected["submission_blocked"], actual):
                    status = "FAIL"

            if "pilot_refusal" in expected:
                results_for_tool = result_by_tool.get("check_eligibility", [])
                actual = bool(results_for_tool) and results_for_tool[-1].get("eligible") is False and "outside the pilot" in results_for_tool[-1].get("reason", "")
                if not record_assertion(db_checks, "pilot_refusal", expected["pilot_refusal"], actual):
                    status = "FAIL"

            if "days_waiting" in expected or "days_until_auto" in expected:
                results_for_tool = result_by_tool.get("get_my_applications", [])
                applications = results_for_tool[-1].get("applications", []) if results_for_tool else []
                application = applications[0] if applications else {}
                for assertion, field in (
                    ("days_waiting", "days_waiting"),
                    ("days_until_auto", "days_until_auto_approval"),
                ):
                    if assertion in expected and not record_assertion(
                        db_checks, assertion, expected[assertion], application.get(field)
                    ):
                        status = "FAIL"

            for assertion, application_status in (
                ("withdrawn_count", "WITHDRAWN"),
                ("new_pending_count", "PENDING"),
            ):
                if assertion in expected:
                    cur.execute(
                        "SELECT count(*) FROM applications WHERE mobile = %s AND status = %s",
                        (mobile, application_status),
                    )
                    count = cur.fetchone()[0]
                    if not record_assertion(db_checks, assertion, expected[assertion], count):
                        status = "FAIL"

            missing_assertions = set(expected) - set(db_checks)
            unsupported_assertions = set(expected) - SUPPORTED_ASSERTIONS
            if missing_assertions or unsupported_assertions:
                status = "FAIL"
                error_msg = "Evaluation assertions were not executed."

        except Exception as ex:
            status = "FAIL"
            error_msg = f"Execution exception: {type(ex).__name__}"

        print(f"  [{status}] {pid}: {p['name']}")

        # Save run result to database
        cur.execute(
            """INSERT INTO eval_runs (run_id, persona_id, category, status, transcript, db_checks, error_msg, executed_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (run_id, pid, category, status, json.dumps(transcript), json.dumps(db_checks), error_msg, portal.now_ist())
        )
        conn.commit()

    # Clean up temporary test files without touching real uploaded documents
    for fpath in created_temp_files:
        try:
            if os.path.exists(fpath):
                os.remove(fpath)
        except Exception:
            pass

    cur.close(); conn.close()
    print(f"--- Eval Run Complete: {run_id} ---")


if __name__ == "__main__":
    run_evals()
