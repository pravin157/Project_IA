-- Privileged, one-time setup. Run ONLY in the dedicated intoaec_kb / intoaec_kb_test
-- databases, as a role allowed to create extensions (applied by `python -m kb.cli bootstrap-db`).
-- The application role never needs superuser.
CREATE EXTENSION IF NOT EXISTS vector;
