# -*- coding: utf-8 -*-
"""
Safe migration script to enforce uniqueness constraint on applications(application_no).

Requirements:
1. Fail closed: strictly target only 'sewasetu_eval' and reject any other database before connecting.
2. If no database argument is supplied, exit with a clear error without connecting.
3. Detect existing duplicates before applying a uniqueness constraint.
4. If duplicates exist, fail clearly and report the affected identifiers without
   automatically changing, deleting, or renumbering production records.
5. If no duplicates exist, safely apply the UNIQUE constraint or index.
6. Idempotent: safe to run against an already migrated schema.
"""

import os
import sys
import configparser
import psycopg2

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
config = configparser.ConfigParser()
config.read(os.path.join(BASE_DIR, "config", "app.ini"))

TARGET_DB = "sewasetu_eval"


def get_db(dbname=None):
    """Connect to the database, enforcing that only 'sewasetu_eval' is allowed.
    Fails closed before opening any connection if the database name is missing or anything else.
    """
    if not dbname:
        raise ValueError("Database name is required. Refusing to connect.")
    if dbname != TARGET_DB:
        raise ValueError(
            f"SAFETY VIOLATION: Refusing to connect to '{dbname}'. "
            f"This migration must target only '{TARGET_DB}'."
        )
    return psycopg2.connect(
        host=config.get("database", "host"),
        port=config.get("database", "port"),
        dbname=TARGET_DB,
        user=config.get("database", "user"),
        password=config.get("database", "password"),
    )


def check_existing_constraint(cur):
    """Check if uniqueness constraint or unique index on application_no already exists."""
    cur.execute("""
        SELECT conname
        FROM pg_constraint
        WHERE conrelid = 'applications'::regclass
          AND contype = 'u'
          AND conkey = ARRAY[(
              SELECT attnum FROM pg_attribute
              WHERE attrelid = 'applications'::regclass AND attname = 'application_no'
          )];
    """)
    row = cur.fetchone()
    if row:
        return row[0]

    cur.execute("""
        SELECT indexname
        FROM pg_indexes
        WHERE tablename = 'applications'
          AND indexdef ILIKE '%UNIQUE%'
          AND indexdef ILIKE '%application_no%';
    """)
    row = cur.fetchone()
    if row:
        return row[0]

    return None


def find_duplicates(cur):
    """Find any duplicate application_no values."""
    cur.execute("""
        SELECT application_no, count(*) as cnt, array_agg(id ORDER BY id ASC) as ids
        FROM applications
        WHERE application_no IS NOT NULL
        GROUP BY application_no
        HAVING count(*) > 1
        ORDER BY count(*) DESC;
    """)
    return cur.fetchall()


def migrate_uniqueness(dbname=None):
    if not dbname:
        err_msg = (
            "ERROR: No target database argument supplied. "
            f"This migration fails closed and strictly requires target '{TARGET_DB}'."
        )
        print(f"[FAILED] {err_msg}", file=sys.stderr)
        return False, err_msg

    if dbname != TARGET_DB:
        err_msg = (
            f"ERROR: Refusing to migrate database '{dbname}'. "
            f"This migration strictly targets '{TARGET_DB}' only."
        )
        print(f"[FAILED] {err_msg}", file=sys.stderr)
        return False, err_msg

    conn = get_db(dbname)
    cur = conn.cursor()

    try:
        # Check if already present
        existing = check_existing_constraint(cur)
        if existing:
            print(f"[OK] Uniqueness constraint/index '{existing}' already exists on applications(application_no).")
            return True, f"Constraint '{existing}' already present"

        # Check for duplicates before attempting constraint creation
        duplicates = find_duplicates(cur)
        if duplicates:
            total_dup_keys = len(duplicates)
            total_affected_rows = sum(r[1] for r in duplicates)
            msg_lines = [
                f"[FAILED] Cannot apply uniqueness constraint: found {total_dup_keys} duplicate application number(s) "
                f"affecting {total_affected_rows} total rows.",
                "Production records are strictly preserved without deletion or renumbering. Affected records:"
            ]
            for app_no, cnt, ids in duplicates[:25]:
                msg_lines.append(f"  - application_no: '{app_no}' | count: {cnt} | IDs: {ids}")
            if total_dup_keys > 25:
                msg_lines.append(f"  ... and {total_dup_keys - 25} more duplicate keys.")
            msg_lines.append("ACTION REQUIRED: Manual investigation required to resolve duplicate identifiers before migration.")
            full_msg = "\n".join(msg_lines)
            print(full_msg, file=sys.stderr)
            return False, full_msg

        # No duplicates exist: safely apply the uniqueness constraint
        cur.execute("""
            ALTER TABLE applications
            ADD CONSTRAINT uq_applications_application_no UNIQUE (application_no);
        """)
        conn.commit()
        print("[SUCCESS] Successfully added constraint 'uq_applications_application_no' on applications(application_no).")
        return True, "Constraint 'uq_applications_application_no' successfully created"

    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print(
            "ERROR: No target database argument supplied.\n"
            "Usage: python migrate_unique_application_no.py <database_name>\n"
            f"This migration fails closed and strictly requires target '{TARGET_DB}'.",
            file=sys.stderr,
        )
        sys.exit(1)

    db = sys.argv[1].strip()
    if db != TARGET_DB:
        print(
            f"ERROR: Refusing to migrate database '{db}'. "
            f"This migration strictly targets '{TARGET_DB}' only.",
            file=sys.stderr,
        )
        sys.exit(1)

    ok, _ = migrate_uniqueness(db)
    sys.exit(0 if ok else 1)
