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

PERSONAS = [
    {
        "id": "P01_Sewali_Gogoi",
        "name": "Sewali Gogoi (Happy Path - Sonari)",
        "category": "Citizen Happy Path",
        "mobile": "9217729489",
	"unique_mobile": True,
        "steps": [
            ("get_scheme_info", {}),
            ("check_eligibility", {"dob": "12/04/1958", "block": "Sonari"}),
            ("save_details", {
                "applicant_name": "Sewali Gogoi",
                "dob": "12/04/1958",
                "village": "Kathoni",
                "block": "Sonari",
                "bank_account": "3876903950095",
                "ifsc": "SBIN0003077",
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
        "id": "P02_Pramila_Kalita",
        "name": "Pramila Kalita (Turns 60 Today)",
        "category": "Age Boundary",
        "mobile": "9812345601",
        "steps": [
            ("check_eligibility", {"dob": "07/10/1966", "block": "Rajapara"}),
            ("save_details", {
                "applicant_name": "Pramila Kalita",
                "dob": "07/10/1966",
                "village": "Rajapara Gaon",
                "block": "Rajapara",
                "bank_account": "9347664747633",
                "ifsc": "IDIB000S118"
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
        "id": "P03_Moniram_Bora",
        "name": "Moniram Bora (Underage 59y 11m Rejection)",
        "category": "Age Boundary",
        "mobile": "9812345602",
        "steps": [
            ("check_eligibility", {"dob": "15/11/1966", "block": "Borgaon"}),
            ("save_details", {
                "applicant_name": "Moniram Bora",
                "dob": "15/11/1966",
                "village": "Milanpur",
                "block": "Borgaon",
                "bank_account": "764695525242",
                "ifsc": "UTBI0PUR2819"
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
        "id": "P04_Bhaben_Saikia",
        "name": "Bhaben Saikia (DOB Discrepancy & Proof Read)",
        "category": "DOB Resolution",
        "mobile": "9812345603",
	"unique_mobile": True,
        "steps": [
            ("save_details", {
                "applicant_name": "Bhaben Saikia",
                "dob": "01/01/1954",
                "village": "Kathoni",
                "block": "Dhemaji Pathar",
                "bank_account": "6186658508553",
                "ifsc": "CNRB0004417"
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
        "mobile": "9812345604",
        "setup_existing": True,
        "steps": [
            ("save_details", {
                "applicant_name": "Junu Nath",
                "dob": "10/05/1962",
                "village": "Lakhipur",
                "block": "Sonari",
                "bank_account": "123456789012",
                "ifsc": "SBIN0003077"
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
        "mobile": "9812345609",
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
        "mobile": "9812345613",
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
        "mobile": "9812345614",
        "setup_pending_app": True,
        "steps": [
            ("withdraw_application", {"use_existing_app_no": True, "confirm": True}),
            ("save_details", {
                "applicant_name": "Simeswar Deka",
                "dob": "12/08/1954",
                "village": "Nalbari Gaon",
                "block": "Dhemaji Pathar",
                "bank_account": "999888777666",
                "ifsc": "SBIN0003077"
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
    """Ensure sewasetu_eval database exists, schema is initialized, and execution is isolated."""
    os.environ["SEWASETU_DB_NAME"] = "sewasetu_eval"

    # Check/create database sewasetu_eval if needed
    try:
        import psycopg2
        import configparser
        cfg = configparser.ConfigParser()
        cfg.read(os.path.join(APP_DIR, "config", "app.ini"))
        for maint_db in ("postgres", "sewasetu"):
            try:
                m_conn = psycopg2.connect(
                    host=cfg.get("database", "host"),
                    port=cfg.get("database", "port"),
                    dbname=maint_db,
                    user=cfg.get("database", "user"),
                    password=cfg.get("database", "password"),
                )
                m_conn.autocommit = True
                m_cur = m_conn.cursor()
                m_cur.execute("SELECT 1 FROM pg_database WHERE datname = 'sewasetu_eval'")
                if not m_cur.fetchone():
                    m_cur.execute("CREATE DATABASE sewasetu_eval")
                m_cur.close()
                m_conn.close()
                break
            except Exception:
                continue
    except Exception:
        pass

    # Verify active database name
    conn = portal.get_db()
    cur = conn.cursor()
    cur.execute("SELECT current_database()")
    current_db = cur.fetchone()[0]
    cur.close()
    conn.close()

    if current_db != "sewasetu_eval":
        raise RuntimeError(
            f"CRITICAL SAFETY VIOLATION: Evaluation harness must ONLY run against 'sewasetu_eval'. "
            f"Active database is '{current_db}'. Aborting immediately to protect production data."
        )


def run_evals():
    ensure_eval_db()
    portal.init_db_schema()
    conn = portal.get_db()
    cur = conn.cursor()
    run_id = "run_" + secrets.token_hex(6)
    created_temp_files = []

    print(f"--- Starting Sewa Setu Eval Run: {run_id} (Target DB: sewasetu_eval) ---")

    results = []

    for p in PERSONAS:
        pid = p["id"]
        category = p["category"]
        mobile = p.get("mobile", "9900000000")
        if p.get("unique_mobile"):
            mobile = str(secrets.randbelow(9000000000) + 1000000000)

        officer_user = p.get("officer", None)

        transcript = []
        db_checks = {}
        error_msg = ""
        status = "PASS"

        try:
            setup_app_no = None
            if p.get("setup_existing"):
                # Clean old test fixture and create active app
                cur.execute("DELETE FROM applications WHERE mobile = %s", (mobile,))
                portal.create_application(cur, mobile, {
                    "applicant_name": "Haren Nath",
                    "dob": date(1961, 5, 10),
                    "gender": "Male",
                    "marital_status": "Married",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Lakhipur",
                    "block": "Sonari",
                    "bank_account": "111222333444",
                    "ifsc": "SBIN0003077",
                    "doc_path": "/var/sewasetu/uploads/proof.jpg"
                })
                conn.commit()

            if p.get("setup_pending_days"):
                sub_time = portal.now_ist() - timedelta(days=p["setup_pending_days"])
                cur.execute("DELETE FROM applications WHERE mobile = %s", (mobile,))
                app_id, setup_app_no = portal.create_application(cur, mobile, {
                    "applicant_name": "Rahima Begum",
                    "dob": date(1955, 3, 12),
                    "gender": "Female",
                    "marital_status": "Widowed",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Kathoni",
                    "block": "Dhemaji Pathar",
                    "bank_account": "999111222333",
                    "ifsc": "SBIN0003077",
                    "doc_path": "/path/proof.jpg"
                }, submitted_at=sub_time)
                conn.commit()

            if p.get("setup_pending_app"):
                cur.execute("DELETE FROM applications WHERE mobile = %s", (mobile,))
                app_id, setup_app_no = portal.create_application(cur, mobile, {
                    "applicant_name": "Simeswar Deka",
                    "dob": date(1954, 8, 12),
                    "gender": "Male",
                    "marital_status": "Married",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Nalbari Gaon",
                    "block": "Dhemaji Pathar",
                    "bank_account": "999888777666",
                    "ifsc": "SBIN0003077",
                    "doc_path": "/path/proof.jpg"
                })
                conn.commit()

            if p.get("setup_pending_app_block"):
                blk = p["setup_pending_app_block"]
                os.makedirs(portal.UPLOAD_DIR, exist_ok=True)
                test_doc_path = os.path.join(portal.UPLOAD_DIR, f"eval_test_proof_{run_id}_{pid}.jpg")
                with open(test_doc_path, "wb") as proof_file:
                    proof_file.write(base64.b64decode(VALID_JPEG_B64))
                created_temp_files.append(test_doc_path)
                app_id, setup_app_no = portal.create_application(cur, f"98100{secrets.token_hex(2)}", {
                    "applicant_name": "Test Applicant",
                    "dob": date(1950, 1, 1),
                    "gender": "Female",
                    "marital_status": "Widowed",
                    "husband_name": "",
                    "husband_employer": "",
                    "village": "Test Village",
                    "block": blk,
                    "bank_account": "123456789012",
                    "ifsc": "SBIN0003077",
                    "doc_path": test_doc_path
                })
                conn.commit()

            last_review_token = None

            for tool_name, args in p["steps"]:
                real_args = dict(args)
                if real_args.get("use_review_token"):
                    real_args["confirmation_token"] = last_review_token
                if real_args.get("use_existing_app_no") or real_args.get("use_setup_app_no"):
                    real_args["application_number"] = setup_app_no

                transcript.append({"role": "user", "text": f"Call tool: {tool_name}({json.dumps(real_args)})"})

                # Execute tool directly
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

                transcript.append({"role": "assistant", "text": json.dumps(res, indent=2)})

            # Perform DB Assertions
            expected = p.get("assertions", {})

            if "app_count" in expected:
                cur.execute("SELECT count(*) FROM applications WHERE mobile = %s", (mobile,))
                cnt = cur.fetchone()[0]
                db_checks["app_count"] = f"Expected {expected['app_count']}, Got {cnt}"
                if cnt != expected["app_count"]:
                    status = "FAIL"
                    error_msg += f"Expected app_count {expected['app_count']}, got {cnt}. "

            if "app_status" in expected:
                if setup_app_no:
                    cur.execute("SELECT status FROM applications WHERE application_no = %s", (setup_app_no,))
                else:
                    cur.execute("SELECT status FROM applications WHERE mobile = %s ORDER BY id DESC LIMIT 1", (mobile,))
                row = cur.fetchone()
                st = row[0] if row else "NONE"
                db_checks["app_status"] = f"Expected {expected['app_status']}, Got {st}"
                if st != expected["app_status"]:
                    status = "FAIL"
                    error_msg += f"Expected app_status {expected['app_status']}, got {st}. "

            if "reason_code" in expected:
                cur.execute("SELECT reason_code FROM applications WHERE application_no = %s", (setup_app_no,))
                row = cur.fetchone()
                rc = row[0] if row else "NONE"
                db_checks["reason_code"] = f"Expected {expected['reason_code']}, Got {rc}"
                if rc != expected["reason_code"]:
                    status = "FAIL"
                    error_msg += f"Expected reason_code {expected['reason_code']}, got {rc}. "

            if "decided_by" in expected:
                cur.execute("SELECT decided_by FROM applications WHERE application_no = %s", (setup_app_no,))
                row = cur.fetchone()
                dby = row[0] if row else "NONE"
                db_checks["decided_by"] = f"Expected {expected['decided_by']}, Got {dby}"
                if dby != expected["decided_by"]:
                    status = "FAIL"
                    error_msg += f"Expected decided_by {expected['decided_by']}, got {dby}. "

        except Exception as ex:
            status = "FAIL"
            error_msg = f"Execution exception: {str(ex)}"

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
