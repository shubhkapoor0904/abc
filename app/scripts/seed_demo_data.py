"""Insert a small, synthetic-only demo fixture set into the portal database."""

import os
import sys
from datetime import timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import app as portal


DEMO_APPLICATIONS = (
    ("DEMO-SSP-0001", "0000000001", "Demo Applicant One", "1960-01-01",
     "Sample Village", "Sonari", "PENDING", 1),
    ("DEMO-SSP-0002", "0000000002", "Demo Applicant Two", "1955-05-10",
     "Example Hamlet", "Rajapara", "APPROVED", 5),
    ("DEMO-SSP-0003", "0000000003", "Demo Applicant Three", "1950-09-20",
     "Fictional Town", "Dhemaji Pathar", "PENDING", portal.SLA_DAYS + 2),
)


def main():
    if portal.APP_ENV != "demo" or not portal.DEMO_AUTH_ENABLED:
        raise RuntimeError("Demo fixtures may only be initialized with demo authentication enabled.")
    if not {row[1] for row in DEMO_APPLICATIONS} <= portal.DEMO_ALLOWED_MOBILES:
        raise RuntimeError("DEMO_ALLOWED_MOBILES must include all reserved fixture identities.")

    portal.init_db_schema()
    conn = portal.get_db("sewasetu")
    cur = conn.cursor()
    now = portal.now_ist()
    inserted = 0
    try:
        for app_no, mobile, name, dob, village, block, status, age_days in DEMO_APPLICATIONS:
            submitted_at = now - timedelta(days=age_days)
            cur.execute(
                """INSERT INTO applications
                   (application_no, applicant_name, mobile, dob, village, block,
                    bank_account, ifsc, status, submitted_at, decided_at, decided_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           CASE WHEN %s = 'APPROVED' THEN %s ELSE NULL END,
                           CASE WHEN %s = 'APPROVED' THEN 'demo-fixture' ELSE NULL END)
                   ON CONFLICT (application_no) DO NOTHING
                   RETURNING id""",
                (app_no, name, mobile, dob, village, block, "000000000000",
                 "DEMO0000000", status, submitted_at, status, submitted_at,
                 status),
            )
            row = cur.fetchone()
            if row:
                inserted += 1
                portal.write_audit(
                    cur, row[0], "DEMO_SEED", "system:demo-fixture",
                    "synthetic demo record",
                )
            cur.execute(
                "INSERT INTO portal_users (mobile, password_hash) VALUES (%s, %s) "
                "ON CONFLICT (mobile) DO NOTHING",
                (mobile, portal.hash_password(dob[8:10] + dob[5:7] + dob[:4])),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()
    print("Synthetic demo applications inserted: %d" % inserted)


if __name__ == "__main__":
    main()
