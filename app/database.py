"""Shared PostgreSQL connection setup for the portal and scheduled jobs."""

import os
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import psycopg2


def _database_url_for_name(dsn, database_name):
    parsed = urlsplit(dsn)
    if parsed.scheme not in ("postgres", "postgresql") or not parsed.netloc:
        raise ValueError("DATABASE_URL must be a PostgreSQL connection URL.")

    query = parse_qsl(parsed.query, keep_blank_values=True)
    db_host = (parsed.hostname or "").lower()
    local_hosts = {"localhost", "127.0.0.1", "::1", "postgres", "db"}

    if (
        os.environ.get("APP_ENV", "").lower() == "production"
        or db_host not in local_hosts
    ):
        query = [(key, value) for key, value in query if key != "sslmode"]
        query.append(("sslmode", "require"))

    return urlunsplit((
        parsed.scheme,
        parsed.netloc,
        "/" + quote(database_name, safe=""),
        urlencode(query),
        parsed.fragment,
    ))


def connect(config, database_name=None):
    database_name = database_name or os.environ.get("SEWASETU_DB_NAME")
    if not database_name:
        database_name = config.get("database", "name")

    dsn = None
    if database_name == "sewasetu_eval":
        dsn = os.environ.get("EVAL_DATABASE_URL")
    dsn = dsn or os.environ.get("DATABASE_URL")
    if dsn:
        return psycopg2.connect(_database_url_for_name(dsn, database_name))

    return psycopg2.connect(
        host=os.environ.get("DB_HOST") or config.get("database", "host"),
        port=os.environ.get("DB_PORT") or config.get("database", "port"),
        dbname=database_name,
        user=os.environ.get("DB_USER") or config.get("database", "user"),
        password = (
            os.environ.get("DB_PASSWORD")
            if "DB_PASSWORD" in os.environ
            else config.get("database", "password")
        ),
    )
