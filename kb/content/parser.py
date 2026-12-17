"""Safe Markdown parsing and normalization for scraped help articles.

Markdown is treated as untrusted data: YAML is read with ``yaml.safe_load`` only, HTML is
never rendered or executed, and nothing here touches the network or the filesystem.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

import yaml

# Bump when normalization output changes: it is part of the revision content hash, so a
# new normalizer creates new revisions instead of silently changing stored text.
NORMALIZER_VERSION = "norm-v1"

_FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---[ \t]*\n?", re.DOTALL)
_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_MD_IMAGE_RE = re.compile(r"!\[([^\]\n]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"([^\"]*)\")?\s*\)")
_HTML_IMG_RE = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"'][^>]*>", re.IGNORECASE)
_HTML_ALT_RE = re.compile(r"\balt\s*=\s*[\"']([^\"']*)[\"']", re.IGNORECASE)
_OBSIDIAN_EMBED_RE = re.compile(r"!\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]")
_LINK_RE = re.compile(r"\[([^\]\n]*)\]\((?:[^()\s]|\([^()\s]*\))+(?:\s+\"[^\"]*\")?\)")
_WIKILINK_RE = re.compile(r"(?<!!)\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]")
_EMPH_RE = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1|(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])")
_ZERO_WIDTH_RE = re.compile("[​‌‍⁠﻿]")
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>\n]*>")


class FrontmatterError(ValueError):
    pass


@dataclass
class ImageRef:
    ordinal: int
    char_offset: int
    syntax: str  # markdown | html | obsidian
    target: str
    alt_text: str | None
    heading_path: list[str] = field(default_factory=list)
    context_before: str = ""
    context_after: str = ""


@dataclass
class ParsedArticle:
    frontmatter: dict
    title: str
    raw_markdown: str
    normalized_markdown: str
    plain_text: str
    headings: list[tuple[int, str, int]]  # (level, text, char offset)
    images: list[ImageRef]
    content_sha256: str
    warnings: list[str] = field(default_factory=list)


def parse_frontmatter(text: str) -> tuple[dict, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}, text
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError as exc:
        raise FrontmatterError(f"invalid YAML frontmatter: {exc.__class__.__name__}") from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise FrontmatterError("frontmatter is not a mapping")
    # Keep only JSON-safe scalar/list values (safe_load can still yield dates).
    clean = {}
    for k, v in data.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean[str(k)] = v
        elif isinstance(v, list):
            clean[str(k)] = [str(x) for x in v]
        else:
            clean[str(k)] = str(v)
    return clean, text[m.end():]


def strip_emphasis(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = _EMPH_RE.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(3), text)
    return text


def normalize_markdown(body: str, title: str) -> str:
    text = unicodedata.normalize("NFC", body.replace("\r\n", "\n").replace("\r", "\n"))
    text = _ZERO_WIDTH_RE.sub("", text).replace(" ", " ").replace("\t", "    ")
    out: list[str] = []
    norm_title = _key(title)
    seen_title_heading = False
    in_fence = False
    for line in text.split("\n"):
        line = line.rstrip()
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        m = _HEADING_RE.match(line)
        if m:
            heading = strip_emphasis(m.group(2)).strip().strip("*_ ").strip()
            if not heading:
                continue
            # Scraper artifact: "# Title" followed by "# **Title**". Keep the first only.
            if _key(heading) == norm_title and len(m.group(1)) <= 2:
                if seen_title_heading:
                    continue
                seen_title_heading = True
            line = f"{m.group(1)} {heading}"
        out.append(line)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip("\n")
    return text + "\n"


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", strip_emphasis(s).lower()).strip()


def heading_index(md: str) -> list[tuple[int, str, int]]:
    heads, offset, in_fence = [], 0, False
    for line in md.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence:
            m = _HEADING_RE.match(line)
            if m:
                heads.append((len(m.group(1)), m.group(2).strip(), offset))
        offset += len(line) + 1
    return heads


def heading_path_at(heads: list[tuple[int, str, int]], offset: int) -> list[str]:
    stack: list[tuple[int, str]] = []
    for level, text, pos in heads:
        if pos > offset:
            break
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, text))
    return [t for _, t in stack]


def to_display_text(md: str) -> str:
    """Readable evidence text: images -> [image], links -> link text, no emphasis/heading marks."""
    t = _MD_IMAGE_RE.sub(" [image] ", md)
    t = _HTML_IMG_RE.sub(" [image] ", t)
    t = _OBSIDIAN_EMBED_RE.sub(" [image] ", t)
    t = _LINK_RE.sub(lambda m: m.group(1), t)
    t = _WIKILINK_RE.sub(lambda m: m.group(2) or m.group(1), t)
    t = t.replace("[[", "[").replace("]]", "]")
    t = _HTML_TAG_RE.sub(" ", t)
    t = strip_emphasis(t)
    lines = []
    for line in t.split("\n"):
        m = _HEADING_RE.match(line)
        if m:
            line = m.group(2)
        line = re.sub(r"[ \t]{2,}", " ", line).rstrip()
        if line.strip() in {"---", "***", "___"}:
            continue
        lines.append(line)
    t = "\n".join(lines)
    t = re.sub(r"(?:\s*\[image\]){2,}", " [image]", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def to_embed_body(display_text: str) -> str:
    """Model input body: drop image placeholders and table rule rows (no semantic content)."""
    t = display_text.replace("[image]", " ")
    t = re.sub(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", "", t, flags=re.MULTILINE)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return "\n".join(line.strip() for line in t.split("\n")).strip()


def _context(md: str, start: int, end: int, width: int = 240) -> tuple[str, str]:
    before = to_embed_body(to_display_text(md[max(0, start - width * 2):start]))
    after = to_embed_body(to_display_text(md[end:end + width * 2]))
    before = " ".join(before.split())[-width:]
    after = " ".join(after.split())[:width]
    return before, after


def extract_images(md: str, heads: list[tuple[int, str, int]] | None = None) -> list[ImageRef]:
    heads = heads if heads is not None else heading_index(md)
    found: list[tuple[int, int, str, str, str | None]] = []
    for m in _MD_IMAGE_RE.finditer(md):
        found.append((m.start(), m.end(), "markdown", m.group(2), (m.group(1) or m.group(3) or "").strip() or None))
    for m in _HTML_IMG_RE.finditer(md):
        alt = _HTML_ALT_RE.search(m.group(0))
        found.append((m.start(), m.end(), "html", m.group(1), (alt.group(1).strip() if alt else None) or None))
    for m in _OBSIDIAN_EMBED_RE.finditer(md):
        found.append((m.start(), m.end(), "obsidian", m.group(1).strip(), (m.group(2) or "").strip() or None))
    found.sort(key=lambda x: x[0])
    refs = []
    for i, (s, e, syntax, target, alt) in enumerate(found):
        before, after = _context(md, s, e)
        refs.append(ImageRef(i, s, syntax, target, alt, heading_path_at(heads, s), before, after))
    return refs


def content_hash(raw: str) -> str:
    return hashlib.sha256((NORMALIZER_VERSION + "\n" + raw).encode("utf-8")).hexdigest()


def parse_article(raw_text: str, fallback_title: str | None = None) -> ParsedArticle:
    raw = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    if raw.startswith("﻿"):
        raw = raw[1:]
    fm, body = parse_frontmatter(raw)
    title = str(fm.get("title") or fallback_title or "").strip()
    warnings = []
    if not title:
        heads = heading_index(body)
        title = heads[0][1] if heads else ""
        warnings.append("missing title in frontmatter")
    norm = normalize_markdown(body, title)
    heads = heading_index(norm)
    plain = to_embed_body(to_display_text(norm))
    if len(plain.split()) < 8:
        warnings.append(f"very short body ({len(plain.split())} words)")
    return ParsedArticle(
        frontmatter=fm,
        title=title,
        raw_markdown=raw,
        normalized_markdown=norm,
        plain_text=plain,
        headings=heads,
        images=extract_images(norm, heads),
        content_sha256=content_hash(raw),
        warnings=warnings,
    )
