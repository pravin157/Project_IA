"""Heading-aware, token-aware chunker with traceable source spans.

Algorithm (CHUNKER_VERSION):
1. Split normalized Markdown into blocks with exact character offsets: headings, paragraphs,
   individual list items (with their continuation lines), table rows, fenced code, quotes.
2. Blocks larger than the target are split into sentences; a single sentence still larger
   than the target is split into word windows (never dropped, never clipped).
3. Units are packed greedily up to ``target_tokens``. A heading starts a new chunk once the
   current chunk has at least ``min_tokens`` (tiny sections merge with the next one instead of
   becoming tiny chunks). A heading is never the last unit of a chunk.
4. When a section is split because of size, the next chunk repeats trailing whole units of the
   previous one up to ``overlap_tokens`` (sentence/step-level overlap, never mid-sentence).
5. Every chunk keeps [char_start, char_end) into the normalized Markdown, its heading path,
   the display text (evidence) and the enriched embedding input (title + heading path + body).

The enriched header is capped at ``max_header_tokens`` so that body + header + model prefix
+ special tokens always fit ``max_input_tokens``; inputs are validated per model tokenizer later.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from kb.content.parser import (
    ParsedArticle,
    heading_path_at,
    to_display_text,
    to_embed_body,
)
from kb.content.tokens import TokenCounter

CHUNKER_VERSION = "hc-v1"

_HEADING_LINE = re.compile(r"^#{1,6}[ \t]+\S")
_LIST_ITEM = re.compile(r"^[ ]{0,3}(?:[*+-]|\d{1,3}[.)])[ \t]+")
_TABLE_ROW = re.compile(r"^\s*\|")
_RULE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9\"'(\[*])")


@dataclass(frozen=True)
class ChunkingConfig:
    target_tokens: int = 192
    overlap_tokens: int = 32
    min_tokens: int = 48
    max_header_tokens: int = 48
    max_input_tokens: int = 256  # tightest candidate context (all-MiniLM-L6-v2)
    enrich_header: bool = True   # prepend title + heading path to the embedding input
    version: str = CHUNKER_VERSION

    @property
    def config_id(self) -> str:
        return f"{self.version}-t{self.target_tokens}-o{self.overlap_tokens}" + ("" if self.enrich_header else "-nh")

    def as_params(self) -> dict:
        return {
            "target_tokens": self.target_tokens,
            "overlap_tokens": self.overlap_tokens,
            "min_tokens": self.min_tokens,
            "max_header_tokens": self.max_header_tokens,
            "max_input_tokens": self.max_input_tokens,
            "enrich_header": self.enrich_header,
            "version": self.version,
        }


@dataclass
class Unit:
    start: int
    end: int
    kind: str  # heading | text
    tokens: int


@dataclass
class Chunk:
    chunk_id: str
    ordinal: int
    char_start: int
    char_end: int
    heading_path: list[str]
    chunk_text: str
    embed_text: str
    embed_text_sha256: str
    token_count: int
    embed_token_count: int
    image_ordinals: list[int] = field(default_factory=list)


def _blocks(md: str) -> list[tuple[int, int, str]]:
    """Return (start, end, kind) for each block. Offsets index into ``md``."""
    blocks: list[tuple[int, int, str]] = []
    lines = md.split("\n")
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1

    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        start = offsets[i]
        if not line.strip() or _RULE.match(line):
            i += 1
            continue
        if line.lstrip().startswith("```"):
            j = i + 1
            while j < n and not lines[j].lstrip().startswith("```"):
                j += 1
            j = min(j, n - 1)
            blocks.append((start, offsets[j] + len(lines[j]), "text"))
            i = j + 1
            continue
        if _HEADING_LINE.match(line):
            blocks.append((start, start + len(line), "heading"))
            i += 1
            continue
        if _TABLE_ROW.match(line):
            blocks.append((start, start + len(line), "text"))
            i += 1
            continue
        if _LIST_ITEM.match(line):
            j = i + 1
            # continuation: indented, non-blank lines that are not a new top-level item/heading
            while j < n and lines[j].strip() and not _LIST_ITEM.match(lines[j]) \
                    and not _HEADING_LINE.match(lines[j]) and not _TABLE_ROW.match(lines[j]):
                j += 1
            # indented paragraphs after a blank line still belong to the item
            while j + 1 < n and not lines[j].strip() and lines[j + 1].startswith("  ") \
                    and not _LIST_ITEM.match(lines[j + 1]):
                j += 2
                while j < n and lines[j].strip() and not _LIST_ITEM.match(lines[j]):
                    j += 1
            end_line = j - 1
            while end_line > i and not lines[end_line].strip():
                end_line -= 1
            blocks.append((start, offsets[end_line] + len(lines[end_line]), "text"))
            i = j
            continue
        j = i + 1
        while j < n and lines[j].strip() and not _HEADING_LINE.match(lines[j]) \
                and not _LIST_ITEM.match(lines[j]) and not _TABLE_ROW.match(lines[j]) \
                and not lines[j].lstrip().startswith("```") and not _RULE.match(lines[j]):
            j += 1
        blocks.append((start, offsets[j - 1] + len(lines[j - 1]), "text"))
        i = j
    return blocks


def _unit_tokens(md: str, start: int, end: int, counter: TokenCounter) -> int:
    body = to_embed_body(to_display_text(md[start:end]))
    return counter.count(body) if body else 0


def _split_block(md: str, start: int, end: int, target: int, counter: TokenCounter) -> list[Unit]:
    text = md[start:end]
    pieces: list[tuple[int, int]] = []
    last = 0
    for m in _SENTENCE_END.finditer(text):
        pieces.append((last, m.start()))
        last = m.end()
    pieces.append((last, len(text)))
    units: list[Unit] = []
    for a, b in pieces:
        if b <= a or not text[a:b].strip():
            continue
        tok = _unit_tokens(md, start + a, start + b, counter)
        if tok <= target:
            if tok:
                units.append(Unit(start + a, start + b, "text", tok))
            continue
        # word windows for a single over-long sentence (rare): never drop text
        words = [(m.start(), m.end()) for m in re.finditer(r"\S+", text[a:b])]
        w0 = 0
        while w0 < len(words):
            lo, hi, w1 = w0, len(words), w0 + 1
            # binary search the largest window that fits
            while lo < hi:
                mid = (lo + hi + 1) // 2
                s, e = start + a + words[w0][0], start + a + words[mid - 1][1]
                if _unit_tokens(md, s, e, counter) <= target:
                    lo = mid
                else:
                    hi = mid - 1
            w1 = max(lo, w0 + 1)
            s, e = start + a + words[w0][0], start + a + words[w1 - 1][1]
            units.append(Unit(s, e, "text", max(1, _unit_tokens(md, s, e, counter))))
            w0 = w1
    return units


def build_units(md: str, cfg: ChunkingConfig, counter: TokenCounter) -> list[Unit]:
    units: list[Unit] = []
    for start, end, kind in _blocks(md):
        tok = _unit_tokens(md, start, end, counter)
        if kind == "heading":
            units.append(Unit(start, end, "heading", max(tok, 1)))
        elif tok == 0:
            continue  # e.g. an image-only line: kept via image refs, nothing to embed
        elif tok <= cfg.target_tokens:
            units.append(Unit(start, end, "text", tok))
        else:
            units.extend(_split_block(md, start, end, cfg.target_tokens, counter))
    return units


def _pack(units: list[Unit], cfg: ChunkingConfig) -> list[list[Unit]]:
    groups: list[list[Unit]] = []
    cur: list[Unit] = []
    cur_tok = 0

    def flush(carry_overlap: bool) -> None:
        nonlocal cur, cur_tok
        # never end a chunk with dangling headings: move them to the next chunk
        tail: list[Unit] = []
        while cur and cur[-1].kind == "heading":
            tail.insert(0, cur.pop())
        if any(u.kind == "text" for u in cur):
            groups.append(cur)
        overlap: list[Unit] = []
        if carry_overlap and cur and not tail:
            tok = 0
            for u in reversed(cur):
                if u.kind == "heading" or tok + u.tokens > cfg.overlap_tokens:
                    break
                overlap.insert(0, u)
                tok += u.tokens
        cur = overlap + tail
        cur_tok = sum(u.tokens for u in cur)

    for u in units:
        if u.kind == "heading" and cur_tok >= cfg.min_tokens and any(x.kind == "text" for x in cur):
            flush(carry_overlap=False)
        if cur_tok + u.tokens > cfg.target_tokens and not any(x.kind == "text" for x in cur):
            # only heading lines so far and the next unit fills the budget on its own: start the
            # chunk at the text; the headings stay in heading_path and the embedding header.
            cur, cur_tok = [], 0
        if cur_tok + u.tokens > cfg.target_tokens and any(x.kind == "text" for x in cur):
            flush(carry_overlap=True)
            # overlap must not push the new unit over the target
            while cur and cur_tok + u.tokens > cfg.target_tokens and cur[0].kind == "text":
                cur_tok -= cur.pop(0).tokens
        cur.append(u)
        cur_tok += u.tokens
    flush(carry_overlap=False)
    return groups


def _header(title: str, path: list[str], counter: TokenCounter, max_tokens: int) -> str:
    parts = [p for p in path if p.strip()]
    if parts and parts[0].strip().lower() == title.strip().lower():
        parts = parts[1:]
    header = title.strip()
    if parts:
        header += "\nSection: " + " > ".join(parts)
    # Cap enrichment (context, not content) so the body is never truncated.
    while counter.count(header) > max_tokens and parts:
        parts = parts[1:]
        header = title.strip() + ("\nSection: … > " + " > ".join(parts) if parts else "")
    if counter.count(header) > max_tokens:
        words = title.split()
        while words and counter.count(" ".join(words) + " …") > max_tokens:
            words.pop()
        header = " ".join(words) + " …"
    return header


def chunk_id_for(article_id: str, content_sha256: str, config_id: str, ordinal: int) -> str:
    return hashlib.sha256(f"{article_id}|{content_sha256}|{config_id}|{ordinal}".encode()).hexdigest()[:32]


def chunk_article(article_id: str, art: ParsedArticle, cfg: ChunkingConfig, counter: TokenCounter,
                  embed=None) -> list[Chunk]:
    """``embed`` is only used by the semantic strategy (see ``strategies.py``)."""
    md = art.normalized_markdown
    if cfg.version == CHUNKER_VERSION:
        groups = _pack(build_units(md, cfg, counter), cfg)
    else:
        from kb.content.strategies import group_units

        groups = group_units(md, cfg, counter, embed)
    chunks: list[Chunk] = []
    for group in groups:
        start, end = group[0].start, group[-1].end
        first_text = next(u for u in group if u.kind == "text")
        path = heading_path_at(art.headings, first_text.start)
        display = to_display_text(md[start:end])
        body = to_embed_body(display)
        if not body:
            continue
        if cfg.enrich_header:
            header = _header(art.title, path, counter, cfg.max_header_tokens)
            embed_text = f"{header}\n\n{body}"
        else:
            embed_text = body
        tok = counter.count(body)
        etok = counter.count(embed_text)
        ordinal = len(chunks)
        imgs = [r.ordinal for r in art.images if start <= r.char_offset < end]
        chunks.append(
            Chunk(
                chunk_id=chunk_id_for(article_id, art.content_sha256, cfg.config_id, ordinal),
                ordinal=ordinal,
                char_start=start,
                char_end=end,
                heading_path=path,
                chunk_text=display,
                embed_text=embed_text,
                embed_text_sha256=hashlib.sha256(embed_text.encode()).hexdigest(),
                token_count=tok,
                embed_token_count=etok,
                image_ordinals=imgs,
            )
        )
    # Images in trailing image-only lines after the last chunk: attach to the last chunk.
    if chunks:
        last = chunks[-1]
        last.image_ordinals += [r.ordinal for r in art.images if r.char_offset >= last.char_end]
        first = chunks[0]
        first.image_ordinals = [r.ordinal for r in art.images if r.char_offset < first.char_start] + first.image_ordinals
        # images between chunks (image-only lines skipped by the packer): nearest preceding chunk
        covered = {o for c in chunks for o in c.image_ordinals}
        for r in art.images:
            if r.ordinal not in covered:
                prev = [c for c in chunks if c.char_start <= r.char_offset] or [chunks[0]]
                prev[-1].image_ordinals.append(r.ordinal)
        for c in chunks:
            c.image_ordinals = sorted(set(c.image_ordinals))
    return chunks
