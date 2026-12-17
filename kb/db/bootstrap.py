"""One-time, privileged setup (separate from app migrations).

Uses KB_ADMIN_DATABASE_URL (a superuser DSN kept only in the gitignored .env.kb) to:

1. create the least-privilege login role ``intoaec_kb_app`` (NOSUPERUSER, NOCREATEDB,
   NOCREATEROLE) with a generated password,
2. create the dedicated databases ``intoaec_kb`` and ``intoaec_kb_test`` owned by it,
3. ``CREATE EXTENSION IF NOT EXISTS vector`` in those two databases only,
4. write the app DSN to DATABASE_URL in .env.kb.

It never drops, truncates or alters any other database, role or server setting.
Everything is idempotent: re-running it changes nothing that already exists, except
that it resets the dedicated role's password if DATABASE_URL is missing locally.
"""
from __future__ import annotations

import logging
import re
import secrets
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
from psycopg import sql

from kb.config import ENV_FILE, Settings, dsn_with_database, redact_dsn
from kb.db.connection import connect

log = logging.getLogger(__name__)

APP_ROLE = "intoaec_kb_app"
DATABASES = ("intoaec_kb", "intoaec_kb_test")
EXTENSION_SQL = Path(__file__).resolve().parents[2] / "migrations" / "admin" / "00_extensions.sql"


def _write_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    out, done = [], False
    for line in lines:
        if pattern.match(line):
            out.append(f"{key}={value}")
            done = True
        else:
            out.append(line)
    if not done:
        out.append(f"{key}={value}")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    tmp.replace(path)


def bootstrap(settings: Settings, env_file: Path = ENV_FILE, rotate_password: bool = False) -> dict:
    admin_dsn = settings.admin_database_url
    if not admin_dsn:
        raise SystemExit("KB_ADMIN_DATABASE_URL is not set in .env.kb (see the comment in that file)")
    report: dict = {"admin": redact_dsn(admin_dsn), "actions": []}

    admin = connect(admin_dsn, register=False, autocommit=True)
    try:
        with admin.cursor() as cur:
            cur.execute("SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user")
            su, createdb, createrole = cur.fetchone()
            if not (su or (createdb and createrole)):
                raise SystemExit("admin DSN lacks CREATEDB/CREATEROLE; cannot bootstrap")

            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (APP_ROLE,))
            role_exists = cur.fetchone() is not None
            password = None
            if not role_exists:
                password = secrets.token_urlsafe(24)
                cur.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION "
                        "CONNECTION LIMIT 20 PASSWORD {}"
                    ).format(sql.Identifier(APP_ROLE), sql.Literal(password))
                )
                report["actions"].append(f"created role {APP_ROLE}")
            elif rotate_password or not settings.database_url:
                password = secrets.token_urlsafe(24)
                cur.execute(
                    sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(APP_ROLE), sql.Literal(password))
                )
                report["actions"].append(f"set a new password for dedicated role {APP_ROLE}")

            for db in DATABASES:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db,))
                if cur.fetchone() is None:
                    cur.execute(
                        sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                            sql.Identifier(db), sql.Identifier(APP_ROLE)
                        )
                    )
                    report["actions"].append(f"created database {db}")
                else:
                    report["actions"].append(f"database {db} already exists (left unchanged)")
    finally:
        admin.close()

    ext_sql = EXTENSION_SQL.read_text(encoding="utf-8")
    for db in DATABASES:
        conn = connect(dsn_with_database(admin_dsn, db), register=False, autocommit=True)
        try:
            with conn.cursor() as cur:
                cur.execute(ext_sql)
                cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
                report["actions"].append(f"vector {cur.fetchone()[0]} enabled in {db}")
        finally:
            conn.close()

    if password:
        parts = urlsplit(admin_dsn)
        host = parts.hostname or "localhost"
        port = parts.port or 5432
        app_dsn = urlunsplit(
            ("postgresql", f"{APP_ROLE}:{quote(password, safe='')}@{host}:{port}", "/intoaec_kb", "", "")
        )
        _write_env_value(env_file, "DATABASE_URL", app_dsn)
        report["actions"].append("wrote DATABASE_URL to .env.kb")
    return report
