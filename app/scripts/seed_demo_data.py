"""Insert only missing synthetic pending demo applications into the primary DB."""

import ipaddress
import os
import sys
from datetime import timedelta
from urllib.parse import urlsplit

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import app as portal


DEMO_APPLICATIONS = (
    ("DEMO-SSP-0001", "0000000001", "Demo Applicant One", "1960-01-01",
     "Sample Village", "Sonari", 1),
    ("DEMO-SSP-0002", "0000000002", "Demo Applicant Two", "1955-05-10",
     "Example Hamlet", "Rajapara", 5),
    ("DEMO-SSP-0003", "0000000003", "Demo Applicant Three", "1950-09-20",
     "Fictional Town", "Dhemaji Pathar", portal.SLA_DAYS + 2),
)


def main(confirm_synthetic_target=False):
    if portal.APP_ENV != "demo" or not portal.DEMO_AUTH_ENABLED:
        raise RuntimeError(
            "Demo fixtures may only be initialized with demo authentication enabled."
        )
    if {row[1] for row in DEMO_APPLICATIONS} != portal.DEMO_ALLOWED_MOBILES:
        raise RuntimeError(
            "DEMO_ALLOWED_MOBILES must exactly match the reserved fixture identities."
        )
    if not confirm_synthetic_target:
        raise RuntimeError(
            "Refusing to seed without --confirm-synthetic-target after verifying the database."
        )

    database_url = os.environ.get("DATABASE_URL", "")
    parsed_database_url = urlsplit(database_url)
    hostname = (parsed_database_url.hostname or "").lower()
    local_hosts = {"localhost", "db", "postgres"}
    is_loopback = False
    try:
        is_loopback = ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        pass
    if (
        parsed_database_url.scheme not in ("postgres", "postgresql")
        or parsed_database_url.path != "/sewasetu"
        or not hostname
        or hostname in local_hosts
        or is_loopback
    ):
        raise RuntimeError(
            "Refusing to seed: DATABASE_URL must target the external primary sewasetu database."
        )

    conn = portal.get_db("sewasetu")
    cur = conn.cursor()
    inserted = already_existing = skipped = 0
    now = portal.now_ist()
    try:
        cur.execute("SELECT current_database()")
        db_row = cur.fetchone()
        if not db_row or db_row[0] != "sewasetu":
            raise RuntimeError("Refusing to seed: connection is not the primary sewasetu database.")

        # Serialize concurrent invocations so a missing identity cannot be inserted twice.
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("sewasetu-demo-seed-v1",))

        for app_no, mobile, name, dob, village, block, age_days in DEMO_APPLICATIONS:
            cur.execute(
                """SELECT application_no, mobile FROM applications
                   WHERE application_no = %s OR mobile = %s FOR UPDATE""",
                (app_no, mobile),
            )
            matches = cur.fetchall()
            exact = len(matches) == 1 and matches[0] == (app_no, mobile)
            if exact:
                already_existing += 1
            elif matches:
                skipped += 1
                continue
            else:
                submitted_at = now - timedelta(days=age_days)
                cur.execute(
                    """INSERT INTO applications
                       (application_no, applicant_name, mobile, dob, village, block,
                        bank_account, ifsc, status, submitted_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'PENDING', %s)
                       ON CONFLICT DO NOTHING RETURNING id""",
                    (app_no, name, mobile, dob, village, block, "000000000000",
                     "DEMO0000000", submitted_at),
                )
                if cur.fetchone():
                    inserted += 1
                else:
                    # A uniqueness conflict outside the earlier identity query is
                    # unexpected; count it as skipped and never overwrite a row.
                    skipped += 1
                    continue

            dob_parts = dob.split("-")
            password = dob_parts[2] + dob_parts[1] + dob_parts[0]
            cur.execute(
                "INSERT INTO portal_users (mobile, password_hash) VALUES (%s, %s) "
                "ON CONFLICT (mobile) DO NOTHING",
                (mobile, portal.hash_password(password)),
            )

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()

    print(
        "Synthetic demo applications: inserted=%d already_existing=%d skipped=%d"
        % (inserted, already_existing, skipped)
    )


if __name__ == "__main__":
    main(confirm_synthetic_target="--confirm-synthetic-target" in sys.argv[1:])
