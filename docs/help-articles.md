# Help Articles and Manage Articles

Two sections of the IntoAEC Admin Portal dashboard:

- **Help Articles** (`/dashboard/help-articles`): a read-only, searchable reader for every signed-in portal user.
- **Manage Articles** (`/dashboard/help-articles/manage`): an editor for every signed-in portal user. Users change one article at a time. Submitting opens a GitHub pull request. **Nothing is published until a maintainer reviews and merges that PR and the production deployment succeeds.**

The portal never merges, never pushes to the base branch, and never runs `git` or the shell at runtime. All GitHub calls go to the REST API from server code only.

---

## 1. How it fits together

```
content/help-articles/**.md   (committed Markdown, deployed with the app)
        │
        ├─ src/backend/help-articles/content-repository.ts   reads + indexes (server-only, cached)
        ├─ src/backend/help-articles/search.ts               in-memory search
        └─ src/modules/help-articles/                        pages + shared Markdown renderer
                                                             
Editor submit ──► POST /api/admin/help-articles/proposals
                    same-origin check → session → rate limit → validation
                    └─ proposal-service.ts → GitHub REST: branch → commit (one file) → pull request
```

| Area | Location |
| --- | --- |
| Routes (thin) | `src/app/dashboard/help-articles/**`, `src/app/api/admin/help-articles/**` |
| Pages and components | `src/modules/help-articles/` |
| Server logic (`server-only`) | `src/backend/help-articles/` |
| Shared parsing, links, diff | `src/shared/help-articles/` |
| Browser API client | `src/api/help-articles/helpArticlesApi.ts` |
| Types | `src/types/help-articles.ts` |
| Import script | `scripts/import-help-articles.mjs` |
| Tests | `tests/help-articles/` (GitHub is always mocked) |

Any signed-in user can also add an article from a PDF (including scans), DOCX, CSV or Excel file at `/dashboard/help-articles/upload`. That goes through the local Python service, not GitHub: see [Uploading an article](knowledge-base.md#uploading-an-article). The three questions under the search bar (`FaqSection.tsx`) are a fixed list; each links to one article.

The article ID is the Freshdesk `article_id` from frontmatter (`manual_…` for uploaded articles). URLs look like `/dashboard/help-articles/1060000154481`, and they stay the same when a title or folder changes.

---

## 2. Local setup

Requirements: Node 20+, npm, and a clone of this repository.

### Windows (PowerShell)

```powershell
npm ci
Copy-Item .env.example .env.local   # then edit .env.local
npm run dev
```

### macOS / Linux

```bash
npm ci
cp .env.example .env.local          # then edit .env.local
npm run dev
```

Sign in, then open **Knowledge Base → Help Articles**. **Manage Articles** is available to every signed-in user.

In development the corpus reloads from disk a few seconds after a file changes. In production it is read once per server instance.

---

## 3. Importing articles from the Obsidian vault

The vault is **not** committed: `/vault/` and `.obsidian/` are in `.gitignore`. Only the imported Markdown under `content/help-articles/` is committed.

```bash
# Dry run: shows what would change
node scripts/import-help-articles.mjs --check

# Import (defaults shown)
npm run help-articles:import -- --source "vault/Help Articles" --dest content/help-articles
```

What the importer does:

- Copies **only** `.md` files. Hidden files, `.obsidian`, symlinks and other file types are skipped.
- Normalises line endings to LF and strips a BOM. `.gitattributes` keeps them LF on Windows checkouts.
- Requires `article_id` in frontmatter and rejects duplicate IDs.
- Reports files in the destination that are no longer in the vault, but **never deletes** them; remove those deliberately in a reviewed PR.
- Never modifies the vault.

Snapshot at implementation time: 384 articles, 3 top-level groups, 70 folders, 1,988 screenshots (2,133 after the Freshdesk fidelity pass below).

> **Re-importing overwrites the fidelity fixes.** On 2026-12-16 `content/help-articles/` was compared with the live Freshdesk pages and repaired: 145 screenshots that the scraper dropped (they sat inside Freshdesk heading blocks) were put back in their original positions, 146 Freshdesk tip/note/warning boxes were converted to callout syntax, 37 YouTube embeds were moved from the trailing "Media references" lists to where they appear in Freshdesk, and 291 empty headings were removed. The vault was not changed. If you import from the vault again, these fixes are lost. Treat `content/help-articles/` as the source of truth from now on.


Expected structure: `<group>/<folder>/<Title>-<article_id>.md`, with frontmatter `article_id`, `title`, `category`, `parent_category` and `source_url`. The folder display name comes from the frontmatter `category`. For example, folder `Invite Users-Vendors` shows as "Invite Users/Vendors".

---

## 4. Images, callouts and videos

### Callouts (Freshdesk tip, note and warning boxes)

Use GitHub/Obsidian alert syntax. It shows as a coloured box in the portal, on GitHub and in Obsidian. The editor's **Tip box** toolbar button inserts it.

```md
> [!TIP]
> **Tip:** Double-check the client before you start.

> [!NOTE]
> **Note:** Shown with a grey background.

> [!WARNING]
> **Important:** Deleting a workflow can't be undone.
```

Supported markers: `TIP` (yellow), `NOTE` (grey), `WARNING` and `CAUTION` (red), `IMPORTANT` (violet). Matching is case-insensitive. Other markers and plain `>` quotes render as normal blockquotes.

### Videos

To embed a YouTube, Vimeo or Loom video, put its link **on a line of its own**. The editor's **Embed video** toolbar button inserts a placeholder.

```md
**Watch the tutorial video:**

https://www.youtube.com/watch?v=GkOMIAY-THQ
```

`[label](url)` and `<url>` work too, as long as nothing else is in that paragraph. A video link inside a sentence stays a normal link. The player URL is rebuilt from the video ID only. YouTube plays through `youtube-nocookie.com`, the iframe is lazy-loaded and sandboxed, and the article Markdown never contains raw `<iframe>` HTML, which validation still rejects.

### Images

- Existing screenshots are hosted on the Freshdesk CDN (`s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/...`). The renderer allows only HTTPS images from that CDN path, `*.freshdesk.com` and `*.freshdeskusercontent.com`. Images from other hosts are shown as a "blocked image" notice.
- Local images (`png`, `jpg`, `gif`, `webp`, `avif`; SVG is not allowed) can sit next to articles inside `content/help-articles/`. They are served through `/api/admin/help-articles/assets/...` to signed-in users only, and only if the file existed when the corpus was indexed. Path traversal is refused.
- Missing local images and blocked hosts show a notice in the reader and are **rejected** when an editor submits.
- 58 screenshots in the source are wrapped in inline-code backticks (a scraper artifact). The renderer shows them as images, and the article shows a small content warning. Remove the backticks in an edit to clear the warning.
- If the Freshdesk CDN ever goes away, the images break. See §12 for the S3 extension point.

---

## 5. Who can edit

Every signed-in portal user can edit articles and sync from Freshdesk, whatever their role. No environment variable is needed.

- Signed-out visitors are sent to the login page, and the APIs return `401`.
- Login and sign-up accept only `@intoaec.ai` addresses. Sign-up does **not** send a confirmation email, so it does not prove that the person owns the address.
- An edit only opens a pull request, so a maintainer still reviews it before it is published. A Freshdesk sync has no review step: it updates the Markdown files on the server that runs it.
- The rule is in `toActor` in `src/backend/help-articles/authorization.ts`.

---

## 6. GitHub App setup (production)

1. GitHub → Settings → Developer settings → **GitHub Apps → New GitHub App** (under the organisation that owns the repo).
   - Webhook: off.
   - Repository permissions: **Contents: Read and write**, **Pull requests: Read and write**, **Metadata: Read-only**. Nothing else.
2. Generate a **private key** (`.pem`) and note the **App ID**.
3. **Install** the app on **only this repository**. Note the **installation ID** from the installation URL.
4. Protect the base branch (`main`): require PR review and do not let the app bypass protection.
5. Set the env vars below in Vercel. The token the portal requests is scoped to this one repository and these permissions, and it is cached in memory until 5 minutes before it expires.

**Development fallback:** `GITHUB_CONTENT_TOKEN`, a fine-grained PAT limited to this repository with Contents and Pull requests read/write. It is ignored whenever `NODE_ENV=production`, so it cannot be used on Vercel, previews included.

---

## 7. Environment variables

All of them are server-only. **Never** add a `NEXT_PUBLIC_` prefix. A test fails if any help-articles code reads `env.NEXT_PUBLIC_*`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `HELP_ARTICLES_CONTENT_ROOT` | `content/help-articles` | Repo-relative content folder |
| `HELP_ARTICLES_WRITES_ENABLED` | `true` | Any value other than `true` turns submissions off. They also need the GitHub settings below |
| `HELP_ARTICLES_GITHUB_OWNER` | — | Repo owner |
| `HELP_ARTICLES_GITHUB_REPO` | — | Repo name |
| `HELP_ARTICLES_BASE_BRANCH` | `main` | Branch the PRs target |
| `GITHUB_APP_ID` | — | GitHub App ID |
| `GITHUB_APP_INSTALLATION_ID` | — | Installation ID |
| `GITHUB_APP_PRIVATE_KEY` | — | PEM key; `\n` escapes are accepted |
| `GITHUB_CONTENT_TOKEN` | — | Dev-only PAT (ignored in production) |

If writes are disabled or the configuration is incomplete, editors can still edit, preview and diff. The submit button is disabled and a banner explains why. Configuration errors are never sent to the browser with secret values in them.

---

## 8. Editing workflow

1. **Manage Articles** → search or filter → **Edit**.
2. The editor loads the latest version from the base branch on GitHub. If GitHub is not configured, it falls back to the deployed snapshot and says so.
3. Split view: Markdown on the left, a live preview on the right (on mobile they are tabs). The preview uses the same renderer as the reader.
4. Frontmatter is shown read-only and cannot be changed through the editor.
5. **Review changes** shows a line diff. A change summary of 10–500 characters is required.
6. Drafts autosave to this browser's `localStorage`, per user and per article, and a restore banner offers them on the next visit. Leaving with unsaved changes asks for confirmation.
7. **Submit changes / Create pull request** creates:
   - branch `docs/help-articles/<article_id>-<request uuid>` from the base branch head,
   - one commit that changes **only** that article file,
   - a PR against the base branch. Its body has the summary, the portal user ID (no email), a review checklist and a "not published until merged" note.
8. The success panel shows the PR number, branch and commit, and can refresh the PR status. **Manage Articles** shows "In review #N" for open help-article PRs.

Server-side validation on submit: 200 KB limit, no control characters, frontmatter unchanged, body not empty, no `<script>`/`<iframe>`/event-handler HTML, no `javascript:`/`data:` links, no blocked or missing images, and the content must actually differ. Raw HTML is never rendered.

---

## 9. Failure handling and recovery

| Situation | What happens | What to do |
| --- | --- | --- |
| Someone else changed the article first | `409 CONFLICT`; the editor loads the latest version and keeps your text | Review the diff against the new base, merge by hand, submit again |
| Same submit sent twice (double-click, retry) | Idempotent: the same request ID reuses the same branch/PR | Nothing |
| Branch + commit created, PR creation failed | `502 PARTIAL_FAILURE` showing the branch and commit; retryable | Press **Retry submission**; it reuses the branch and only opens the PR |
| App not installed or missing permissions | `502 UPSTREAM_PERMISSION` | Maintainer checks the installation and permissions (§6) |
| GitHub rate limit or outage | `503` (`UPSTREAM_RATE_LIMITED` / `UPSTREAM_ERROR`) with a retry hint | Wait and press **Retry submission** |
| Too many portal submissions | `429 RATE_LIMITED` (10 per user per 10 minutes, per server instance) | Wait |
| Abandoned branch | Branch stays on GitHub | A maintainer deletes `docs/help-articles/...` branches that have no PR or a closed PR |

Every submission step is audit-logged to the server log (Vercel function logs) with an allowlisted set of fields: event, portal user ID and email, article ID, request ID, branch, commit/PR number and failure reason. Tokens, keys and article content are never logged, and the email never goes to GitHub.

---

## 10. Testing

```bash
npm test               # vitest: parsing, search, rendering, validation, routes, GitHub flow
npx tsc --noEmit
npm run lint
npm run build
```

GitHub is replaced by an in-memory fake (`tests/help-articles/support/fake-github.ts`). The tests never call the real API, and **no test PRs are opened**. Fixtures under `tests/help-articles/fixtures/` cover duplicate titles and IDs, Unicode file names, missing frontmatter, bad YAML, nested folders, unsafe HTML, missing and foreign images and traversal attempts. `content.test.ts` also checks the real corpus counts. Update it when articles are added.

---

## 11. Deployment (Vercel)

- `next.config.ts` includes `content/help-articles/**` in the output tracing for the help-article routes, so the Markdown ships with the serverless functions.
- **Production:** set the GitHub App variables, and owner/repo/base branch. Submissions start working as soon as these are set, so turn on branch protection first.
- **Preview:** set `HELP_ARTICLES_WRITES_ENABLED=false` to keep previews read-only.
- Store the private key as an encrypted Vercel environment variable. Never commit it, and never put it in a `NEXT_PUBLIC_` variable.

### How a change goes live

Editor submits → PR opened → maintainer reviews the diff and preview → merge to `main` → Vercel production deploy → the new content is served. The portal never writes to its own deployed files.

### Rollback

Revert the merge commit in a **reviewed** PR (`git revert <merge-sha>` on a branch, then open a PR). Merging the revert redeploys the previous content. Do not force-push to `main`.

---

## 12. Extension points (not implemented)

These were deliberately left out of scope:

- **Image storage on S3:** replace `resolveImageSource` / `isAllowedRemoteImage` in `src/shared/help-articles/` and add an upload API. Today editors can only reference existing image URLs.
- **Semantic search / embeddings:** `searchDocuments` in `src/backend/help-articles/search.ts` is the single entry point to swap or augment.
- Freshdesk write-back, MCP and chatbot features are out of scope.

---

## 13. Known limitations

- Search is a keyword search (AND of terms, accent-insensitive) over an in-memory index. It has no typo tolerance and no semantic ranking.
- The rate limiter is in memory and per server instance, so on Vercel the effective limit is higher than 10 per 10 minutes.
- The article files have no last-modified date, so none is shown. "Published" means "present in this deployment".
- If two editors submit the same article within a moment of each other, both PRs may open from the same base. GitHub's merge conflict check and the reviewer catch it; the second PR then needs a rebase or a manual fix.
- The PR body identifies the editor by portal user ID only. Map it to a person in the portal's user table if needed.
- Editing is one file per PR. Creating, renaming, moving or deleting articles, and editing frontmatter, must be done in a normal developer PR.
- Images that are already in the content depend on the Freshdesk CDN staying available.
