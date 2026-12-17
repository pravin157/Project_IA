"""PostgreSQL connections with pgvector types registered on every connection."""
from __future__ import annotations

import contextlib
import logging
from typing import Iterator

import psycopg
from pgvector.psycopg import register_vector

from kb.config import Settings, redact_dsn

log = logging.getLogger(__name__)


class DatabaseUnavailable(RuntimeError):
    """Raised with a sanitized message when the database cannot be reached."""


def connect(dsn: str | None, *, register: bool = True, autocommit: bool = False) -> psycopg.Connection:
    if not dsn:
        raise DatabaseUnavailable("DATABASE_URL is not configured (set it in .env.kb)")
    try:
        conn = psycopg.connect(dsn, connect_timeout=10, application_name="intoaec-kb", autocommit=autocommit)
    except psycopg.OperationalError as exc:
        # psycopg messages never contain the password, but keep only the first line.
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
        raise DatabaseUnavailable(f"cannot connect to {redact_dsn(dsn)}: {first}") from None
    if register:
        try:
            register_vector(conn)
        except psycopg.ProgrammingError as exc:
            conn.close()
            raise DatabaseUnavailable(
                "pgvector extension is not installed in this database; run `python -m kb.cli bootstrap-db`"
            ) from exc
    return conn


@contextlib.contextmanager
def get_conn(settings: Settings, *, test: bool = False, autocommit: bool = False) -> Iterator[psycopg.Connection]:
    conn = connect(settings.test_database_url if test else settings.database_url, autocommit=autocommit)
    try:
        yield conn
    finally:
        conn.close()


def server_info(conn: psycopg.Connection) -> dict:
    with conn.cursor() as cur:
        cur.execute("SELECT current_database(), current_user, version(), current_setting('server_version_num')")
        db, user, version, vnum = cur.fetchone()
        cur.execute(
            "SELECT name, default_version, installed_version FROM pg_available_extensions WHERE name = 'vector'"
        )
        avail = cur.fetchone()
        cur.execute("SELECT extname, extversion FROM pg_extension WHERE extname = 'vector'")
        installed = cur.fetchone()
    return {
        "database": db,
        "user": user,
        "server_version": version.split(",")[0],
        "server_version_num": int(vnum),
        "vector_available": {"default_version": avail[1], "installed_version": avail[2]} if avail else None,
        "vector_installed": installed[1] if installed else None,
    }
