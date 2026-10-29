"""Initialize only the application and isolated evaluation databases."""

import os
import sys

import psycopg2
from psycopg2 import sql

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

import app as portal


def create_local_eval_database():
    if portal.APP_ENV in ("production", "demo"):
        return

    conn = portal.get_db("postgres")
    conn.autocommit = True
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s",
            ("sewasetu_eval",),
        )
        if not cur.fetchone():
            cur.execute(
                sql.SQL("CREATE DATABASE {}").format(
                    sql.Identifier("sewasetu_eval")
                )
            )
    finally:
        cur.close()
        conn.close()


def initialize_database(database_name):
    conn = portal.get_db(database_name)
    cur = conn.cursor()
    try:
        schema_path = os.path.join(BASE_DIR, "schema.sql")
        with open(schema_path, encoding="utf-8") as schema_file:
            cur.execute(schema_file.read())
        conn.commit()
    finally:
        cur.close()
        conn.close()

    previous_name = os.environ.get("SEWASETU_DB_NAME")
    os.environ["SEWASETU_DB_NAME"] = database_name
    try:
        portal.init_db_schema()
    finally:
        if previous_name is None:
            os.environ.pop("SEWASETU_DB_NAME", None)
        else:
            os.environ["SEWASETU_DB_NAME"] = previous_name


def main():
    create_local_eval_database()
    for database_name in ("sewasetu", "sewasetu_eval"):
        try:
            initialize_database(database_name)
        except psycopg2.Error as exc:
            if database_name == "sewasetu_eval":
                raise RuntimeError(
                    "The isolated sewasetu_eval database must be provisioned "
                    "before startup."
                ) from exc
            raise


if __name__ == "__main__":
    main()
