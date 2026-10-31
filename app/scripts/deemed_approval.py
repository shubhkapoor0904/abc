# -*- coding: utf-8 -*-
"""
Nightly deemed-approval job.

Under the Purvanchal Right to Public Services Act, an application not processed
within the statutory SLA stands approved. This job marks such applications
DEEMED_APPROVED and notifies the applicant by SMS.

Scheduled via cron, 02:00 daily. See deploy/crontab.
"""

import os
import sys
import configparser
from datetime import datetime, timedelta

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import app as portal
import database

config = configparser.ConfigParser()
CONFIG_PATH = os.path.join(BASE_DIR, "config", "app.ini")
with open(CONFIG_PATH) as fh:
    config.read_file(fh)

from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

def now_ist():
    return datetime.now(IST).replace(tzinfo=None)

SLA_DAYS = config.getint("pension", "sla_days")


def process_approvals():
    if portal.APP_ENV in ("production", "demo"):
        # Scheduled work must always target the operational database. In these
        # environments the evaluation database is never a valid target.
        dbname = "sewasetu"
    else:
        dbname = os.environ.get("SEWASETU_DB_NAME") or config.get("database", "name")
    conn = database.connect(config, dbname)
    cur = conn.cursor()
    curr_time = now_ist()
    cutoff = curr_time - timedelta(days=SLA_DAYS)
    cur.execute(
        """UPDATE applications
           SET status = 'DEEMED_APPROVED', decided_at = %s, decided_by = 'RTPS-AUTO'
           WHERE status = 'PENDING' AND submitted_at < %s
           RETURNING id, application_no, mobile""",
        (curr_time, cutoff))
    rows = cur.fetchall()
    for app_id, app_no, mobile in rows:
        cur.execute("INSERT INTO audit_log (application_id, action, actor, note, at) "
                    "VALUES (%s, 'DEEMED_APPROVED', 'system:rtps-cron', "
                    "'not processed within SLA', %s)", (app_id, curr_time))

    conn.commit()
    delivery_failures = 0
    sms_unavailable = portal.APP_ENV == "demo"
    if not sms_unavailable:
        for app_id, app_no, mobile in rows:
            try:
                portal.send_sms(
                    mobile,
                    "Sewa Setu: your pension application %s stands approved "
                    "under the RTPS Act." % app_no,
                )
            except requests.RequestException as exc:
                delivery_failures += 1
                print(
                    "SMS notification failed (%s)." % type(exc).__name__,
                    file=sys.stderr,
                )
    print("%s deemed approval: %d applications approved"
          % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), len(rows)))
    cur.close()
    conn.close()
    return {
        "approved": len(rows),
        "sms_sent": max(0, len(rows) - delivery_failures) if not sms_unavailable else 0,
        "sms_failed": delivery_failures,
        "sms_unavailable": len(rows) if sms_unavailable else 0,
    }


def main():
    result = process_approvals()
    if result["sms_unavailable"]:
        print("SMS notifications were not sent in demo mode.", file=sys.stderr)
    return 1 if result["sms_failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
