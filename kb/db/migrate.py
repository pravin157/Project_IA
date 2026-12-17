"""Tracked, forward-only SQL migrations (never destructive, never automatic resets)."""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

import psycopg

from kb.config import PROJECT_ROOT

log = logging.getLogger(__name__)
MIGRATIONS_DIR = PROJECT_ROOT / "migrations"
_NAME_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def discover(directory: Path = MIGRATIONS_DIR) -> list[tuple[str, Path]]:
    found = []
    for p in sorted(directory.glob("*.sql")):
        m = _NAME_RE.match(p.name)
        if m:
            found.append((m.group(1), p))
    return found


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations, each in its own transaction. Returns applied versions.

    Requires an autocommit connection so that every ``conn.transaction()`` block is a real
    BEGIN/COMMIT (in non-autocommit mode psycopg would nest them as savepoints of one
    implicit transaction that is lost if the caller never commits).
    """
    if not conn.autocommit:
        raise ValueError("migrate() needs an autocommit connection")
    with conn.transaction():
        conn.execute(
            """CREATE TABLE IF NOT EXISTS kb_schema_migrations (
                   version text PRIMARY KEY, filename text NOT NULL, checksum text NOT NULL,
                   applied_at timestamptz NOT NULL DEFAULT now())"""
        )
    applied = {
        row[0]: row[1] for row in conn.execute("SELECT version, checksum FROM kb_schema_migrations").fetchall()
    }
    done = []
    for version, path in discover(directory):
        body = path.read_text(encoding="utf-8")
        checksum = hashlib.sha256(body.encode()).hexdigest()
        if version in applied:
            if applied[version] != checksum:
                raise RuntimeError(
                    f"migration {path.name} changed after it was applied; add a new migration instead"
                )
            continue
        with conn.transaction():
            conn.execute(body)
            conn.execute(
                "INSERT INTO kb_schema_migrations (version, filename, checksum) VALUES (%s, %s, %s)",
                (version, path.name, checksum),
            )
        log.info("applied migration %s", path.name)
        done.append(version)
    return done
