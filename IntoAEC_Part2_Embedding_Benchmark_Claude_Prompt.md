# Claude Code — IntoAEC Part 2: Knowledge Base, PostgreSQL/pgvector and Embedding Benchmark

## 1. Role, context and objective

Act as a senior Python backend engineer, information-retrieval/ML engineer and database engineer. Work directly in my local IntoAEC project directory, inspect the real files and implement a working, testable pipeline. Do not stop at a design document, generate simulated results, or tell me to rebuild work already completed.

Context:
- Company: IntoAEC, a construction/project-management platform.
- Original public help center: https://intoaecorg.freshdesk.com/en/support/solutions
- I have already scraped the help articles into Markdown files in an Obsidian vault. Locate and reuse this actual corpus and existing scraper/downloaded images if available. Do not scrape again unless a missing authorized asset genuinely requires it.
- Part 1 is a separate feature in https://github.com/pravin157/Project_IA: help-article reader and content editor inside the existing admin portal. Approved Markdown changes are reviewed through GitHub PRs. Do not rebuild or modify the Part 1 UI unnecessarily. The approved Markdown corpus is the source of truth; PostgreSQL is a derived, searchable index.
- I use a Windows laptop and have installed PostgreSQL locally. The actual server version, port, database name, pgvector installation, PATH and credentials must be verified; do not assume they are ready or require me to reinstall PostgreSQL.
- My lead wants article text converted into embeddings and saved in a vector database. Images must remain actual files in local storage for now, with metadata including URL and description. They will migrate to S3 later.
- Additionally, build rigorous embedding benchmarking, retrieval evaluation, database testing and a measured recommendation of the best local configuration for our corpus.
- Use local, open-source embedding models by default. Ollama is optional, not a dependency. Do not call paid APIs, external AI/vision services, or transmit corpus data without my permission.

Deliver an end-to-end system: Markdown ingestion → normalized articles/chunks and image records → embeddings → PostgreSQL/pgvector → semantic search → benchmarking and automated tests → documented recommendation and repeatable workflows.

## 2. Phase 0 — discover and baseline

1. Inspect AGENTS.md/CLAUDE.md and repository structure, git status and active branch. Find the vault and existing scripts. Do not change branches, wipe files, commit or push without my permission. Preserve unrelated work.
2. Audit all actual Markdown files: category/folder hierarchy, original article IDs/URLs, frontmatter, heading structure, language, duplicate titles, aliases, links, relative/Obsidian-style image references, remote assets, hidden .obsidian configuration, non-article files, malformed content, and missing images. Record counts. Do not invent corpus counts.
3. Check Windows environment and tools: Python version, package manager, architecture, CPU, RAM and available GPU (if any), disk space, postgres service status, psql and PostgreSQL server versions. If psql is not on PATH, locate the installed binary or use a safe configured full path. Do not reinstall existing software.
4. Check available PostgreSQL extensions, exact major version and whether pgvector is available. Distinguish the server extension from the Python pgvector client library: installing the Python package does not install the database extension.
5. Verify the real database connection using a configured DSN without printing credentials. Ask me only for missing inputs: approved vault path if ambiguous, existing host/port/user/database, whether I can create a dedicated DB/extension, or approved credentials. Do not ask me to paste secrets into chat; instruct me to set them locally in .env.
6. Determine approved data scope. Project_IA is publicly visible: do not commit credentials, private articles, account/client screenshots, unrelated vault notes, model weights, large benchmark data or DB dumps into the public repository. Use approved local project folders and ignore generated artifacts.
7. Give me a short plan and audit report showing what already works and what is blocked. Continue safe implementation and testing of independent components while addressing genuine blockers.

## 3. Technology and environment

Prefer:
- Python 3.11+ compatible with installed ML packages; adapt to the actual laptop environment.
- Existing Python tooling if available; otherwise a local .venv, pinned/resolved dependencies and a Windows-friendly requirements file or pyproject.toml with lockfile.
- psycopg (v3) or existing compatible DB client, pgvector Python adapter, NumPy, sentence-transformers, suitable safe YAML/Markdown parser, Pillow for validating images, pytest.
- PostgreSQL + server-side pgvector extension. Use built-in PostgreSQL full-text search as the lexical baseline.
- CPU by default; use compatible GPU only if discovered and actually beneficial. Keep models loaded one at a time if memory is limited; batch with configurable size and graceful recovery.
- Optional FastAPI only if a local API is useful/needed; start with a robust CLI and search service. Do not introduce unnecessary microservices or a second frontend.

Environment configuration, with placeholders only:
    DATABASE_URL=postgresql://<user>:<password>@localhost:<port>/<dedicated_db>
    VAULT_PATH=<actual approved local vault path>
    IMAGE_STORAGE_ROOT=<approved local storage directory>
    IMAGE_BASE_URL=http://127.0.0.1:8000/images
    EMBEDDING_DEVICE=cpu
    EMBEDDING_BATCH_SIZE=32
    ACTIVE_PROFILE=<selected profile>
    LOG_LEVEL=INFO

Prefer .env.local or existing project conventions; keep .env, caches, model weights, generated test artifacts and files containing private data out of version control. Do not expose DB credentials, local disk paths or internal corpus through logs or public endpoints. Use parameterized SQL and a least-privilege DB runtime role.

## 4. PostgreSQL and pgvector setup — mandatory real integration

Use the PostgreSQL already installed on my laptop.

1. Verify connection and run the following (or equivalent) safely:
    SELECT current_database(), current_user, version();
    SELECT name, default_version, installed_version
    FROM pg_available_extensions WHERE name = 'vector';

2. Use a dedicated IntoAEC knowledge-base database (e.g. intoaec_kb) or dedicated schema in an explicitly approved database. Do not use/drop/truncate or modify existing sales/customer database tables. Do not change server-wide authentication or grant superuser access to the application.

3. Enable CREATE EXTENSION IF NOT EXISTS vector only in the approved database when the extension is available and I have authorized the necessary privilege. Verify:
    SELECT extname, extversion FROM pg_extension WHERE extname = 'vector';
   If missing on Windows, identify PostgreSQL major version, bitness, actual PGROOT and official compatible pgvector release/install guidance. Explain exact safe installation steps for the user's setup; do not obtain random DLLs or incompatible binaries, overwrite installations, disable security or demand unnecessary privileges. Do not pretend vectors were stored until integration works.

4. Add versioned, repeatable SQL migrations with constraints, FKs, indexes and schema documentation. Separate any extension setup requiring elevated privilege from app migrations and runtime use. Make migrations idempotent or tracked; no automatic destructive resets.

5. Perform actual integration verification: insert a small known vector in a test-only table/transaction, query nearest neighbors using cosine distance, validate expected ranking and roll back/remove only test-owned data. Register pgvector types on every new DB connection or pool initialization. Exercise Unicode, transactions and error handling.

Reference official pgvector docs: https://github.com/pgvector/pgvector. Check installed version capabilities rather than blindly using latest syntax.

## 5. Data model

The exact table names may adapt to existing conventions. Minimum suggested entities:

- articles: stable article_id (original Freshdesk ID where available, otherwise deterministic stable ID mapped to canonical path); title, category/folder hierarchy, approved repo/vault relative path, source URL, original/normalized Markdown, plain text, tags, source_updated_at (only when known), content checksum, ingestion timestamps, source revision and active status.
- article_chunks: chunk_id, article_id FK, chunking_config/version, ordinal, heading path, source span or equivalent traceable location, chunk_text, embedding input checksum, text/token count, active/version state. Unique article/revision/config/ordinal; duplicate detection. Preserve chunks' source relationship.
- article_images or assets + article_image_refs: image_id, local relative storage key, local URL, original source URL if present, original filename, verified MIME, width, height, bytes, SHA-256 checksum, alt text, description, description_method/version, association with article_id/chunk_id when known, original order and surrounding heading/text. Deduplicate binary content while preserving every image occurrence. Keep underlying image bytes out of PostgreSQL.
- embedding_profiles: immutable profile ID, provider, model ID and pinned revision, vector dimension, query/document formatting, normalization, distance metric, chunking config and software version. Mark exactly one approved active production search profile per corpus/version.
- chunk_embeddings: chunk_id, profile_id, vector, input_hash, timestamps and status; enforce uniqueness (profile_id, chunk_id), matching dimensions, valid nonzero finite vectors and referential integrity. Do not compare vectors from different models/profiles, including distinct models with equal dimensions.
- ingestion_runs: run ID, source revision/hash, profile, counts, status, errors/sanitized diagnostics, timings and checkpoints.
- Optional benchmark_runs and benchmark_results: dataset version/checksum, corpus revision, model/profile revision, search mode, metrics, timings and reproducibility settings. Export machine-readable reports even if DB results tables are omitted.

Support multiple model dimensions during benchmarking without padding/truncating to force common size. One sound design is a vector column with variable declared dimension for benchmark rows, a controlled profile/dimension registry with dimension checks, and exact queries filtered by profile. For the final active profile, use an isolated typed vector(D) table or appropriately typed expression/partial index per profile with a query that exactly matches the index. Alternatively use separate migration-managed typed tables for profiles. Choose one and explain it. Do not construct raw SQL table/index names from untrusted inputs. Do not index a mixed-dimensional column without appropriate constraints/casts. Ensure old profile data is isolated and remains reproducible.

Store a PostgreSQL full-text search representation of chunks/article text and create a GIN index if supported and useful. Use stable foreign keys to retrieve original article, heading, source URL and related image metadata with a search result. Index common join/filter columns. Reflect versioned content and profile state when querying so stale revisions cannot leak into published results.

## 6. Ingestion pipeline

Implement transparent, resumable CLI commands for inspect, migrate, ingest, search, benchmark and test. Reuse existing scraper output as input and preserve original Markdown; never destructively mutate the vault.

### 6.1 Extract and normalize
- Recursively scan only the explicitly approved corpus. Skip .obsidian, generated files, unrelated notes, unsupported types and symlinks escaping approved roots.
- Parse frontmatter safely and preserve existing metadata. Build stable IDs, category mapping, source links and duplicate detection with diagnostics for ambiguities.
- Normalize encoding and whitespace, remove scraping chrome/navigation, extract searchable body and heading context. Preserve important numbered instructions, tables, code, URLs and references to images. Do not delete crucial product words or invent steps.
- Treat Markdown/HTML as untrusted data: no execution/eval, no unsafe YAML object construction. Preserve provenance.
- Create a manifest of source files and input hashes. Verify actual counts and report skipped articles/images with reasons.

### 6.2 Chunking
- Implement a heading-aware chunker that keeps meaningful sections and procedural steps intact, includes article title/heading path as embedding context, and splits oversized sections using paragraphs/sentences as feasible. Handle long lists and tables without removing meaning.
- Use token-aware limits, not only character counts; distinguish chunk text from enriched embedding input. Reserve tokens for model-specific document prefixes/title/heading so no input is silently truncated.
- Initial comparable model benchmark: a common target around 180-200 tokens and overlap around 25-40 tokens using a fixed documented reference tokenizer; validate actual input length for EVERY candidate model tokenizer, including special tokens. If a candidate limit is tighter, adjust all candidate inputs uniformly or explicitly report unavoidable differences. Do not silently clip text.
- After model comparison, sweep several valid target/overlap settings (e.g. 128/16, 192/32, 224/40 tokens, and larger 384/64 only if the selected model's context allows). Avoid splitting tiny sections unnecessarily and merging unrelated articles.
- Store stable per-version chunk IDs and exact mapping to article/source evidence so retrieval is explainable. Report count, min/median/p95/max token lengths and truncation/exclusion counts per profile.

### 6.3 Image storage and metadata (required)
- Discover Markdown image syntax, HTML img tags where present, Obsidian ![[...]] embeds, relative paths and known public source URLs. Reuse existing downloaded images, fetch only missing authorized source assets with time/size limits and retries. Resolve relative paths securely within approved roots; reject traversal, external unapproved hosts, unbounded redirects and unsupported file types. Never fetch arbitrary URL input into a local network service.
- Store actual validated image files locally under a configurable root, e.g. storage/images/<hash-prefix>/<hash>.<verified-ext>. Preserve logical storage_key and original filename. Use file signature/MIME and decoded size limits; do not execute SVG/scripts. Use atomic temp-file writes and checksums; verify existing files before marking imported.
- Generate descriptions from existing alt text/caption, nearby heading and surrounding procedural text; distinguish this context-derived description from visual observation. Optional offline OCR can enrich if available and approved. If image content cannot be determined, mark uncertain/needs review rather than hallucinate visual details. Do not call external vision APIs by default.
- Keep metadata in PostgreSQL, including original URL, description, order, article/chunk linkage and portable local path.
- Provide a local HTTP image URL e.g. http://127.0.0.1:8000/images/<storage-key> when a local safe static-serving endpoint is configured. Also store relative storage path/key (e.g. images/ab/abcd.png). Do not claim a file:// or localhost URL works from Vercel or a colleague's computer. If no HTTP listener is implemented, report the local URL as unresolved/disabled rather than pretending it exists.
- Test existence, file/hash matches, resolution, accessibility and image placement. Store metadata per image occurrence as needed so repeated screenshots retain order across articles.
- Design StorageProvider interface (local implementation now) with resolve/read/write/url methods and logical storage keys. Later S3 migration should change provider/config and URL mapping, not article identifiers. No AWS setup or S3 uploads now. Images are not required to become image embeddings; text-only retrieval is the initial requirement. Optionally benchmark image-description text retrieval only as a separate configuration.

### 6.4 Update and synchronization
- Incremental ingestion based on source/checksum + model and chunk configuration. Unchanged files/chunks reuse existing embeddings, changed articles get recomputed and updated without duplication; only invalidate affected chunks and assets where possible.
- Use a transaction, staging/versioning and a successful publish pointer/active-state transition so partially failed runs do not replace valid published data. Retry bounded transient errors, checkpoint progress, report partial failures and maintain usable existing search. Re-running identical import should produce no duplicates or unnecessary embedding calls.
- Detect removed or renamed articles using manifest/stable IDs; default to reporting or soft-deactivating after confirmation, never delete unrelated rows or files. Retain provenance and old versions as appropriate.
- Support re-indexing the approved Markdown snapshot from merged PRs later; record source Git commit where available. Do not index unapproved content/PR drafts as production or automatically commit changes to GitHub.

## 7. Embedding implementations

Use sentence-transformers locally as the default engine. Create a typed pluggable interface with methods embed_documents(texts), embed_query(text), model/version metadata, dimension, tokenizer/input limits and optional device/batch configuration. Use inference mode, pinned checkpoints, deterministic settings where supported and validated float32 vectors. Reject invalid dimension, NaN/Inf, zero vector and unexpected truncation. Normalize if appropriate and consistent with model card, and use cosine distance for comparison.

Benchmark at least these three candidate models where hardware/network allow:
1. sentence-transformers/all-MiniLM-L6-v2 — expected 384 dimensions; fast baseline, check actual tokenizer limit.
2. BAAI/bge-small-en-v1.5 — expected 384 dimensions; English retrieval, check recommended query instruction/document encoding.
3. intfloat/e5-base-v2 — expected 768 dimensions; implement required query: and passage: prefixes for its documented retrieval convention.

Model references:
- https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2
- https://huggingface.co/BAAI/bge-small-en-v1.5
- https://huggingface.co/intfloat/e5-base-v2

Check current cards, pinned revisions, actual lengths/dimensions and license suitability. Use safe model loading (trust_remote_code=False unless explicitly authorized and audited); download only required approved weights. Log version/model size and cache location, not private data. Never substitute another model silently when download fails. Report skipped models and reason. Offer a smaller alternative for resource limits; optionally add a multilingual candidate if corpus/use-case language audit justifies it, and optional API/Ollama candidates only with approval. Compare models on actual measured data, not marketing claims. Do not describe a model as the winner until tested.

Store actual embeddings from every successfully evaluated profile in PostgreSQL/pgvector (not merely JSON or NumPy files), linked to exact chunks and profiles. Validate row counts/dimensions/hashes, integrity, and retrieval queries. Avoid persisting whole duplicate article content unnecessarily, while retaining benchmark reproducibility.

## 8. Semantic retrieval

Implement a callable search service and CLI:
- Accept actual natural-language query, top_k (bounded), profile, optional category/folder filters. Generate query vector with SAME embedding model and documented query convention as its stored document vectors.
- Use parameterized SQL with cosine distance (embedding <=> query vector), ORDER BY distance ASC and LIMIT; scope to one correct profile and active corpus revision. Return score as 1 - cosine distance when useful, not a calibrated probability or answer-confidence percentage. Keep consistent tie-breaking for evaluation, considering ANN index query constraints.
- Return rank, article_id/title/category/source URL, heading path, chunk ID, original evidence text, similarity/distance and linked local image metadata/URLs. Preserve exact article citation and avoid generated answers for evaluation.
- Support lexical baseline with PostgreSQL FTS and relevant filters; optionally evaluate hybrid retrieval using reciprocal rank fusion (RRF) with configurable parameters. Avoid combining raw cosine and lexical scales uncalibrated.
- Handle empty/invalid/long query, out-of-domain terms, unavailable model, DB disconnected, no results and malformed filters. Do not label every nearest match as relevant. An optional no-answer threshold must be tuned on development data only, evaluated on held-out answerable/unanswerable examples and reported honestly.
- If exposing HTTP endpoints, bind locally by default, restrict file paths and request sizes, implement necessary authentication before any remote deployment. Do not expose local PostgreSQL or assets via public tunnels.

## 9. Benchmarking and evaluation — core deliverable

### 9.1 Build a real retrieval test set
- Inspect the actual approved IntoAEC article corpus first. Build a versioned evaluation dataset of at least 80-120 answerable query cases if the corpus supports it, plus approximately 15-25 out-of-scope/unanswerable cases. For a small corpus, scale down honestly and state limitations. Include manual review-ready judgments for each case. Do not use invented article IDs or nonexistent article text.
- Stratify across actual modules (lead, estimate, proposal, procurement, billing/invoices, schedule, integrations, preferences, etc., ONLY if articles exist) and query types: exact product terms, paraphrases, natural sales/customer-support questions, vague wording, typo/abbreviation, multi-step/how-to, near-duplicate and cross-category hard negatives. Include multiple relevant articles when warranted.
- For each case use query_id, query, type/category, answerability, relevant stable article ID(s), supporting heading/evidence/span and graded relevance when meaningful (e.g. 0 none, 1 related, 2 directly relevant). Store references to actual source. Do not blindly label every paragraph of an article as relevant.
- Prevent leakage: freeze source snapshot, split development/test before tuning, group near-duplicate questions and source article families where feasible. Keep the test queries/qrels held out; do not choose chunking/model thresholds by repeatedly checking test outcomes. Since this is retrieval over known documentation, all approved article content remains indexed, including articles queried by held-out questions; the holdout concerns tuning/evaluation requests, not removal of needed documents.
- Synthetic queries can bootstrap the evaluation set but must be marked synthetic/provisional. Verify relevant article IDs/evidence against source, manually review a stratified subset (request human review where appropriate) and include independently authored realistic queries if available. Distinguish completeness of judgments from genuine relevance; report uncertain or unjudged items and false positives/negatives. Never claim human-reviewed labels that were not reviewed.
- For chunk-size comparison use stable article IDs and source evidence spans/headings rather than fixing one chunk ID per query (chunk IDs change). Compute article-level retrieval with deduplication before top-k and optionally evidence/chunk-level retrieval using source-span mapping. Define both clearly; avoid duplicate chunks from one article inflating article recall.
- Freeze exact query dataset, split checksum, corpus snapshot, model revision, token formatting, seeds and config manifests in versioned benchmark artifacts. Do not include sensitive queries in public GitHub.

### 9.2 Evaluation experiment matrix
Stage A: establish PostgreSQL lexical FTS baseline, then compare candidate embeddings with the same corpus, chunk text, common chunk limits, queries, filters, top-k and exact vector search. Model-specific required prefixes are permitted and documented. Exact vector search isolates model quality from ANN tradeoffs.
Stage B: use development set to choose top model(s) and tune chunk sizes/overlaps from Section 6. Run a small controlled sweep; document all tested variants, not only winners. Optional heading enrichment vs body-only and hybrid FTS+vector search as separate ablations.
Stage C: compare exact pgvector search with HNSW on selected profiles; if enough rows/data, optionally IVFFlat (with suitable training/build parameters) as an additional experiment. Verify actual EXPLAIN (ANALYZE, BUFFERS) plans and index usage, measure approximate-neighbor recall against exact top-k on same profile, and separately measure relevance recall. Small corpus may favor sequential scans; report this instead of forcing index use. Use real configurations and record HNSW build time, storage and search parameters. Compare warm and cold conditions sensibly.
Stage D: lock the chosen configuration based on dev results, run held-out test once and report observed performance with baseline/comparators under the locked protocol. If a future retune is necessary, version the experiment and preserve held-out integrity. No hidden cherry-picking. Do not assert superiority without evidence.

### 9.3 Metrics
For answerable queries, compute per-query and macro-averaged:
- HitRate@1,@3,@5,@10 (whether at least one relevant result appears).
- Recall@1,@3,@5,@10 (retrieved unique relevant results / total judged relevant results).
- Precision@k with documented denominator, typically k; report incomplete result sets.
- MRR@10 (reciprocal rank of first relevant result, zero if none within cutoff).
- nDCG@10 using graded relevance and ideal ranking when valid; report binary judgment if grading absent.
- Per-category and query-type metrics with sample counts; bootstrap confidence intervals if feasible. Explicitly report ties/uncertainty and missing judgments.
- Out-of-scope behavior separately; false-positive/abstention rates only if a threshold is actually implemented and tuned. Otherwise illustrate hard-negative retrieval and explicitly state nearest search alone cannot detect answerability.
- ANN recall@k versus exact nearest-neighbor set, not the same as ground-truth relevance recall.

Performance and resource use:
- Model loading latency, per-query embedding latency, DB query time, end-to-end latency (embedding + retrieval and required result processing), p50/p95 (p99 only if enough samples).
- Warm-up excluded; several timed repetitions with same workload/order or seeded randomization; use monotonic clock. Distinguish cold start and steady-state; do not claim true cold disk cache if not controlled.
- Batch ingestion throughput, total embedding generation time, batch size, errors/retries, actual corpus/chunk/vector counts.
- Measured process RAM (and GPU memory when available), model size, bytes/database table/index sizes measured from PostgreSQL, index build duration and raw payload sizes distinguished from actual storage.
- Actual CPU/GPU, OS, PostgreSQL/pgvector/Python/package versions, model checkpoints, network/cache state and hardware constraints.
- Verify queries really executed against the local pgvector DB. Do not estimate database latencies from Python arrays. Use exact search and consistent filters for model ranking. Capture per-query ranked outputs for error analysis.

### 9.4 Selection and deliverables
- Produce comparison table with status for unavailable models; don't use fabricated placeholder numbers. Rank primarily on held-out retrieval quality under the locked experiment (with dev-selected recommendation), then speed, memory and size. Define selection rule upfront on development data, e.g. highest nDCG@10 with acceptable Recall@5; if near-equivalent within uncertainty, prefer faster/smaller. If insufficient data or model unavailable, mark recommendation provisional. Do not claim one method always wins.
- Include 10-15 instructive failure cases (or all if fewer) with actual query, expected evidence, retrieved results, why result may be wrong and suggested improvements; also a few successful paraphrase examples.
- Export results/benchmark_summary.md (clear narrative and tables), results/benchmark_results.csv or JSON metrics, results/per_query_results.jsonl, config & dataset manifests, and evaluation dataset. Optionally generate simple charts (retrieval quality, p95 latency, storage; no meaningless combined score). All report figures must be from measured test runs; a failed or incomplete run is marked as such.
- Configure production search profile to selected model/chunk/search setting after verification, with a clear option to switch profiles and rerun incremental ingestion. Do not silently overwrite a previously approved profile. Provide SQL checks that demonstrate the active model's vectors are actually in PostgreSQL. Archive benchmark profiles safely or keep them isolated. Never delete user data to recover space without consent.

## 10. Automated testing and real end-to-end verification

Use pytest with unit tests, fixture-based integration tests, and real local DB integration when credentials/extension are available. Add marked pure tests that execute without a model or database, plus real DB/model tests that clearly report skips. Do not count mocks as proof of end-to-end integration.

Test:
- Parser/frontmatter, nested folders/Unicode/duplicates, Obsidian links/embeds, missing assets, invalid/traversal paths, malformed metadata, no empty chunks, deterministic IDs, token budgets, heading retention and source provenance.
- Image processing: checksum dedup, MIME/size validation, atomic write, local path confinement, correct URL resolution and ordering, unresolved URLs, description source/uncertainty. Validate file exists and retrieved image metadata refers to it.
- Embedding model interface: correct query/document prefixes, dimensions across real models, finite/nonzero vectors, batch consistency, rejection of wrong profiles/models and invalid input, max length handling.
- Database: extension version, migration repeatability, constraints, FK integrity, parameterization, insertion and nearest-neighbor sanity fixture, separate profile dimensions, active-version filtering, actual SQL FTS/vector search, stable counts, invalid vectors, error rollback. Use dedicated test schema/DB or isolated transactions; no destructive production tests.
- Ingestion idempotence: first run stores data; identical run creates zero duplicate articles/chunks/embeddings/images and does not re-embed unchanged chunks; modified fixture article updates only affected content and maintains correct version/active-state; failed run preserves valid previously indexed data; removal is handled safely.
- Retrieval: exact-title/semantic paraphrase, lexical baseline, category filters, duplicate chunks, missing query, invalid top_k, out-of-scope behavior, correct evidence/citation/images, timeout and DB unavailable responses.
- Evaluation metrics: hand-calculated ranked examples for recall, hit rate, MRR, precision, nDCG and ANN recall; zero-relevant handling, tie policy, duplicate article collapse, reproducibility and valid evidence mapping. Verify benchmark applies same corpus/query split and no model/profile mix.
- Security: no credential dumping, public exposure, SQL injection, unsafe YAML/HTML execution, traversal/symlinks, dangerous image types or arbitrary URL fetches. Keep generated data/test fixtures separated.

Run the unit suite and actual DB/model integration tests, perform a real ingestion of all approved articles, demonstrate several known queries with correct source evidence and screenshots, execute the real benchmark, then rerun ingestion to prove idempotence. Report tests passed/failed/skipped, exact commands and actual results, and fix introduced failures. If blocked by credentials, extension, unavailable weights or hardware, document the precise blocker, run feasible tests, do not fabricate a successful end-to-end result.

## 11. Suggested implementation layout (adapt to existing project)

    <project>/
      <existing-vault>/                  # approved source, leave unchanged
      kb/
        config.py
        content/                         # inventory, parser/chunker/link resolver
        storage/                         # local image provider + metadata
        embeddings/                      # common interface and model adapters
        db/                              # connection, repositories, safe queries
        ingestion/                       # orchestrator, checkpoints, version updates
        retrieval/                       # vector, lexical and optional hybrid
        evaluation/                      # qrels, metrics, runner, report generator
        cli.py
      migrations/
      storage/images/                    # local files, ignored if appropriate
      benchmarks/                         # versioned configs/datasets where approved
      results/
      tests/
      .env.example
      requirements.txt or pyproject.toml
      README.md

Do not impose this layout on an existing equivalent implementation. Avoid adding huge duplicated pipelines or building a frontend. Make CLI help discoverable. Suggested invocations, adapt to implementation and document actual exact syntax:
    python -m kb.cli inspect
    python -m kb.cli db-check
    python -m kb.cli migrate
    python -m kb.cli ingest --dry-run
    python -m kb.cli ingest --profile <profile-id>
    python -m kb.cli search --query "How do I convert a lead into a client?" --top-k 5
    python -m kb.cli benchmark --split dev
    python -m kb.cli benchmark --split test --locked-config <config>
    python -m pytest -q

## 12. Delivery and definition of done

Create documentation that a beginner on Windows can follow:
1. Prerequisites and exact commands for existing PostgreSQL/pgvector checks, venv and environment variables, migrations and test database isolation; never paste real passwords in docs.
2. Data inventory and ingestion results: actual articles, categories, chunk counts, image files/refs and metadata, missing/failed records, duplicate detection, active vector model/dimension/count; show PostgreSQL SQL verification (query article/chunk/vector/image counts, inspect vector_dims and profile metadata, sample semantic retrieval). Do not dump sensitive actual content or credentials.
3. Working ingestion and retrieval code, local file storage with verified image paths/URLs, portable metadata and S3-ready abstraction. Explain localhost and Vercel network boundary.
4. Real benchmark model/chunk/index comparison and winner (or provisional recommendation), with quality/performance/storage figures and reproducible commands.
5. Automated test suite and measured test results, idempotence and incremental-update proof, limitations/assumptions and next steps.
6. Brief how-to for Part 1 integration: approved Markdown after PR merge is authoritative, run incremental ingestion against new Git revision, expose read-only retrieval through an authenticated backend later; separate retrieval from future MCP and answer generation. Do not depend on cloud access to my laptop.
7. Final summary of all changed files and verified outputs, and exact steps I should take if any one-time extension or authorization setup remains.

Definition of done: Real IntoAEC Markdown files are normalized and chunked, actual valid embeddings are generated and persist in my local PostgreSQL pgvector database, actual screenshot files exist in local storage with relational metadata/descriptions/URLs, search returns real article evidence and linked images, at least three candidate models and a lexical baseline are benchmarked if accessible, accurate benchmark reports and tests demonstrate behavior, and subsequent ingestion can safely handle approved article edits without duplicate or stale data.

Start now. Inspect and use the already installed PostgreSQL and real vault. Perform implementation and run the benchmark and tests instead of just describing them. If something essential cannot be done, tell me exactly what is missing and proceed with independent tasks.
