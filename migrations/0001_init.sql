-- 0001_init: IntoAEC knowledge-base schema (derived index; Markdown in content/help-articles is the source of truth).
-- Applied by `python -m kb.cli migrate`, tracked in kb_schema_migrations. Requires the `vector`
-- extension, which is created separately by the privileged bootstrap (migrations/admin/).

CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id            bigserial PRIMARY KEY,
    kind              text        NOT NULL DEFAULT 'ingest' CHECK (kind IN ('ingest', 'benchmark', 'test')),
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    status            text        NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'succeeded', 'failed', 'partial', 'dry_run')),
    source_commit     text,
    manifest_sha256   text,
    profile_ids       text[]      NOT NULL DEFAULT '{}',
    counts            jsonb       NOT NULL DEFAULT '{}'::jsonb,
    errors            jsonb       NOT NULL DEFAULT '[]'::jsonb,
    timings           jsonb       NOT NULL DEFAULT '{}'::jsonb,
    checkpoint        jsonb       NOT NULL DEFAULT '{}'::jsonb
);

-- One row per stable article (Freshdesk article_id). current_revision_id is the publish pointer:
-- search only ever sees chunks of the current revision of active articles.
CREATE TABLE IF NOT EXISTS articles (
    article_id          text PRIMARY KEY CHECK (article_id ~ '^[A-Za-z0-9_-]{1,64}$'),
    title               text        NOT NULL CHECK (length(title) > 0),
    parent_category     text,
    category            text        NOT NULL,
    category_path       text[]      NOT NULL DEFAULT '{}',
    rel_path            text        NOT NULL,
    source_url          text,
    is_active           boolean     NOT NULL DEFAULT true,
    current_revision_id bigint,
    first_seen_at       timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    deactivated_at      timestamptz
);
CREATE INDEX IF NOT EXISTS articles_category_idx ON articles (category);
CREATE INDEX IF NOT EXISTS articles_active_idx ON articles (is_active) WHERE is_active;

CREATE TABLE IF NOT EXISTS article_revisions (
    revision_id         bigserial PRIMARY KEY,
    article_id          text        NOT NULL REFERENCES articles (article_id) ON DELETE RESTRICT,
    content_sha256      text        NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    rel_path            text        NOT NULL,
    title               text        NOT NULL,
    frontmatter         jsonb       NOT NULL DEFAULT '{}'::jsonb,
    tags                text[]      NOT NULL DEFAULT '{}',
    raw_markdown        text        NOT NULL,
    normalized_markdown text        NOT NULL,
    plain_text          text        NOT NULL,
    source_updated_at   timestamptz,
    source_commit       text,
    ingestion_run_id    bigint REFERENCES ingestion_runs (run_id),
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (article_id, content_sha256)
);
CREATE INDEX IF NOT EXISTS article_revisions_article_idx ON article_revisions (article_id);

DO $$ BEGIN
    ALTER TABLE articles ADD CONSTRAINT articles_current_revision_fk
        FOREIGN KEY (current_revision_id) REFERENCES article_revisions (revision_id) DEFERRABLE INITIALLY DEFERRED;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS chunking_configs (
    chunking_config_id  text PRIMARY KEY CHECK (chunking_config_id ~ '^[a-z0-9][a-z0-9_.-]{0,62}$'),
    reference_tokenizer text        NOT NULL,
    target_tokens       int         NOT NULL CHECK (target_tokens BETWEEN 16 AND 2048),
    overlap_tokens      int         NOT NULL CHECK (overlap_tokens >= 0),
    max_input_tokens    int         NOT NULL,
    params              jsonb       NOT NULL DEFAULT '{}'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (overlap_tokens < target_tokens)
);

-- Chunk ids are deterministic: sha256(article_id | content_sha256 | config | ordinal).
CREATE TABLE IF NOT EXISTS article_chunks (
    chunk_id            text PRIMARY KEY CHECK (chunk_id ~ '^[0-9a-f]{32}$'),
    revision_id         bigint      NOT NULL REFERENCES article_revisions (revision_id) ON DELETE RESTRICT,
    article_id          text        NOT NULL REFERENCES articles (article_id) ON DELETE RESTRICT,
    chunking_config_id  text        NOT NULL REFERENCES chunking_configs (chunking_config_id),
    ordinal             int         NOT NULL CHECK (ordinal >= 0),
    heading_path        text[]      NOT NULL DEFAULT '{}',
    heading_text        text        NOT NULL DEFAULT '',
    char_start          int         NOT NULL CHECK (char_start >= 0),
    char_end            int         NOT NULL,
    chunk_text          text        NOT NULL CHECK (length(btrim(chunk_text)) > 0),
    embed_text          text        NOT NULL CHECK (length(btrim(embed_text)) > 0),
    embed_text_sha256   text        NOT NULL CHECK (embed_text_sha256 ~ '^[0-9a-f]{64}$'),
    token_count         int         NOT NULL CHECK (token_count > 0),
    embed_token_count   int         NOT NULL CHECK (embed_token_count > 0),
    fts                 tsvector GENERATED ALWAYS AS (
                            setweight(to_tsvector('english', heading_text), 'A') ||
                            setweight(to_tsvector('english', chunk_text), 'B')
                        ) STORED,
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (char_end > char_start),
    UNIQUE (revision_id, chunking_config_id, ordinal)
);
CREATE INDEX IF NOT EXISTS article_chunks_rev_cfg_idx ON article_chunks (revision_id, chunking_config_id);
CREATE INDEX IF NOT EXISTS article_chunks_article_idx ON article_chunks (article_id);
CREATE INDEX IF NOT EXISTS article_chunks_cfg_idx ON article_chunks (chunking_config_id);
CREATE INDEX IF NOT EXISTS article_chunks_fts_idx ON article_chunks USING gin (fts);

-- Deduplicated binary image content. Bytes live on disk (StorageProvider), never in PostgreSQL.
CREATE TABLE IF NOT EXISTS image_assets (
    sha256              text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    storage_key         text        NOT NULL UNIQUE CHECK (storage_key ~ '^images/[0-9a-f]{2}/[0-9a-f]{64}\.(png|jpg|gif|webp)$'),
    mime_type           text        NOT NULL CHECK (mime_type IN ('image/png', 'image/jpeg', 'image/gif', 'image/webp')),
    width               int         NOT NULL CHECK (width > 0),
    height              int         NOT NULL CHECK (height > 0),
    bytes               bigint      NOT NULL CHECK (bytes > 0),
    created_at          timestamptz NOT NULL DEFAULT now(),
    verified_at         timestamptz NOT NULL DEFAULT now()
);

-- Every image occurrence in an article revision, in original order (repeated screenshots keep each occurrence).
CREATE TABLE IF NOT EXISTS article_image_refs (
    ref_id              bigserial PRIMARY KEY,
    revision_id         bigint      NOT NULL REFERENCES article_revisions (revision_id) ON DELETE RESTRICT,
    article_id          text        NOT NULL REFERENCES articles (article_id) ON DELETE RESTRICT,
    ordinal             int         NOT NULL CHECK (ordinal >= 0),
    char_offset         int         NOT NULL CHECK (char_offset >= 0),
    syntax              text        NOT NULL CHECK (syntax IN ('markdown', 'html', 'obsidian')),
    original_url        text,
    original_filename   text,
    asset_sha256        text REFERENCES image_assets (sha256),
    status              text        NOT NULL CHECK (status IN ('stored', 'failed', 'rejected', 'pending')),
    failure_reason      text,
    alt_text            text,
    heading_path        text[]      NOT NULL DEFAULT '{}',
    context_before      text,
    context_after       text,
    description         text,
    description_method  text,
    description_version text,
    needs_review        boolean     NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (revision_id, ordinal),
    CHECK ((status = 'stored') = (asset_sha256 IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS article_image_refs_article_idx ON article_image_refs (article_id);
CREATE INDEX IF NOT EXISTS article_image_refs_asset_idx ON article_image_refs (asset_sha256);

CREATE TABLE IF NOT EXISTS chunk_image_refs (
    chunk_id            text   NOT NULL REFERENCES article_chunks (chunk_id) ON DELETE CASCADE,
    ref_id              bigint NOT NULL REFERENCES article_image_refs (ref_id) ON DELETE CASCADE,
    PRIMARY KEY (chunk_id, ref_id)
);
CREATE INDEX IF NOT EXISTS chunk_image_refs_ref_idx ON chunk_image_refs (ref_id);

-- Immutable embedding profiles. Exactly one may be the active production search profile.
CREATE TABLE IF NOT EXISTS embedding_profiles (
    profile_id          text PRIMARY KEY CHECK (profile_id ~ '^[a-z0-9][a-z0-9_.-]{0,62}$'),
    provider            text        NOT NULL,
    model_id            text        NOT NULL,
    model_revision      text        NOT NULL,
    dimension           int         NOT NULL CHECK (dimension BETWEEN 1 AND 4000),
    query_prefix        text        NOT NULL DEFAULT '',
    document_prefix     text        NOT NULL DEFAULT '',
    normalize           boolean     NOT NULL,
    distance_metric     text        NOT NULL DEFAULT 'cosine' CHECK (distance_metric = 'cosine'),
    max_seq_length      int         NOT NULL,
    chunking_config_id  text        NOT NULL REFERENCES chunking_configs (chunking_config_id),
    software            jsonb       NOT NULL DEFAULT '{}'::jsonb,
    purpose             text        NOT NULL DEFAULT 'benchmark' CHECK (purpose IN ('benchmark', 'production')),
    is_active           boolean     NOT NULL DEFAULT false,
    activated_at        timestamptz,
    created_at          timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS embedding_profiles_one_active ON embedding_profiles ((true)) WHERE is_active;

-- Profiles are immutable once created: only the activation fields may change.
CREATE OR REPLACE FUNCTION kb_profiles_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.provider, NEW.model_id, NEW.model_revision, NEW.dimension, NEW.query_prefix, NEW.document_prefix,
        NEW.normalize, NEW.distance_metric, NEW.max_seq_length, NEW.chunking_config_id)
       IS DISTINCT FROM
       (OLD.provider, OLD.model_id, OLD.model_revision, OLD.dimension, OLD.query_prefix, OLD.document_prefix,
        OLD.normalize, OLD.distance_metric, OLD.max_seq_length, OLD.chunking_config_id) THEN
        RAISE EXCEPTION 'embedding profile % is immutable; create a new profile id', OLD.profile_id;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS embedding_profiles_immutable ON embedding_profiles;
CREATE TRIGGER embedding_profiles_immutable BEFORE UPDATE ON embedding_profiles
    FOR EACH ROW EXECUTE FUNCTION kb_profiles_immutable();

-- Vectors of every profile in one table with an untyped `vector` column. Integrity:
--   * dims must equal the profile's registered dimension (trigger),
--   * vector_norm > 0 (pgvector itself rejects NaN/Inf on input),
--   * all queries filter by profile_id, and per-profile ANN indexes are partial expression
--     indexes on (embedding::vector(D)) WHERE profile_id = '<id>' (see kb/db/indexes.py).
CREATE TABLE IF NOT EXISTS chunk_embeddings (
    profile_id          text        NOT NULL REFERENCES embedding_profiles (profile_id) ON DELETE RESTRICT,
    chunk_id            text        NOT NULL REFERENCES article_chunks (chunk_id) ON DELETE CASCADE,
    embedding           vector      NOT NULL,
    dims                int         NOT NULL,
    input_sha256        text        NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
    status              text        NOT NULL DEFAULT 'ok' CHECK (status = 'ok'),
    created_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (profile_id, chunk_id),
    CHECK (vector_dims(embedding) = dims),
    CHECK (vector_norm(embedding) > 0)
);
CREATE INDEX IF NOT EXISTS chunk_embeddings_chunk_idx ON chunk_embeddings (chunk_id);

CREATE OR REPLACE FUNCTION kb_check_embedding_dims() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE expected int;
BEGIN
    SELECT dimension INTO expected FROM embedding_profiles WHERE profile_id = NEW.profile_id;
    IF expected IS NULL OR NEW.dims <> expected THEN
        RAISE EXCEPTION 'embedding has % dims but profile % expects %', NEW.dims, NEW.profile_id, expected;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS chunk_embeddings_dims ON chunk_embeddings;
CREATE TRIGGER chunk_embeddings_dims BEFORE INSERT OR UPDATE ON chunk_embeddings
    FOR EACH ROW EXECUTE FUNCTION kb_check_embedding_dims();

-- Embedding profiles must embed chunks of their own chunking configuration only.
CREATE OR REPLACE FUNCTION kb_check_embedding_config() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM article_chunks c JOIN embedding_profiles p ON p.chunking_config_id = c.chunking_config_id
        WHERE c.chunk_id = NEW.chunk_id AND p.profile_id = NEW.profile_id
    ) THEN
        RAISE EXCEPTION 'chunk % does not belong to the chunking config of profile %', NEW.chunk_id, NEW.profile_id;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS chunk_embeddings_config ON chunk_embeddings;
CREATE TRIGGER chunk_embeddings_config BEFORE INSERT OR UPDATE ON chunk_embeddings
    FOR EACH ROW EXECUTE FUNCTION kb_check_embedding_config();

CREATE TABLE IF NOT EXISTS benchmark_runs (
    benchmark_run_id    bigserial PRIMARY KEY,
    created_at          timestamptz NOT NULL DEFAULT now(),
    experiment          text        NOT NULL,
    split               text        NOT NULL CHECK (split IN ('dev', 'test', 'all')),
    dataset_sha256      text        NOT NULL,
    corpus_manifest_sha256 text     NOT NULL,
    profile_id          text REFERENCES embedding_profiles (profile_id),
    search_mode         text        NOT NULL,
    config              jsonb       NOT NULL DEFAULT '{}'::jsonb,
    metrics             jsonb       NOT NULL DEFAULT '{}'::jsonb,
    timings             jsonb       NOT NULL DEFAULT '{}'::jsonb,
    environment         jsonb       NOT NULL DEFAULT '{}'::jsonb
);

-- Published search view: current revision of active articles only.
CREATE OR REPLACE VIEW published_chunks AS
SELECT c.*, a.title, a.category, a.parent_category, a.source_url, a.rel_path
FROM article_chunks c
JOIN articles a ON a.article_id = c.article_id AND a.current_revision_id = c.revision_id
WHERE a.is_active;
