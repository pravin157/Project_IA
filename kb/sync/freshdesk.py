"""Sync the public IntoAEC Freshdesk knowledge base into ``content/help-articles``.

Crawl   /en/support/solutions -> category pages -> folder pages (/page/N) -> article pages.
Convert ``div.fw-content--single-article`` to Markdown with markdownify (ATX headings), with the same
        post-processing as the original export: coloured note/warning boxes become Obsidian callouts
        (``> [!TIP]`` / ``> [!NOTE]`` / ``> [!WARNING]``) and empty headings are dropped.
Write   only files whose bytes change, atomically. Articles that disappeared from the portal are
        MOVED to an archive folder (never deleted), and only when the crawl was complete.

Articles uploaded in the portal (``source: manual_upload``) are not on Freshdesk. The sync never updates,
moves or archives them, and they do not count towards the missing-article safety limit.

Only public portal pages are read (no API key, no login). Requests are limited to the configured
portal host over HTTPS, use a small thread pool, retry 429/5xx and never follow off-host redirects.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
import yaml
from bs4 import BeautifulSoup, NavigableString, Tag
from markdownify import markdownify

log = logging.getLogger(__name__)

DEFAULT_PORTAL = "https://intoaecorg.freshdesk.com"
SOLUTIONS_PATH = "/en/support/solutions"
USER_AGENT = "intoaec-kb-sync/1.0"
MAX_PAGE_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 30
RETRIES = 5
WORKERS = 3
# If more than this share of local articles would be archived, refuse: a broken crawl must never
# empty the knowledge base.
MAX_ARCHIVE_FRACTION = 0.10
# Python's built-in parser keeps invalid nesting (e.g. <p> inside <h2>) as written, like the original export.
PARSER = "html.parser"

_CATEGORY_HREF = re.compile(r"^/en/support/solutions/(\d+)$")
_FOLDER_HREF = re.compile(r"^/en/support/solutions/folders/(\d+)(?:/page/(\d+))?$")
_ARTICLE_HREF = re.compile(r"^/en/support/solutions/articles/(\d+)(-[^/?#]*)?$")
_COUNT_SUFFIX = re.compile(r"\s*\((\d+)\)\s*$")
_MODIFIED = re.compile(r"Modified on\s+(.+?)\s+by\b", re.S)
_ID_RE = re.compile(r"^\d{6,20}$")
# Manually uploaded articles: the id prefix can never match a (numeric) Freshdesk id.
MANUAL_ID_PREFIX = "manual_"
MANUAL_SOURCE = "manual_upload"
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_EMPTY_HEADING = re.compile(r"^#{1,6}[ \t]*$", re.M)


class SyncError(Exception):
    """A sync problem whose message is safe to show to users (no local paths, no secrets)."""


def validate_portal(url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname or not parts.hostname.endswith(".freshdesk.com"):
        raise SyncError("KB_FRESHDESK_PORTAL must be an https://<name>.freshdesk.com URL")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise SyncError("KB_FRESHDESK_PORTAL must be the portal root URL only")
    return f"https://{parts.hostname}"


# --------------------------------------------------------------------------------------------- HTTP
class PortalClient:
    def __init__(self, portal: str = DEFAULT_PORTAL, session: requests.Session | None = None, delay_s: float = 0.3):
        self.portal = validate_portal(portal)
        self.host = urlsplit(self.portal).hostname
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html"})
        self.delay_s = delay_s
        self.requests = 0
        self._lock = threading.Lock()

    def url(self, path: str) -> str:
        return urljoin(self.portal, path)

    def get(self, path: str) -> str:
        url = self.url(path)
        if urlsplit(url).hostname != self.host:
            raise SyncError("refusing to fetch a page outside the Freshdesk portal")
        last = "unknown error"
        wait = 0.0
        for attempt in range(RETRIES + 1):
            if attempt:
                time.sleep(wait or min(2 ** attempt, 10))
                wait = 0.0
            try:
                with self._lock:
                    self.requests += 1
                r = self.session.get(url, timeout=TIMEOUT_S, allow_redirects=False, stream=True)
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("Location", "")
                    target = urljoin(url, loc)
                    if urlsplit(target).hostname != self.host:
                        raise SyncError("the portal redirected outside its own host")
                    url = target
                    last = f"redirect {r.status_code}"
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}"
                    ra = r.headers.get("Retry-After", "")
                    wait = min(float(ra), 60.0) if ra.isdigit() else (15.0 if r.status_code == 429 else 0.0)
                    continue
                if r.status_code != 200:
                    raise SyncError(f"HTTP {r.status_code} for {urlsplit(url).path}")
                body = r.raw.read(MAX_PAGE_BYTES + 1, decode_content=True)
                if len(body) > MAX_PAGE_BYTES:
                    raise SyncError(f"page too large: {urlsplit(url).path}")
                if self.delay_s:
                    time.sleep(self.delay_s)
                return body.decode(r.encoding or "utf-8", errors="replace")
            except requests.RequestException as exc:
                last = type(exc).__name__
        raise SyncError(f"could not fetch {urlsplit(url).path}: {last}")


# ------------------------------------------------------------------------------------------ parsing
@dataclass
class RemoteFolder:
    folder_id: str
    name: str
    group: str
    expected_count: int | None = None


@dataclass
class RemoteArticle:
    article_id: str
    title: str
    category: str
    parent_category: str
    source_url: str
    modified: str | None
    body_markdown: str

    def frontmatter(self) -> dict:
        return {"article_id": self.article_id, "category": self.category, "parent_category": self.parent_category,
                "source_url": self.source_url, "title": self.title}


def _strip_count(text: str) -> tuple[str, int | None]:
    text = " ".join(text.split())
    m = _COUNT_SUFFIX.search(text)
    return (text[: m.start()].strip(), int(m.group(1))) if m else (text, None)


def parse_index(html: str) -> list[tuple[str, str]]:
    """[(category_id, category_name)] from the knowledge-base home page."""
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.select("h2 a[href]"):
        m = _CATEGORY_HREF.match(a["href"].split("?")[0])
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            out.append((m.group(1), _strip_count(a.get_text())[0]))
    return out


def parse_category(html: str, group: str) -> list[RemoteFolder]:
    soup = BeautifulSoup(html, "lxml")
    out, seen = [], set()
    for a in soup.select("h3.fw-folder-title a[href], .fw-folder-title a[href]"):
        m = _FOLDER_HREF.match(a["href"].split("?")[0])
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            name, count = _strip_count(a.get_text())
            out.append(RemoteFolder(m.group(1), name, group, count))
    return out


def parse_folder_page(html: str) -> tuple[list[tuple[str, str]], str | None]:
    """([(article_id, href)], next_page_path) from one folder listing page."""
    soup = BeautifulSoup(html, "lxml")
    main = soup.select_one("main") or soup
    arts, seen = [], set()
    for a in main.select("a[href]"):
        href = a["href"].split("?")[0].split("#")[0]
        m = _ARTICLE_HREF.match(href)
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            arts.append((m.group(1), href))
    nxt = None
    for a in soup.select(".pagination a.page-link[href]"):
        if a.get_text(strip=True).lower().startswith("next"):
            href = a["href"].split("?")[0]
            if _FOLDER_HREF.match(href):
                nxt = href
    return arts, nxt


def _callout_kind(div: Tag) -> str:
    classes = {c.lower() for c in div.get("class", [])}
    style = (div.get("style") or "").replace(" ", "").lower()
    if "warning" in classes or "danger" in classes or "border-left:4pxsolidrgb(229,115,115)" in style:
        return "WARNING"
    if "border-left:4pxsolidrgb(154,163,173)" in style:
        return "NOTE"
    return "TIP"


def _is_callout(div: Tag) -> bool:
    classes = {c.lower() for c in div.get("class", [])}
    return bool(classes & {"note", "warning", "tip", "info", "danger"})


def video_url(src: str) -> str | None:
    """Embedded player URL -> watch URL, as the original export wrote it (``v`` + well-formed ``list``)."""
    parts = urlsplit(src.strip())
    if parts.scheme not in ("http", "https", "") or not parts.netloc:
        return None
    host = parts.hostname or ""
    if host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        m = re.match(r"^/embed/([A-Za-z0-9_-]{6,20})", parts.path)
        if m:
            q = parse_qs(parts.query)
            url = f"https://www.youtube.com/watch?v={m.group(1)}"
            if q.get("list"):
                url += f"&list={q['list'][0]}"
            return url
    return f"https://{parts.netloc}{parts.path}" if parts.scheme in ("https", "") else None


def html_to_markdown(body: Tag) -> str:
    """Article body element -> Markdown matching the original export."""
    body = BeautifulSoup(str(body), PARSER).select_one("div") or body
    for t in body.find_all(["script", "style", "noscript"]):
        t.decompose()
    # Images inside headings: markdownify would keep only their alt text. The original export put
    # them in their own paragraph just before the heading.
    for h in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        for img in h.find_all("img"):
            p = BeautifulSoup("<p></p>", PARSER).p
            h.insert_before(p)
            p.append(img.extract())
    # Embedded videos -> their watch URL on its own line, in place.
    blocks: dict[str, str] = {}
    for i, frame in enumerate(body.find_all("iframe")):
        url = video_url(frame.get("src") or "")
        token = f"KBVIDEO{i:04d}X"
        if url:
            blocks[token] = f"\n\n{url}\n\n"
            link = frame.find_parent("a")
            target = link if link is not None and not link.get_text(strip=True) else frame
            target.replace_with(NavigableString(token))
        else:
            frame.decompose()
    for link in body.find_all("a", href="#"):
        link.unwrap()
    callouts: dict[str, str] = {}
    for i, div in enumerate([d for d in body.find_all("div") if _is_callout(d)]):
        if div.find_parent(lambda t: isinstance(t, Tag) and t.name == "div" and _is_callout(t)):
            continue
        inner = markdownify(div.decode_contents(), heading_style="ATX").strip()
        lines = [f"> {ln}" if ln.strip() else ">" for ln in inner.splitlines()]
        token = f"KBCALLOUT{i:04d}X"
        callouts[token] = f"> [!{_callout_kind(div)}]\n" + "\n".join(lines)
        p = BeautifulSoup(f"<p>{token}</p>", PARSER).p
        div.replace_with(p)
    md = markdownify(str(body), heading_style="ATX")
    for token, block in callouts.items():
        md = md.replace(token, block)
    for token, block in blocks.items():
        md = re.sub(rf"[ \t]*{token}[ \t]*", lambda _m, b=block: b, md)
    md = _EMPTY_HEADING.sub("", md)
    md = re.sub(r"[ \t]+\n(?=\n)", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def parse_article(html: str, article_id: str, href: str, folder: RemoteFolder, portal: str) -> RemoteArticle:
    soup = BeautifulSoup(html, PARSER)
    h1 = soup.select_one("h1.fw-page-title")
    body = soup.select_one("div.fw-content--single-article")
    if h1 is None or body is None:
        raise SyncError(f"article {article_id}: page layout not recognised")
    title = " ".join(h1.get_text().split())
    meta = h1.find_next("p")
    mod = _MODIFIED.search(meta.get_text(" ")) if meta else None
    text = html_to_markdown(body)
    md = f"# {title}\n\n{text}" if text else f"# {title}"
    return RemoteArticle(article_id=article_id, title=title, category=folder.name, parent_category=folder.group,
                         source_url=urljoin(portal, href), modified=" ".join(mod.group(1).split()) if mod else None,
                         body_markdown=md)


# ---------------------------------------------------------------------------------------- rendering
TITLE_NAME_MAX = 70  # the original export cut the title part of file names at 70 characters


def safe_name(text: str, max_len: int = 150) -> str:
    name = _BAD_NAME_CHARS.sub("-", " ".join(text.split()))[:max_len].strip().rstrip(". ")
    return name or "untitled"


def render_file(a: RemoteArticle) -> str:
    fm = yaml.safe_dump(a.frontmatter(), sort_keys=True, allow_unicode=True)
    return f"---\n{fm}---\n\n{a.body_markdown}"


def relative_path_for(a: RemoteArticle) -> Path:
    return Path(safe_name(a.parent_category)) / safe_name(a.category) / f"{safe_name(a.title, TITLE_NAME_MAX)}-{a.article_id}.md"


# ------------------------------------------------------------------------------------------ planning
@dataclass
class LocalArticle:
    article_id: str
    rel_path: Path
    raw: str
    manual: bool = False  # uploaded in the portal, not managed by this sync


def scan_local(root: Path) -> tuple[dict[str, LocalArticle], list[str]]:
    out: dict[str, LocalArticle] = {}
    problems: list[str] = []
    for p in sorted(root.rglob("*.md")):
        if any(part.startswith(".") for part in p.relative_to(root).parts) or p.is_symlink():
            continue
        raw = p.read_text(encoding="utf-8")
        aid, source = None, None
        if raw.startswith("---\n"):
            try:
                fm = yaml.safe_load(raw.split("---\n", 2)[1]) or {}
                aid = str(fm.get("article_id") or "").strip() or None
                source = fm.get("source")
            except (yaml.YAMLError, IndexError):
                aid = None
        if not aid:
            m = re.search(r"-(\d{6,20})\.md$", p.name)
            aid = m.group(1) if m else None
        rel = p.relative_to(root)
        if not aid and (m := re.search(rf"-({MANUAL_ID_PREFIX}\w+)\.md$", p.name)):
            aid = m.group(1)
        if not aid:
            problems.append(f"{rel.as_posix()}: no article id")
            continue
        if aid in out:
            problems.append(f"{rel.as_posix()}: duplicate article id {aid}")
            continue
        out[aid] = LocalArticle(aid, rel, raw, source == MANUAL_SOURCE or aid.startswith(MANUAL_ID_PREFIX))
    return out, problems


@dataclass
class Change:
    kind: str  # added | updated | moved | archived
    article_id: str
    title: str
    path: str
    old_path: str | None = None


@dataclass
class SyncResult:
    status: str = "pending"  # completed | completed_with_errors | failed | dry_run
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    portal: str = DEFAULT_PORTAL
    remote_articles: int = 0
    local_articles_before: int = 0
    requests: int = 0
    counts: dict = field(default_factory=dict)
    changes: list[Change] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    archived_dir: str | None = None
    complete_crawl: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["changes"] = [asdict(c) for c in self.changes]
        return d


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(text.encode("utf-8"))
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # OneDrive / antivirus can hold the file briefly
            time.sleep(0.2 * (attempt + 1))
    tmp.unlink(missing_ok=True)
    raise SyncError(f"could not write {path.name}")


# ------------------------------------------------------------------------------------------ crawl
def crawl(client: PortalClient, progress=None) -> tuple[list[RemoteArticle], list[str], bool]:
    """Return (articles, errors, complete). ``complete`` is False if any listing or article failed
    or a folder returned fewer articles than its advertised count."""
    errors: list[str] = []
    note = progress or (lambda **_: None)
    note(phase="listing", message="Reading the knowledge-base index")
    cats = parse_index(client.get(SOLUTIONS_PATH))
    if not cats:
        raise SyncError("no categories found on the portal home page (layout changed?)")
    folders: list[RemoteFolder] = []
    for cid, cname in cats:
        try:
            folders += parse_category(client.get(f"{SOLUTIONS_PATH}/{cid}"), cname)
        except SyncError as exc:
            errors.append(str(exc))
    listing: list[tuple[str, str, RemoteFolder]] = []
    seen: set[str] = set()
    for i, f in enumerate(folders, 1):
        note(phase="listing", message=f"Listing folder {i}/{len(folders)}: {f.name}")
        path, pages, found = f"{SOLUTIONS_PATH}/folders/{f.folder_id}", 0, 0
        while path and pages < 50:
            pages += 1
            try:
                arts, path = parse_folder_page(client.get(path))
            except SyncError as exc:
                errors.append(str(exc))
                break
            for aid, href in arts:
                found += 1
                if aid not in seen:
                    seen.add(aid)
                    listing.append((aid, href, f))
        if f.expected_count is not None and found < f.expected_count:
            errors.append(f"folder '{f.name}' listed {found} of {f.expected_count} articles")
    note(phase="articles", message=f"Downloading {len(listing)} articles", total=len(listing), done=0)
    articles: list[RemoteArticle] = []
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(lambda t: parse_article(client.get(t[1]), t[0], t[1], t[2], client.portal), t): t
                for t in listing}
        for fut in as_completed(futs):
            done += 1
            try:
                articles.append(fut.result())
            except SyncError as exc:
                errors.append(str(exc))
            except Exception as exc:  # parser bug on one page must not kill the sync
                errors.append(f"article {futs[fut][0]}: {type(exc).__name__}")
            if done % 10 == 0 or done == len(listing):
                note(phase="articles", message=f"Downloaded {done}/{len(listing)} articles", total=len(listing),
                     done=done)
    articles.sort(key=lambda a: a.article_id)
    return articles, errors, not errors


# ----------------------------------------------------------------------------------------- apply
def plan_and_apply(root: Path, archive_root: Path, remote: list[RemoteArticle], complete: bool,
                   dry_run: bool, result: SyncResult) -> None:
    local, problems = scan_local(root)
    result.local_articles_before = len(local)
    result.errors += problems
    remote_ids = {a.article_id for a in remote}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    skipped = 0
    for a in remote:
        if not _ID_RE.match(a.article_id):
            result.errors.append(f"skipped invalid article id {a.article_id!r}")
            skipped += 1
            continue
        text = render_file(a)
        rel = relative_path_for(a)
        cur = local.get(a.article_id)
        if cur and cur.manual:
            result.errors.append(f"article {a.article_id} is a manual upload here; the Freshdesk version was not applied")
            skipped += 1
            continue
        same = cur is not None and normalized(cur.raw) == normalized(text)
        if same and cur.rel_path == rel:
            continue  # only whitespace differs: keep the local bytes, no churn
        if same:
            text = cur.raw
        kind = "added" if not cur else ("moved" if same else "updated")
        result.changes.append(Change(kind, a.article_id, a.title, rel.as_posix(),
                                     cur.rel_path.as_posix() if cur and cur.rel_path != rel else None))
        if dry_run:
            continue
        if cur:
            # Keep the previous version of every replaced article (content may not be in Git yet).
            dest = archive_root / stamp / "replaced" / cur.rel_path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(cur.raw.encode("utf-8"))
            result.archived_dir = (archive_root / stamp).name
        atomic_write(root / rel, text)
        if cur and cur.rel_path != rel:
            (root / cur.rel_path).unlink()
    scraped = [l for l in local.values() if not l.manual]
    missing = [l for l in scraped if l.article_id not in remote_ids]
    if missing:
        if not complete:
            result.errors.append(f"{len(missing)} local article(s) were not found on the portal; not archived "
                                 "because the crawl was incomplete")
        elif len(missing) > max(3, MAX_ARCHIVE_FRACTION * len(scraped)):
            result.errors.append(f"{len(missing)} local articles are missing on the portal (more than "
                                 f"{int(MAX_ARCHIVE_FRACTION * 100)}%); not archived as a safety measure")
        else:
            for l in missing:
                result.changes.append(Change("archived", l.article_id, _title_of(l.raw), l.rel_path.as_posix()))
                if dry_run:
                    continue
                dest = archive_root / stamp / "removed" / l.rel_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(root / l.rel_path), str(dest))
                result.archived_dir = (archive_root / stamp).name
    if not dry_run:
        _remove_empty_dirs(root)
    c: dict[str, int] = {}
    for ch in result.changes:
        c[ch.kind] = c.get(ch.kind, 0) + 1
    result.counts = {k: c.get(k, 0) for k in ("added", "updated", "moved", "archived")}
    result.counts["unchanged"] = len(remote) - skipped - sum(result.counts[k] for k in ("added", "updated", "moved"))


def normalized(text: str) -> str:
    """Content identity for change detection: ignores trailing spaces/NBSPs, CRLF and blank-line runs."""
    lines = [ln.rstrip(" \t ") for ln in text.replace("\r\n", "\n").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _title_of(raw: str) -> str:
    m = re.search(r"^title:\s*(.+)$", raw, re.M)
    return m.group(1).strip().strip("'\"") if m else ""


def _remove_empty_dirs(root: Path) -> None:
    for d in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        try:
            d.rmdir()  # only succeeds when empty
        except OSError:
            pass


def sync(content_root: Path, archive_root: Path, portal: str = DEFAULT_PORTAL, dry_run: bool = False,
         progress=None, client: PortalClient | None = None, before_write=None) -> SyncResult:
    """``before_write`` is called after the crawl, just before local files are compared and changed."""
    result = SyncResult(portal=validate_portal(portal))
    client = client or PortalClient(result.portal)
    try:
        remote, errors, complete = crawl(client, progress)
        result.remote_articles = len(remote)
        result.errors += errors
        result.complete_crawl = complete
        if not remote:
            raise SyncError("the portal returned no articles; nothing was changed")
        if before_write and not dry_run:
            before_write()
        if progress:
            progress(phase="writing", message="Comparing with local articles")
        plan_and_apply(content_root, archive_root, remote, complete, dry_run, result)
        result.status = "dry_run" if dry_run else ("completed_with_errors" if result.errors else "completed")
    except SyncError as exc:
        result.status = "failed"
        result.errors.append(str(exc))
    finally:
        result.requests = client.requests
        result.finished_at = time.time()
    return result


def content_digest(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.md")):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()
