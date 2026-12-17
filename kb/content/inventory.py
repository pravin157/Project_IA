"""Corpus discovery, audit and manifest for the approved help-article Markdown."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from kb.content.parser import FrontmatterError, ParsedArticle, parse_article

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FILENAME_ID_RE = re.compile(r"-(\d{6,})\.md$")
MAX_FILE_BYTES = 5 * 1024 * 1024


@dataclass
class SourceFile:
    article_id: str
    rel_path: str
    title: str
    parent_category: str | None
    category: str
    category_path: list[str]
    source_url: str | None
    content_sha256: str
    bytes: int
    parsed: ParsedArticle = field(repr=False)

    def manifest_entry(self) -> dict:
        return {
            "article_id": self.article_id,
            "rel_path": self.rel_path,
            "content_sha256": self.content_sha256,
            "bytes": self.bytes,
            "title": self.title,
        }


@dataclass
class Inventory:
    root: Path
    files: list[SourceFile]
    skipped: list[dict]
    errors: list[dict]
    warnings: list[dict]

    @property
    def manifest(self) -> list[dict]:
        return [f.manifest_entry() for f in sorted(self.files, key=lambda f: f.article_id)]

    @property
    def manifest_sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.manifest, sort_keys=True).encode()).hexdigest()

    def audit(self) -> dict:
        titles = Counter(f.title.strip().lower() for f in self.files)
        cats = Counter(" / ".join(f.category_path) for f in self.files)
        tops = Counter(f.category_path[0] if f.category_path else "" for f in self.files)
        imgs = [r for f in self.files for r in f.parsed.images]
        hosts = Counter(_host(r.target) for r in imgs)
        words = [len(f.parsed.plain_text.split()) for f in self.files]
        headings = Counter(len(f.parsed.headings) for f in self.files)
        return {
            "root": str(self.root.name),
            "articles": len(self.files),
            "skipped": self.skipped,
            "errors": self.errors,
            "warnings": self.warnings,
            "top_level_groups": dict(sorted(tops.items())),
            "categories": len(cats),
            "articles_per_category": dict(sorted(cats.items())),
            "duplicate_titles": sorted(
                {f.title: [g.article_id for g in self.files if g.title.strip().lower() == t]
                 for f in self.files for t in [f.title.strip().lower()] if titles[t] > 1}.items()
            ),
            "image_references": len(imgs),
            "image_reference_syntax": dict(Counter(r.syntax for r in imgs)),
            "image_hosts": dict(hosts),
            "unique_image_urls": len({r.target for r in imgs}),
            "articles_with_images": sum(1 for f in self.files if f.parsed.images),
            "images_with_alt_text": sum(1 for r in imgs if r.alt_text),
            "tables": sum(1 for f in self.files if re.search(r"^\s*\|.*\|", f.parsed.normalized_markdown, re.M)),
            "code_fences": sum(1 for f in self.files if "```" in f.parsed.normalized_markdown),
            "frontmatter_keys": dict(Counter(k for f in self.files for k in f.parsed.frontmatter)),
            "words_total": sum(words),
            "words_min_median_max": [min(words), sorted(words)[len(words) // 2], max(words)] if words else [],
            "headings_per_article_hist": dict(sorted(headings.items())),
            "manifest_sha256": self.manifest_sha256,
        }


def _host(url: str) -> str:
    m = re.match(r"^[a-z]+://([^/]+)", url, re.I)
    return m.group(1).lower() if m else "(relative)"


def scan(root: Path) -> Inventory:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"content root not found: {root}")
    files: list[SourceFile] = []
    skipped: list[dict] = []
    errors: list[dict] = []
    warnings: list[dict] = []

    paths: list[Path] = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in p.relative_to(root).parts):
            if p.is_file():
                skipped.append({"path": rel, "reason": "hidden file/folder (.obsidian etc.)"})
            continue
        if p.is_symlink():
            target = p.resolve()
            if root not in target.parents and target != root:
                skipped.append({"path": rel, "reason": "symlink escaping the content root"})
                continue
        if p.is_dir():
            continue
        if p.suffix.lower() != ".md":
            skipped.append({"path": rel, "reason": "not Markdown"})
            continue
        paths.append(p)

    seen: dict[str, str] = {}
    for p in paths:
        rel = p.relative_to(root).as_posix()
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            errors.append({"path": rel, "error": f"file too large ({size} bytes)"})
            continue
        try:
            text = p.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            errors.append({"path": rel, "error": "not valid UTF-8"})
            continue
        try:
            art = parse_article(text, fallback_title=p.stem)
        except FrontmatterError as exc:
            errors.append({"path": rel, "error": str(exc)})
            continue
        fm = art.frontmatter
        aid = str(fm.get("article_id") or "").strip()
        if not aid:
            m = _FILENAME_ID_RE.search(p.name)
            if not m:
                errors.append({"path": rel, "error": "no article_id in frontmatter or filename"})
                continue
            aid = m.group(1)
            warnings.append({"path": rel, "warning": "article_id taken from filename"})
        if not _ID_RE.match(aid):
            errors.append({"path": rel, "error": "invalid article_id"})
            continue
        m = _FILENAME_ID_RE.search(p.name)
        if m and m.group(1) != aid:
            warnings.append({"path": rel, "warning": f"filename id {m.group(1)} != frontmatter id {aid}"})
        if aid in seen:
            errors.append({"path": rel, "error": f"duplicate article_id {aid} (also {seen[aid]})"})
            continue
        seen[aid] = rel
        parts = list(p.relative_to(root).parts[:-1])
        category = str(fm.get("category") or (parts[-1] if parts else "")).strip()
        parent = fm.get("parent_category") or (parts[0] if len(parts) > 1 else None)
        for w in art.warnings:
            warnings.append({"path": rel, "warning": w})
        files.append(
            SourceFile(
                article_id=aid,
                rel_path=rel,
                title=art.title,
                parent_category=str(parent) if parent else None,
                category=category,
                category_path=parts,
                source_url=str(fm["source_url"]) if fm.get("source_url") else None,
                content_sha256=art.content_sha256,
                bytes=size,
                parsed=art,
            )
        )
    return Inventory(root=root, files=files, skipped=skipped, errors=errors, warnings=warnings)


def git_revision(path: Path) -> str | None:
    """HEAD commit plus '+dirty' when the content folder has uncommitted/untracked changes."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", "."], cwd=path, capture_output=True, text=True, timeout=20
        ).stdout.strip()
        return head + ("+dirty" if dirty else "")
    except Exception:
        return None


def manifest_json(inv: Inventory) -> str:
    return json.dumps({"manifest_sha256": inv.manifest_sha256, "files": inv.manifest}, indent=1)


__all__ = ["Inventory", "SourceFile", "scan", "git_revision", "manifest_json", "asdict"]
