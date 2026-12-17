# Claude Code implementation prompt — IntoAEC Help Articles and Git-backed Article Management

## 1. Role and objective

Act as a senior full-stack Next.js engineer and product designer working directly inside the existing IntoAEC Admin Portal repository. Deliver a complete, maintainable, secure feature, not a standalone prototype. Make the smallest reasonable changes to existing code.

Repository: https://github.com/pravin157/Project_IA
Freshdesk source/reference: https://intoaecorg.freshdesk.com/en/support/solutions

I have already scraped the help articles into Markdown files in an Obsidian vault. I will clone the repository, create/check out a feature branch, and copy the vault into that working directory before running this prompt. Do not repeat scraping or create fake articles. Use the real vault files. The vault is the content source; Freshdesk is a reference for information architecture and article fidelity, not a runtime dependency.

Build two connected dashboard sections:
1. **Help Articles** — a searchable, read-only documentation experience for authenticated sales staff and other authorized portal users.
2. **Manage Articles** — a restricted content-management workspace where authorized editors can modify Markdown articles, preview the result, review a diff, and click one button to create a GitHub branch, commit the intended content changes and open a pull request for review.

The published documentation must reflect only the approved content in the deployed branch. Proposed changes must never overwrite published files, merge themselves, or directly push to the production branch.

Do not implement embeddings, semantic retrieval, pgvector, MCP, chatbot features, Freshdesk write-back, or AWS S3 integration as part of this assignment. Preserve stable identifiers and structured metadata for a later ingestion pipeline, and leave a clear storage abstraction for images.

## 2. Repository-specific context — verified on main

The repository currently uses:
- Next.js 16.2.12 (App Router), React 19.2.4, strict TypeScript, Tailwind CSS 4.
- Lucide React icons; Inter CSS font; white/light-slate dashboard with blue accent #1976D2.
- PostgreSQL and server-side cookie/JWT authentication using jose.
- src/app/dashboard/layout.tsx: shared dashboard shell and collapsible menuItems navigation; existing Sales, Customer Success, Marketing and Founder modules.
- src/app/globals.css: theme and scrollbar styles. Do not apply global Markdown styles that affect other modules.
- src/app/dashboard/sales/page.tsx and src/modules/sales/pages/SalesDashboardPage.tsx: existing thin route / module implementation pattern.
- src/components/layout/Navbar.tsx: existing toolbar patterns (customer-success-specific; do not mechanically reuse if incompatible).
- src/backend/auth/tokens.ts: getSessionUser(), verifies the access_token cookie and exposes sub, role and email.
- src/app/api/auth/me/route.ts: current authenticated user endpoint.
- src/middleware.ts: protects /dashboard/* and /api/admin/* with JWT verification. Explicit server-side authorization is still necessary.
- src/backend/database/pool.ts: existing PostgreSQL pool; use only if genuinely needed.
- src/app/api/auth/signup/route.ts: registration creates role 'user'. Never automatically give those users editor permission. Existing token types mention 'admin' and 'user'; verify actual role policy before relying on it.
- Existing npm scripts: dev, build, start, lint.
- AGENTS.md requires consulting the relevant installed Next.js 16 guides in node_modules/next/dist/docs/ before writing code. Read AGENTS.md, CLAUDE.md, FOLDER_STRUCTURE.md, package.json and other relevant documentation before implementing.

These observations are from the inspected main branch. Reconfirm against the local checkout; it is authoritative if it differs. Do not migrate Next versions, restructure the repository, rewrite auth, or alter unrelated modules.

## 3. Phase 0 — inspect before implementing

1. Run git status, git branch --show-current, git remote -v, inspect the intended base branch and repository conventions. Do not switch branches, discard changes, alter remotes, push, merge, or commit the implementation without my explicit permission.
2. Check package manager and lockfile. Install using the existing manager if needed, without replacing or upgrading unrelated dependencies.
3. Locate the copied vault. Inventory actual Markdown notes, nesting, YAML frontmatter, Freshdesk IDs and URLs, relative links, Obsidian wikilinks/embeds, image assets, filename characters, duplicate titles, orphan files, hidden configuration, non-article notes, videos/iframes and missing resources.
4. Determine how actual categories and folders map to article files. Freshdesk has groups including IntoAEC Help, General and What's New in IntoAEC, with folders such as Get started, Lead, Proposal, Estimate, Procurement, Money matters, and Integrations. Do not hard-code these lists or flatten the hierarchy.
5. Audit whether the vault contains public-help content only. This repository is public at the time of inspection. Do not commit or publish private notes, customer/account data, credentials, internal screenshots, .obsidian workspace files, local machine configuration, caches, tokens or .env files. If content ownership/publication approval or screenshot safety is uncertain, stop and flag the affected files. Do not assume copying a vault makes all its contents safe to publish.
6. Identify the approved article directory and stable IDs. Suggest content/help-articles/ for approved content (or retain an equivalent existing vault path). Use an import/normalization script or manifest if necessary; preserve original files and do not delete/rewrite my vault wholesale. No arbitrary filesystem reads.
7. Run baseline TypeScript, lint and build checks if environment permits; record pre-existing errors separately. Inspect the existing dashboard visually at desktop/mobile sizes if possible.
8. Provide a short plan with findings, actual vault structure, routes, auth decisions, storage approach, packages, and how writes will work. Continue implementing safe local changes. Ask only for truly blocking decisions (e.g., which users can edit, which repository/branch is approved for writes, or sensitive content).

## 4. Feature A — Help Articles reader

### Dashboard integration
- Add one collapsible "Knowledge Base" module with BookOpen/appropriate existing Lucide icons and two entries: "Help Articles" and "Manage Articles".
- Proposed paths: /dashboard/help-articles and /dashboard/help-articles/manage; article detail at /dashboard/help-articles/[articleId] and editor at /dashboard/help-articles/manage/[articleId]. Adapt if local routing conventions require it.
- Integrate with menuItems, mobile sidebar closure, expanded menu state and route-aware active highlighting. For nested routes, ensure only the correct submenu is selected (manage prefix must take precedence over reader prefix). Use aria-current, accessible controls, and existing auth/logout conventions.
- Read-only pages accessible to approved authenticated portal users. Management links visible only to authorized editors; direct URL access and API requests must also be protected.

### Design language
The new section must look native to the current IntoAEC dashboard:
- Reuse the dashboard shell, existing Inter typography, white surfaces, slate-50 page backgrounds, slate-200 borders, slate-600/800/900 text, #1976D2 accent and existing rounded-lg/xl buttons, cards, focus rings and shadows.
- Match current spacing, page header, table, sidebar and mobile interactions. Do not create a second global sidebar or a separate application shell.
- Use clear white article-reading surfaces with a comfortable reading width, restrained typography and screenshots at appropriate sizes. No decorative gradients, unnecessary badges, neon colors, filler copy, oversized headings or unrelated visual redesign.
- Responsive across desktop, tablet, and phone, including long content and sidebar scrolling. Use keyboard navigation, meaningful focus states, accessible labels, contrast and reduced-motion compatibility.
- Include polished loading, empty, not-found and error states, with meaningful retry actions where applicable.

### Content index
- Show page heading, concise navigation and a prominent search input.
- Preserve the real category → folder → article hierarchy from the vault and expose counts derived from actual data. Support expandable category/folder navigation or equivalent cards, breadcrumbs, and filtered article lists.
- Search article titles, tags, headings and body text with sensible exact/title prioritization, case/whitespace normalization and highlighted snippets. Optional lightweight prebuilt index if needed; no vector database.
- Include result count and a clear reset/empty state; avoid rendering hundreds of full article bodies in the initial browser bundle. Support deep linking, URL query state where helpful and browser back/forward navigation.
- Use unique stable article IDs (Freshdesk ID if available, otherwise deterministic path/manifest ID with collision detection). Handle duplicate titles, spaces, Unicode, nested folders and reserved slugs safely. Never infer a filesystem path directly from untrusted URL input.

### Article detail
- Render real article contents with title, breadcrumbs, headings, numbered and bulleted lists, bold/italic, links, blockquotes, tables, code, dividers and images. Preserve sequence and meaning; do not reduce articles to summaries or lose screenshot positions.
- Inspect the vault and support the syntax it actually contains (CommonMark/GFM, frontmatter, Obsidian wikilinks and image embeds as applicable). Use a maintained Markdown library, e.g. react-markdown + remark-gfm, and only necessary dependencies. Disable unsafe raw HTML or sanitize it with a strict allowlist. Block script tags, event handlers and unsafe URL protocols; never evaluate MDX or arbitrary code. Handle safe video references as links or strictly allowlisted embeds if required.
- Convert internal article links to portal routes when resolvable; preserve original Freshdesk source URLs as metadata and offer "View original" when available.
- Add on-page heading navigation for long articles and optional previous/next article navigation within the same folder. Provide meaningful alt text, overflow-safe tables/code, lazy-loaded images and click-to-enlarge screenshots where appropriate.
- Preserve frontmatter fields without showing YAML in the rendered article. Only display verified update dates; never invent one.
- Provide copy link and an "Edit article" shortcut to authorized editors, if it fits existing design.

## 5. Markdown content architecture and image storage

- Treat the approved Markdown files tracked in Git as the source of truth. Implement a typed server-only content repository, for example src/backend/help-articles/content-repository.ts. Keep parsing, link resolution, manifest and GitHub integration separate from UI.
- Normalize metadata into types such as ArticleSummary, HelpArticle, ArticleCategory, ArticleAsset, and ArticleRevision. Suggested fields: id, title, category/folder path, repoPath, sourceUrl, tags, sourceUpdatedAt, markdown, contentHash, and image refs. Preserve existing Freshdesk IDs and frontmatter.
- Build/index the public-approved article corpus deterministically from the checkout; support a reproducible build step, or server-side reads with explicit Vercel output tracing. Prefer a generated server-only manifest/index over assuming arbitrary runtime filesystem access. Ensure all required Markdown and approved images are included in build artifacts, without leaking unapproved notes. Do not create multiple competing editable sources.
- In local development, run the same pipeline using the copied vault. On deployment, read the approved content snapshot from the deployed commit. Do not write to deployed files or assume a mutable checkout.
- Resolve relative Markdown image paths against their owning article and approved asset roots, including Obsidian embeds if present. Sanitize and check for traversal, symlinks, escaped paths, duplicates, missing assets and case-sensitive Linux deployment differences.
- The lead's separate backend image requirement is local file storage now and S3 later. For this portal, only approved public-safe screenshots may be packaged as static assets in the deployment (e.g., a generated public/help-assets/ directory), if the lead approves; otherwise display authorized, reachable original Freshdesk image URLs or use an authenticated asset endpoint. Never assume localhost, C:\\ paths or file:// URLs work for users of a Vercel deployment. Do not expose private data through public assets. Use an asset resolver with stable relative storage keys so later S3 migration does not require rewriting articles.
- Report broken/missing links or inaccessible images explicitly; do not replace them with unrelated placeholder screenshots or silently drop them. Keep source URL, description/alt and file reference when available. Do not run AI image descriptions or embeddings here.
- Changes made through the UI must update the same canonical Markdown format. Preserve unedited metadata, encoding, line endings, filename and article ID as far as possible.

## 6. Feature B — Manage Articles

Build an editor workspace that a nontechnical sales/support/content employee can use, while protecting write privileges.

### Article management list
- Table or list with title, category/folder, genuine last modified date if available, and publication/proposal status when verified. Search and hierarchical filtering.
- Each article has View and Edit actions, consistent with current dashboard buttons. Provide a clear empty state when no content is available.
- Management MVP is editing existing articles. Avoid permanent deletion, moving or renaming files, bulk editing or creating new categories unless separately approved. If convenient, propose add-article support as future work rather than weakening safeguards.

### Editor
- Load the latest authorized GitHub base revision of the article (including blob/commit SHA) rather than silently editing a stale deployment snapshot. Compare to the published revision when needed and label differences.
- Split-view Markdown editor and live rendered preview using the exact same rendering/asset-link component as the reader. Mobile users can switch Edit/Preview/Diff tabs. The preview must not send unsaved data to a public site.
- Provide practical formatting controls for heading, bold, italic, lists, links and images using accessible buttons, plus keyboard shortcuts when helpful. If using a Markdown editor library, ensure compatibility with Next 16, React 19 and Tailwind 4; do not add a large dependency unnecessarily.
- Preserve YAML frontmatter/required metadata. If title/tags are editable, validate them and prevent ID/source-path mutation. Keep the full original Markdown snapshot.
- Provide live unsaved/dirty state, reset/discard with confirmation, navigation-away warning, and optional per-user local draft recovery with safe clearing. Do not promise persistent remote drafts unless implemented.
- Show an accurate before/after diff (added/removed lines) and a required meaningful change summary or automatically suggested editable summary BEFORE enabling submission. No-op edits must not create branches, commits or PRs.
- Label actions clearly: Save draft (local only, if implemented), Preview, Review changes, and **Submit changes / Create pull request**. Never label a pending PR as published.
- While submitting, show progress, disable duplicate clicks and report failure/partial success honestly. After success, show exact PR URL/number, branch, commit SHA, and review status. Allow opening GitHub PR in a new tab. If status tracking is included, fetch real status securely; no fake indicators.
- A merge and successful production deployment are required before changes become published. State this in the editor success message. Keep editing possible without exposing GitHub credentials.
- New image upload is out of MVP unless approved. Existing image references should be editable, but unresolved local paths are validation errors or clearly flagged warnings. If image uploads are later authorized, use bounded MIME/type/size validation, safe names, and an atomic multi-file commit; never write to Vercel's filesystem.

## 7. One-click GitHub commit and PR workflow (core requirement)

Do not run git, gh CLI, shell commands, fs.writeFile on deployed runtime storage, or attempt to persist local repository modifications inside Vercel functions. Use server-only GitHub API calls.

Use a GitHub App installed only on the approved target repository, with minimum Contents: read/write and Pull requests: read/write permissions and necessary metadata access; short-lived installation tokens are preferred. For authorized local development only, a fine-grained repository-scoped personal access token with equivalent minimal permissions may be supported as a fallback. Do not request broad scopes or use my personal credentials without consent. The owner must grant actual write access; the inspected connector only had read access.

Reference:
- https://docs.github.com/en/rest/guides/using-the-rest-api-to-interact-with-your-git-database
- https://docs.github.com/en/rest/repos/contents
- https://docs.github.com/en/rest/pulls/pulls
- https://vercel.com/docs/deployments

### Backend configuration
Keep variables server-only, never prefixed NEXT_PUBLIC_. Proposed configuration (adapt to repo conventions):
- HELP_ARTICLES_GITHUB_OWNER=pravin157
- HELP_ARTICLES_GITHUB_REPO=Project_IA
- HELP_ARTICLES_BASE_BRANCH=main (confirm before production)
- HELP_ARTICLES_CONTENT_ROOT=content/help-articles (set to actual approved root)
- HELP_ARTICLES_WRITES_ENABLED=false by default.
- GITHUB_APP_ID, GITHUB_APP_INSTALLATION_ID, GITHUB_APP_PRIVATE_KEY for GitHub App authentication.
- GITHUB_CONTENT_TOKEN only if explicitly approved as local/dev fallback.
- Optional feature-specific editor allowlist if lead approves; default deny editing. No automatic promotion, no arbitrary roles from browser input.

Use .env.example with placeholders only and document how to configure Vercel secrets safely. Never commit private keys, PATs, tokens, real credentials, or include them in logs, API responses or client bundles. Separate preview/test/production settings; keep preview writes disabled unless an isolated test repository/base is explicitly approved. The first feature branch may contain the vault before main does, so do not create article PRs against production before the initial feature merge.

### Request/response contract
Define authenticated, typed routes under src/app/api/admin/help-articles/ (or compatible protected route location):
- GET metadata/index if needed; GET article revision for editor (returns stable ID, editable Markdown, expected blob SHA and base commit SHA).
- POST proposals accepting only articleId, editedMarkdown, expectedBlobSha, expectedBaseCommitSha, changeSummary, and a validated request/idempotency key. Derive repository path, owner, base ref, permissions and actor from trusted server config/session, not request body. Never accept arbitrary target repo/ref/path.
- Optional GET proposal status by known authorized PR identifier, not arbitrary external URL.
- Return structured success/validation/error data; 401 for anonymous, 403 for forbidden, 404 for unknown article, 409 for stale/conflicting revision, 422 for invalid content, appropriate upstream/rate-limit handling.

### Submission algorithm
1. Authenticate with getSessionUser() and enforce editor authorization on server for every write. If roles are mutable, verify current role/allowlist against trusted stored user state as appropriate. Middleware alone is not authorization.
2. Enforce same-origin/CSRF protection for cookie-authenticated mutation routes, request size limits, rate limits appropriate for multi-instance deployment, schema validation and log redaction. Validate the entire path stays within the configured article root and matches a known approved Markdown ID. Reject symlinks, traversal, control characters, absolute paths, unexpected file extensions, .git/.github/config/source files, arbitrary ref/owner/repo, and dangerous Markdown.
3. Fetch the latest configured base branch head and verify expected revision/content blob. If edited article changed upstream, return conflict with fresh revision and preserve the user's draft for manual review. If base moved but article is unchanged, safely use current base after checking expected article SHA and explain the policy. Never blindly overwrite newer edits.
4. Reject no-op edits and validate required metadata, size, syntax/links as applicable.
5. Generate a safe server-side unique branch name, e.g. docs/help-articles/<article-id>-<request-id>. Base it on the resolved base commit. Use GitHub REST create ref and Contents API (PUT existing Markdown file on new branch with expected file SHA) or Git Data API for an atomic commit if multiple files are authorized. Only change intended content. Use an informative commit message.
6. Open a PR from the proposed branch into the configured approved base, with a clear title, article ID/path, change summary, originating portal actor, original revision and review instructions. Sanitize the description; avoid sensitive data. Do not auto-merge, request broad permissions, force-push, or bypass branch protection.
7. Return genuine PR URL, PR number, branch and commit SHA. Track partial failures: if branch/commit succeeded but PR creation failed, allow a safe retry that checks for existing branch and PR rather than creating duplicate proposals. Generate/reuse stable request IDs, reconcile retries with trusted GitHub state or a durable idempotency record using existing approved persistence; not just in-memory server state. Different content with the same request ID must be rejected.
8. Show pending review. Maintain an audit trail using PR metadata and sanitized server-side events (actor, article, timestamps, branches and result); no tokens or full private draft payloads. Never claim a PR exists until GitHub confirms it.

### Deployment behavior
- For approved production integration, main (or the actual configured Vercel production branch) contains published files. Vercel's Git integration can build a deployment after merge. Confirm settings and deployment checks with maintainer; do not assume a deployment succeeded solely because a PR merged.
- For preview/development, use local fixtures/mocked GitHub transport and real portal UI; a live test writes only when I explicitly provide an authorized test repository/branch and credentials. No unauthorized test PRs.
- When GitHub config is absent or writes are disabled, keep reader working; show clear disabled action/configuration error in management, not fake success.

## 8. Suggested structure (adapt to actual checkout)

Keep route handlers thin, use @/ alias, use server-only modules for secrets and filesystem/GitHub access, and follow existing module boundaries.

    content/help-articles/                    # actual approved vault/Markdown root
    scripts/                                  # optional deterministic import/index validation
    src/app/dashboard/help-articles/
      page.tsx
      [articleId]/page.tsx
      manage/page.tsx
      manage/[articleId]/page.tsx
    src/app/api/admin/help-articles/
      articles/[articleId]/route.ts           # optional authenticated editor revision
      proposals/route.ts
    src/modules/help-articles/
      components/                            # category browser, search, Markdown renderer, editor, diff
      pages/
      index.ts
    src/backend/help-articles/
      content-repository.ts
      content-validation.ts
      asset-resolver.ts
      github-client.ts
      proposal-service.ts
      authorization.ts
    src/types/help-articles.ts
    tests/help-articles/
    docs/help-articles.md

Do not create empty files or force this structure if the actual repository has a better established convention. Introduce minimal scoped dependencies with clear reasons, update the lockfile with the existing package manager. Keep client and server dependency separation strict.

## 9. Testing and acceptance criteria

Implement focused automated tests with compatible project tooling and mocked GitHub transport. Add safe fixture articles under a test-only directory. Run them and report actual results.

Content/reader:
- Inventory yields expected imported article/category/folder counts, with excluded or malformed files reported; count matches approved source, not a guessed number.
- Render real representative long/short articles, nested folders, duplicate titles, Unicode filenames, lists, tables, code, external and internal links, images and supported Obsidian syntax.
- Validate screenshot order, readability and image paths. Missing assets reported; no traversal, unsafe links or raw script execution.
- Search finds exact titles, body words and relevant category results; no-results state, category filter, clear search, deep links, navigation/back and reload work.
- Reader works without GitHub write credentials, without running scraper or Ollama, and in production build without accessing local laptop paths.
- Verify desktop/mobile and keyboard access, no horizontal page overflow; compare against current dashboard styling.

Editor and Git workflow:
- Authorized editor loads original, changes text, sees live preview and correct diff, and can discard; unsaved change warning works.
- Anonymous access to reader/editor endpoints is rejected; ordinary user cannot access or call mutation endpoints; spoofed client role/path and cross-origin POST are rejected; expired sessions handled according to existing auth.
- Valid change produces exactly the intended Markdown file change on a new branch based on the correct ref, a commit and a PR into configured base. Mock all APIs and assert arguments. Repository main remains unchanged.
- No-op edits, oversized payloads, invalid frontmatter, invalid paths, unknown IDs and dangerous content rejected. Concurrent article update yields 409 and retained draft. Test retries, double-clicks, upstream timeout, rate limit, permission denied and partial failure after commit but before PR. No duplicate PR or misleading success.
- Pending changes are not visible as production-published content. Approved merge plus successful deployment reflects new Markdown and screenshots in reader.
- No secrets in browser bundle, logs, responses, git diff or repository tracked files. Preview write disabled by default.

Regression and quality:
- Existing Sales, Customer Success, Marketing, Founder, login/logout and sidebar behavior remains intact. Do not change existing payment/CRM functionality.
- Run npm run lint, npx tsc --noEmit, npm run build and added automated tests using actual package manager / Windows equivalents as needed. Record before/after and fix introduced issues. If blocked by font download, unavailable DB credentials or other environment limits, document exactly what was blocked instead of claiming pass.
- Inspect actual rendered reader, article, manager and editor flows using browser/Playwright when feasible, including mobile. Fix genuine visual defects.
- Run git diff --check, git status, inspect actual changed file list and ensure no unrelated files/private vault metadata/credentials have been included.

## 10. Deliverables and handoff

Complete the feature locally on my checked-out branch. Do not push or open the implementation PR without my explicit authorization. The UI's future article-PR feature is distinct from submitting this code change.

Provide:
1. Working reader and restricted editor integrated into the existing dashboard.
2. Deterministic content import/indexing and shared Markdown rendering; actual approved corpus included or clear instructions for approved data location.
3. Server-only authorized GitHub integration with test coverage, write-disabled mode and deployment configuration.
4. A short docs/help-articles.md covering setup on Windows/macOS, vault path, asset rules, role assignment, GitHub App setup/permissions, env vars without real values, local dev, testing using mocks, Vercel deployment, production publishing, recovery from conflicts/failed PRs, future S3/embedding integration points, and how to rollback an article via a reviewed Git revert.
5. A concise implementation summary: changed files, actual imported counts, screenshots/validation notes, tests run and results, known limitations, remaining approvals/environment setup, and recommended implementation PR title/body. Show exact commands I should run only after reviewing the diff and confirming access.

Definition of done: A sales employee can open and search real IntoAEC help articles inside the existing dashboard, including their actual images and formatting. An authorized editor can modify an article, see the preview and diff, and submit a single legitimate Git-backed content proposal with one click; a maintainer retains control of publication. All changes respect the existing repo architecture, Vercel deployment model, content ownership, security and review requirements.

Start by inspecting the real checkout and vault. Do not stop at describing a plan; implement and verify the feature unless an essential decision blocks safe progress.
