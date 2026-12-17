# IntoAEC knowledge base — handoff for the next agent

_Last updated: 2026-12-16. Written for an AI coding agent taking over with no prior context._

Read this whole file before touching anything. Section 4 lists exactly what to do next.

---

## 0. Ground rules (from the user and the original spec)

These rules apply to everything you do:

- **Do not change branches, commit or push without the user's explicit permission.** Current branch:
  `feature/help-articles`. Nothing from this work has been committed.
- Do not delete user data. Preserve unrelated work: `src/app/api/auth/me/route.ts`,
  `src/app/dashboard/layout.tsx`, `src/middleware.ts`, `package.json`, `next.config.ts` and others already
  had changes before this work started. Leave them alone.
- **Secrets:**
  - Never print or paste the values in `.env.kb` or `.env.local`: the DB passwords, `KB_SERVICE_TOKEN` and `JWT_SECRET`.
  - Both files are gitignored by the `.env*` rule.
  - If the user must set a secret, tell them to put it in `.env.kb` themselves.
- **Database:** do not touch the existing `intoaec_rag` database or any sales/customer tables. The app uses
  the non-superuser role `intoaec_kb_app`. Use parameterized SQL only.
- **Public repository.** Never commit any of these:
  - credentials;
  - `storage/` (images, sync archive);
  - `results/per_query*`;
  - `results/logs/*.log` and `*.out`;
  - `.venv/`;
  - model weights or DB dumps;
  - `.playwright-mcp/` (browser snapshots of the dashboard; see task 4.6).
- **No paid APIs or external AI services.** The only external calls are:
  - the public Freshdesk portal (`https://intoaecorg.freshdesk.com`);
  - its image CDN (`s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/...`).
- Never claim results you did not measure. The evaluation labels were written by Claude and are **not
  human-reviewed**. Say so whenever you quote scores.
- `AGENTS.md`: this repo uses **Next.js 16.2** (breaking changes). Read `node_modules/next/dist/docs/`
  before writing Next code. Route handlers take `ctx: { params: Promise<...> }`. `middleware.ts` is
  deprecated in favour of `proxy.ts`, but the existing file still works; leave it.

## 1. Environment and how to run things

- **Machine:** Windows 11, no GPU. Use **Git Bash** paths. Prefix Python with `PYTHONIOENCODING=utf-8` when
  printing non-ASCII, and `HF_HUB_OFFLINE=1` (models are already cached).
- **Python:** `.venv` (Python 3.12.4, created with `--system-site-packages`). Run with
  `.venv/Scripts/python -m kb.cli <command>`.
- **PostgreSQL 17.12:**
  - Service `postgresql-x64-17`, port 5432, pgvector 0.8.6.
  - Databases: `intoaec_kb` (real) and `intoaec_kb_test` (tests only).
  - `psql` is not on PATH: use `"C:\Program Files\PostgreSQL\17\bin\psql.exe"`.
- **Website:** Next.js dev server on `http://localhost:3000`, started by the user (`npm run dev`).
  - Demo login bypass is enabled in `.env.local` (`DEMO_AUTH_BYPASS`). The demo user is on
    `HELP_ARTICLES_EDITOR_EMAILS`, so it sees the editor-only Sync panel.
  - Help articles page: `/dashboard/help-articles`.
- **KB service:** must be running for smart search and sync.
  - Start: `HF_HUB_OFFLINE=1 .venv/Scripts/python -m kb.cli serve-api` (port 8765, loopback only).
  - It takes about 10 s to load the model. It must be restarted after any Python code change.
  - Health check (expects 401 without the token): `curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8765/health`.
  - Authenticated calls need header `X-KB-Token: <KB_SERVICE_TOKEN>`. Read the token with
    `grep '^KB_SERVICE_TOKEN=' .env.kb | cut -d= -f2-` and never echo it.
- **Tests:**
  - Python: `HF_HUB_OFFLINE=1 .venv/Scripts/python -m pytest -q -p no:cacheprovider`. Config is `pytest.ini`;
    tests are in `tests/knowledge_base/`. DB tests use `intoaec_kb_test` only.
  - Website: `npx vitest run` (tests in `tests/help-articles/`), `npx tsc --noEmit -p .`, and
    `npx eslint <paths>`.

## 2. Part 2 (done): embeddings, pgvector and benchmark

These items are finished and verified. Details are in `results/benchmark_summary.md`,
`results/analysis_notes.md` and `docs/knowledge-base.md`.

- **Pipeline:** Markdown in `content/help-articles/` (384 articles, the source of truth) goes through
  `kb/content` (parse, normalize, heading-aware chunks) into PostgreSQL, with embeddings in
  `chunk_embeddings` (pgvector). Screenshots are stored in `storage/images/ab/<sha256>.<ext>` and their
  metadata is in the `image_assets`, `article_image_refs` and `chunk_image_refs` tables.
- **Active profile:** `minilm.1110a243.hc-v1-t192-o32`.
  - Model: all-MiniLM-L6-v2, 384-d vectors.
  - Chunks: 192 tokens with 32 overlap, 2,285 chunks.
  - Index: HNSW (m16, efc64), queried with `ef_search = 40`.
  - Locked in `benchmarks/locked_config.json`.
- **Test-split result** (78 answerable queries, run once):

  | System | nDCG@10 | Hit@1 | p95 |
  |---|---|---|---|
  | Locked (MiniLM + HNSW ef40) | 0.952 | 0.923 | 47 ms |
  | e5-base | 0.967 | — | — |
  | bge-small | 0.951 | — | — |
  | Lexical FTS | 0.754 | — | — |

  e5's lead is not significant (CI [−0.014, +0.044]).
- Other profiles (bge-small, e5-base, several chunk sizes) are also stored, for the benchmarks only.
- Post-benchmark fix in `kb/retrieval/search.py`: the exact-search query now scores before joining, which
  made it 5× faster with identical results.
- **Do not re-run Stage D.** The test split was used once by design.

## 3. Part 3 (this session): "Sync now" from Freshdesk and smart search on the website

The user asked for two things:

1. A **Sync now** button that pulls new and changed help articles from the Freshdesk website automatically.
2. The **semantic search** on the website instead of only on the command line.

### 3.1 Architecture

```
Browser ─► Next.js (auth, editor check, CSRF check) ─► loopback Python service kb/service.py (token)
                                                        ├─ POST /search  → pgvector HNSW search (warm MiniLM)
                                                        ├─ GET  /images/ab/<sha>.<ext>  → stored screenshots
                                                        └─ POST/GET /sync → background job:
                                                             kb/sync/freshdesk.py crawl → write Markdown
                                                             → kb ingest (active profile only) → index updated
```

### 3.2 New files (all written in this session)

**Python**

- `kb/sync/__init__.py`, `kb/sync/freshdesk.py`: the Freshdesk sync.
  - **Crawl:** `/en/support/solutions` → category pages → folder pages (paged as `/page/N`) → article pages.
    - Public pages only, no API key.
    - 3 worker threads with 0.3 s delay per request.
    - Retries 429/5xx and honours `Retry-After`.
    - Refuses off-host redirects; 5 MB page cap.
  - **Convert:** `div.fw-content--single-article` → Markdown with markdownify (ATX headings), using the
    `html.parser` parser. This reproduces the original export:
    - coloured note boxes become Obsidian callouts: grey border → `[!NOTE]`, `warning` class → `[!WARNING]`,
      otherwise `[!TIP]`;
    - images inside headings are moved above the heading;
    - YouTube iframes become `https://www.youtube.com/watch?v=ID[&list=...]` on their own line;
    - empty headings are dropped;
    - file names are `<group>/<folder>/<title cut to 70 chars>-<id>.md`, and frontmatter is
      `yaml.safe_dump(sort_keys=True)`.
  - **Change detection:** whitespace-only differences are ignored (`normalized()`).
  - **Writes and archiving:**
    - Writes are atomic.
    - **Before any overwrite, the old file is copied to `storage/sync-archive/<timestamp>/replaced/...`.**
    - Articles that are gone from Freshdesk are **moved** to `.../removed/...`, never deleted.
    - Removal only happens when the crawl was complete (every folder's advertised count matched and there
      were no fetch errors) and at most max(3, 10%) of articles are affected.
  - **Fidelity measured against the live portal:** 350/385 articles unchanged, 1 new
    (`Manage Project Documents and Drawings`, id 1060000156348) and 34 updated. Most of the 34 are real
    Freshdesk edits (new videos, links, images); a few are small converter differences.
- `kb/service.py`: loopback HTTP service.
  - Token auth uses `hmac.compare_digest`. No logging of queries or paths.
  - One warm model and one DB connection behind a lock.
  - Sync runs as a background thread; at most one at a time (409 if one is already running).
  - The last result is saved to `storage/sync/last_sync.json`.
  - After a sync with changes it runs `ingest()` for the **active profile only**, with
    `deactivate_missing` when articles were archived.
  - `clean_snippet()` removes `[image]`, URLs and Markdown markers from result snippets.
  - Refuses a token shorter than 24 characters and any non-loopback bind.
- `kb/config.py`: new settings `service_token` (repr hidden), `service_port` (8765), `freshdesk_portal`
  and `sync_archive_root` (env vars `KB_SERVICE_TOKEN`, `KB_SERVICE_PORT`, `KB_FRESHDESK_PORTAL`,
  `KB_SYNC_ARCHIVE_ROOT`).
- `kb/cli.py`: new commands.
  - `sync-freshdesk [--dry-run]`
  - `serve-api [--port]`
  - `service-token`: creates `KB_SERVICE_TOKEN` in `.env.kb` and copies it plus
    `KB_SERVICE_URL=http://127.0.0.1:8765` into `.env.local`. **Already done; both files contain the token.**
- `tests/knowledge_base/test_sync_and_service.py`: 27 tests (converter, crawl, plan/apply, archive safety,
  service auth and validation, snippet cleaning). All pass.

**Website (TypeScript)**

- `src/backend/help-articles/kb-service.ts`: server-only client.
  - `KB_SERVICE_URL` must be loopback `http://`, and the token must be at least 24 characters.
  - Functions: `kbSearch`, `kbSyncStatus`, `kbStartSync`, `kbImage`, `KB_IMAGE_KEY_RE`.
- `src/backend/help-articles/semantic-search.ts`: joins service hits with the site corpus. It drops
  unknown IDs, handles folder and group scope, and builds image URLs that go through the proxy.
- `src/app/api/admin/help-articles/kb-images/[...key]/route.ts`: authenticated image proxy. The key is
  validated before it reaches the service.
- `src/app/api/admin/help-articles/sync/route.ts`: GET status and POST start.
  - Editors only; POST requires a same-origin request (CSRF check).
  - Calls `invalidateHelpCorpus()` once per finished non-dry-run sync.
- `src/modules/help-articles/components/SemanticResultList.tsx`: result rows showing the best-match
  badge, section name, snippet and up to 3 screenshot thumbnails.
- `src/modules/help-articles/components/SyncNowButton.tsx`: the "Freshdesk sync" panel.
  - **Check for updates** runs a dry run, then shows "N changes available"; the button becomes
    **Sync now (N)**.
  - Shows progress, a result summary and an expandable list of changed articles.
  - Calls `router.refresh()` after a sync that changed articles.
- `tests/help-articles/kb-routes.test.ts`: 8 tests (config, sync route auth/CSRF/409/503, image proxy).
  All pass.

### 3.3 Existing files modified in this session

- `src/backend/help-articles/content-repository.ts`: added `invalidateHelpCorpus()`.
- `src/modules/help-articles/pages/HelpArticlesIndexPage.tsx`:
  - smart search runs first;
  - `?mode=keyword` forces the old keyword search;
  - automatic fallback to keyword search with an amber notice if the service is down;
  - the Sync panel shows for editors;
  - new search placeholder text.
- `src/api/help-articles/helpArticlesApi.ts`: added `fetchSyncState()` and `startSync()`. The latter
  treats 409 as "already running" and returns the state.
- `src/types/help-articles.ts`: added `KbSearchHit`, `KbSearchResponse`, `SemanticResult`,
  `KbSyncSummary` and `KbSyncState`.
- `kb/retrieval/search.py` (Part 2 latency fix), `kb/config.py`, `kb/cli.py`, `.gitignore` (raw logs).
- Installed into `.venv`: `markdownify` 1.2.0. `beautifulsoup4` 4.12.2 and `lxml` 5.3.2 come from system
  site-packages. **These are not yet in `requirements-kb.txt`** (task 4.5).

### 3.4 Verified so far

- `pytest`: last full run **126 passed**. After that, 1 snippet test was added; the sync/service file
  passes 27/27. `vitest`: **105 existing + 8 new pass**. `tsc --noEmit`: clean. `eslint` on all touched
  paths: clean.
- In the browser, at `/dashboard/help-articles?q=how do I turn a prospect into a customer`:
  - smart search returns *How to Convert a Lead into a Client?* first, with screenshot thumbnails
    (about 75 ms in the service);
  - keyword search could not find it, because the query shares no words with the article.
- **Check for updates**, clicked in the browser, ran the real crawl of 385 articles and showed
  "35 changes available (1 new, 34 updated)".

### 3.5 State at handoff (IMPORTANT)

- **Sync now was clicked in the browser, and a real sync was running when the session ended**
  (it was at "Downloaded 250/385 articles").
  - The service was started from the previous agent's shell. It has probably stopped with that session.
  - If it stopped before the "writing" phase, nothing was written.
  - If it stopped during indexing, the content files were written but the search index may be partly
    updated.
- **Before doing anything else, check whether the sync finished:**
  1. `cat storage/sync/last_sync.json`. A finished real sync has `"dryRun": false`, `counts`, and
     `index.status` `"succeeded"`. If the file still shows the earlier dry run (`"dryRun": true`), the
     real sync did not finish.
  2. `ls storage/sync-archive/`. A timestamp folder means files were written; the previous versions are
     inside it.
  3. `ls "content/help-articles/IntoAEC Help/Document/"`. If the sync wrote files, it contains
     `Manage Project Documents and Drawings-1060000156348.md`.

## 4. What to do next, in order

1. **Finish or redo the sync.**
   - Start the service: `HF_HUB_OFFLINE=1 .venv/Scripts/python -m kb.cli serve-api` (in the background).
   - Either click **Sync now** on `/dashboard/help-articles`, or run
     `.venv/Scripts/python -m kb.cli sync-freshdesk` without the service. It is safe to re-run: it is
     idempotent, and a partly finished run just completes.
   - Then run `.venv/Scripts/python -m kb.cli verify`. Expect 385 articles, all published chunks for the
     active profile having vectors, and all image refs `stored`.
   - Spot-check a search for the new article: `search -q "manage project documents and drawings" --ann --ef-search 40`.
2. **Run the website corpus test after the sync:** `npx vitest run tests/help-articles/content.test.ts`.
   - It checks that every image resolves to an allowed source and every internal link resolves.
   - New Freshdesk content may break it. For example, article 1060000155703 now links
     "Indent Approval Flow" to `#`.
   - If it fails, report exactly which articles fail. Either:
     - relax the converter to turn dead `#` links into plain text (preferred: in `html_to_markdown`,
       unwrap `<a href="#">`, then re-sync); or
     - ask the user.
3. **Run all suites again:** pytest (expect 127), vitest, tsc and eslint. Fix anything that fails.
4. **The benchmark dataset vs. the new content.**
   - `benchmarks/eval_v1` evidence spans were built against the old corpus, and the benchmark results
     stay valid for that corpus (manifest hashes are recorded).
   - Do **not** rebuild or re-run benchmarks without asking the user.
   - Run `kb.cli build-eval --verify` only to report how many evidence spans no longer match.
     Check `kb/cli.py` for the exact flag.
   - Non-active profiles (bge, e5, other chunk sizes) are not updated by sync. That is intended.
5. **Housekeeping, not done yet:**
   - Add to `requirements-kb.txt`: `markdownify==1.2.0`, `beautifulsoup4==4.12.2`, `lxml==5.3.2`.
   - Add placeholders (no real values) to `.env.example`, KB section: `KB_SERVICE_TOKEN=<run: python -m kb.cli service-token>`,
     `KB_SERVICE_URL=http://127.0.0.1:8765`, `KB_SERVICE_PORT=8765`,
     `KB_FRESHDESK_PORTAL=https://intoaecorg.freshdesk.com`, `KB_SYNC_ARCHIVE_ROOT=storage/sync-archive`.
6. **Delete the `.playwright-mcp/` folder** at the repo root, and add `/.playwright-mcp/` to `.gitignore`.
   - It holds browser screenshots and accessibility snapshots of the dashboard, created by the browser
     test tool.
   - It must never be committed.
   - It was created by the agent, not the user, so deleting it is fine.
7. **Docs.** Add a section "Sync from Freshdesk and smart search on the website" to `docs/knowledge-base.md`
   and a short pointer in `README.md`. Cover:
   - the 3 processes to run: PostgreSQL service, `kb.cli serve-api`, `npm run dev`;
   - that `service-token` is run once;
   - who can sync (emails in `HELP_ARTICLES_EDITOR_EMAILS`);
   - what sync does, and where backups go (`storage/sync-archive/`);
   - the safety limits (incomplete crawl → no removals; more than 10% missing → refused);
   - `?mode=keyword`;
   - the limitations in section 5.
8. **Then stop and report to the user** with a plain-language summary. Ask before any commit.

## 5. Known limitations (tell the user; do not try to fix without asking)

- **Production/Vercel:** the sync writes Markdown to the local `content/` folder, and the search needs
  the Python service and PostgreSQL. This works on a local or self-hosted server. On Vercel the filesystem
  is read-only and there is no Python service. A hosted version would need the sync to open a GitHub pull
  request (the existing proposal flow in `src/backend/help-articles/proposal-service.ts` is the model)
  and the service to run somewhere reachable over a private network.
- `invalidateHelpCorpus()` only affects the Next.js process that served the sync status call. That is
  fine for one dev server. In development the corpus also reloads every 3 s anyway.
- A sync takes about 2 to 3 minutes: roughly 470 page requests at a polite rate, plus re-indexing. There
  is no automatic schedule; "Check for updates" is manual. A scheduled check (Windows Task Scheduler
  running `kb.cli sync-freshdesk --dry-run`) is possible future work.
- **Change detection compares content.** Freshdesk's "Modified on" date is parsed (`RemoteArticle.modified`)
  but not used. Every sync downloads all article pages.
- A few "updated" articles are small converter differences rather than real edits, such as the order of
  a video link and bold text, or `---` vs. an image. Previous versions can be compared in
  `storage/sync-archive/<timestamp>/replaced/`.
- Search covers the active profile only. Out-of-scope questions still return their closest matches,
  because there is no "no answer" threshold (see `results/analysis_notes.md`).
