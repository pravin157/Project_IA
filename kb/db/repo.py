"""Small repository helpers shared by ingestion, retrieval and benchmarking (parameterized SQL only)."""
from __future__ import annotations

import json
import logging

import psycopg
from psycopg.types.json import Jsonb

from kb.config import validate_profile_id
from kb.content.chunker import ChunkingConfig
from kb.embeddings.base import parse_profile_id
from kb.embeddings.specs import REFERENCE_TOKENIZER

log = logging.getLogger(__name__)


def ensure_chunking_config(conn: psycopg.Connection, cfg: ChunkingConfig) -> str:
    row = conn.execute(
        "SELECT target_tokens, overlap_tokens, params FROM chunking_configs WHERE chunking_config_id = %s",
        (cfg.config_id,),
    ).fetchone()
    if row:
        if row[2] != cfg.as_params():
            raise RuntimeError(f"chunking config {cfg.config_id} exists with different parameters")
        return cfg.config_id
    conn.execute(
        """INSERT INTO chunking_configs (chunking_config_id, reference_tokenizer, target_tokens, overlap_tokens,
                                         max_input_tokens, params)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (cfg.config_id, f"{REFERENCE_TOKENIZER[0]}@{REFERENCE_TOKENIZER[1]}", cfg.target_tokens,
         cfg.overlap_tokens, cfg.max_input_tokens, Jsonb(cfg.as_params())),
    )
    return cfg.config_id


def ensure_profile(conn: psycopg.Connection, profile_id: str, software: dict | None = None,
                   purpose: str = "benchmark") -> dict:
    pdef = parse_profile_id(profile_id)
    spec = pdef.spec
    want = {
        "provider": "sentence-transformers",
        "model_id": spec.model_id,
        "model_revision": spec.revision,
        "dimension": spec.dimension,
        "query_prefix": spec.query_prefix,
        "document_prefix": spec.document_prefix,
        "normalize": spec.normalize,
        "max_seq_length": spec.max_seq_length,
        "chunking_config_id": pdef.chunking_config_id,
    }
    row = conn.execute(
        """SELECT provider, model_id, model_revision, dimension, query_prefix, document_prefix, normalize,
                  max_seq_length, chunking_config_id FROM embedding_profiles WHERE profile_id = %s""",
        (profile_id,),
    ).fetchone()
    if row:
        have = dict(zip(want.keys(), row))
        if have != want:
            raise RuntimeError(f"profile {profile_id} exists with different settings: {have} != {want}")
        return want
    conn.execute(
        """INSERT INTO embedding_profiles (profile_id, provider, model_id, model_revision, dimension, query_prefix,
               document_prefix, normalize, max_seq_length, chunking_config_id, software, purpose)
           VALUES (%(profile_id)s, %(provider)s, %(model_id)s, %(model_revision)s, %(dimension)s, %(query_prefix)s,
               %(document_prefix)s, %(normalize)s, %(max_seq_length)s, %(chunking_config_id)s, %(software)s, %(purpose)s)""",
        {**want, "profile_id": profile_id, "software": Jsonb(software or {}), "purpose": purpose},
    )
    return want


def get_profile(conn: psycopg.Connection, profile_id: str) -> dict | None:
    validate_profile_id(profile_id)
    cur = conn.execute(
        """SELECT profile_id, model_id, model_revision, dimension, query_prefix, document_prefix, normalize,
                  chunking_config_id, is_active, purpose FROM embedding_profiles WHERE profile_id = %s""",
        (profile_id,),
    )
    row = cur.fetchone()
    if not row:
        return None
    return dict(zip([d.name for d in cur.description], row))


def active_profile(conn: psycopg.Connection) -> str | None:
    row = conn.execute("SELECT profile_id FROM embedding_profiles WHERE is_active").fetchone()
    return row[0] if row else None


def activate_profile(conn: psycopg.Connection, profile_id: str, *, allow_replace: bool = False) -> dict:
    """Make ``profile_id`` the production search profile after verifying its vectors are complete."""
    validate_profile_id(profile_id)
    with conn.transaction():
        current = active_profile(conn)
        if current and current != profile_id and not allow_replace:
            raise RuntimeError(
                f"profile {current} is already active; pass --replace to switch (the old profile is kept, not deleted)"
            )
        missing = conn.execute(
            """SELECT count(*) FROM published_chunks c JOIN embedding_profiles p
                   ON p.chunking_config_id = c.chunking_config_id AND p.profile_id = %s
               LEFT JOIN chunk_embeddings e ON e.chunk_id = c.chunk_id AND e.profile_id = p.profile_id
               WHERE e.chunk_id IS NULL""",
            (profile_id,),
        ).fetchone()[0]
        total = conn.execute(
            """SELECT count(*) FROM published_chunks c JOIN embedding_profiles p
                   ON p.chunking_config_id = c.chunking_config_id AND p.profile_id = %s""",
            (profile_id,),
        ).fetchone()[0]
        if total == 0 or missing:
            raise RuntimeError(f"profile {profile_id} is incomplete: {missing} of {total} published chunks lack vectors")
        conn.execute("UPDATE embedding_profiles SET is_active = false WHERE is_active AND profile_id <> %s", (profile_id,))
        conn.execute(
            "UPDATE embedding_profiles SET is_active = true, purpose = 'production', activated_at = now() "
            "WHERE profile_id = %s",
            (profile_id,),
        )
    return {"active_profile": profile_id, "previous": current, "published_chunks_with_vectors": total}


def to_json(obj) -> str:
    return json.dumps(obj, default=str, sort_keys=True)
