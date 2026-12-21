"""Format-neutral document model shared by the PDF, DOCX, CSV and Excel extractors, and its Markdown renderer.

Extractors produce an ordered list of blocks; ``to_markdown`` writes them as the same GFM subset the
scraped articles use (ATX headings, lists, pipe tables, ``![](...)`` images), so an uploaded article
goes through the existing parser, chunker and site renderer unchanged.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image as PILImage

from kb.storage.images import ImageRejected, validate_image

MAX_IMAGES = 400
MAX_TOTAL_IMAGE_BYTES = 200 * 1024 * 1024
# A document with fewer distinct words than this has nothing to search for (scans, photo dumps).
MIN_DISTINCT_WORDS = 8

BULLETS = "•◦▪▫●○■□‣⁃∙·➢➤✓✔❖\uf0b7\uf0a7\uf076\uf0d8\uf0fc\uf02d"
_BULLET_RE = re.compile(rf"^\s*([{BULLETS}]|[-–—*](?=\s))\s*")
_NUMBER_RE = re.compile(r"^\s*(\d{1,3})[.)]\s+")
_LETTER_RE = re.compile(r"^\s*([a-z]|[ivx]{2,4})[.)]\s+")
_WORD_RE = re.compile(r"\w+", re.UNICODE)


class ExtractionError(Exception):
    """A problem with the document itself. The message is shown to the user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------------------------------ model
@dataclass
class Frag:
    """A run of text with one style."""

    text: str
    bold: bool = False
    italic: bool = False
    href: str | None = None


@dataclass
class Heading:
    level: int
    frags: list[Frag]


@dataclass
class Para:
    frags: list[Frag]


@dataclass
class ListItem:
    level: int
    frags: list[Frag]
    number: int | None = None  # None = bullet


@dataclass
class ImageBlock:
    name: str
    alt: str = ""


@dataclass
class Table:
    rows: list[list[str]]  # cells are ready-made inline Markdown


Block = Heading | Para | ListItem | ImageBlock | Table


@dataclass
class Document:
    blocks: list[Block]
    title: str | None = None
    warnings: list[str] = field(default_factory=list)
    pages: int | None = None
    ocr_pages: int = 0  # pages whose text was recognised from a scan


def frag_text(frags: list[Frag]) -> str:
    return " ".join("".join(f.text for f in frags).split())


def strip_prefix(frags: list[Frag], n: int) -> list[Frag]:
    """Drop the first ``n`` characters (a list marker), keeping the styles of the rest."""
    out = []
    for f in frags:
        if n >= len(f.text):
            n -= len(f.text)
            continue
        out.append(Frag(f.text[n:], f.bold, f.italic, f.href))
        n = 0
    if out:
        out[0].text = out[0].text.lstrip()
    return out


def list_marker(text: str) -> tuple[int, int | None] | None:
    """(marker length, number or None) when the text starts like a typed list item.

    Lettered markers ("a.") have no Markdown equivalent, so they become bullets that keep the letter
    (marker length 0).
    """
    if m := _BULLET_RE.match(text):
        return m.end(), None
    if m := _NUMBER_RE.match(text):
        return m.end(), int(m.group(1))
    if _LETTER_RE.match(text):
        return 0, None
    return None


# ----------------------------------------------------------------------------------------- images
class ImageSink:
    """Validates images with the existing image rules and writes them as ``img-001.png`` files."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.by_sha: dict[str, str] = {}
        self.images: list[dict] = []
        self.total = 0
        self.skipped: dict[str, int] = {}

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def add(self, data: bytes, crop: tuple[float, float, float, float] | None = None) -> str | None:
        """Store one image and return its file name, or None when it cannot be used."""
        try:
            data, ext, width, height = self._prepare(data, crop)
        except Exception:  # undecodable/unsupported picture: never fail the whole document for it
            self.skip("unsupported or damaged image format (for example EMF/WMF)")
            return None
        sha = hashlib.sha256(data).hexdigest()
        if sha in self.by_sha:
            return self.by_sha[sha]
        if len(self.images) >= MAX_IMAGES or self.total + len(data) > MAX_TOTAL_IMAGE_BYTES:
            raise ExtractionError("TOO_LARGE", f"The document has too many images (the limit is {MAX_IMAGES} images "
                                               f"or {MAX_TOTAL_IMAGE_BYTES // 1048576} MB).")
        name = f"img-{len(self.images) + 1:03d}.{ext}"
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / name).write_bytes(data)
        self.by_sha[sha] = name
        self.total += len(data)
        self.images.append({"name": name, "width": width, "height": height})
        return name

    @staticmethod
    def _prepare(data: bytes, crop) -> tuple[bytes, str, int, int]:
        if not crop:
            try:
                ext, _mime, w, h = validate_image(data)
                return data, ext, w, h
            except ImageRejected:
                pass
        with PILImage.open(io.BytesIO(data)) as im:
            if im.format in ("WMF", "EMF"):
                raise ImageRejected("vector metafile")
            if crop:
                w, h = im.size
                box = (round(w * crop[0]), round(h * crop[1]), round(w * (1 - crop[2])), round(h * (1 - crop[3])))
                if box[2] - box[0] < 1 or box[3] - box[1] < 1:
                    raise ImageRejected("empty crop")
                im = im.crop(box)
            buf = io.BytesIO()
            (im if im.mode in ("RGB", "RGBA", "L", "LA", "P") else im.convert("RGB")).save(buf, "PNG")
        ext, _mime, w, h = validate_image(buf.getvalue())
        return buf.getvalue(), ext, w, h


# -------------------------------------------------------------------------------------- Markdown
def escape(text: str) -> str:
    """Escape only what would change meaning in Markdown, so the stored text stays searchable."""
    text = re.sub(r"([\\`*])", r"\\\1", text)
    text = re.sub(r"(?<!\w)_|_(?!\w)", r"\\_", text)
    text = text.replace("~~", r"\~~")
    text = re.sub(r"&(?=#?\w+;)", "&amp;", text)
    text = re.sub(r"<(?=[A-Za-z/!?])", "&lt;", text)
    return re.sub(r"\](?=[(\[])|(?<!\w)\[(?=\[)", lambda m: "\\" + m.group(0), text)


def _escape_line_start(text: str) -> str:
    text = re.sub(r"^(#{1,6})(?=\s|$)", r"\\\1", text)
    text = re.sub(r"^([-+>])(?=\s|$|>)", r"\\\1", text)
    text = re.sub(r"^\[(?=[^\]]+\]:)", r"\\[", text)
    text = re.sub(r"^(={3,}|-{3,})\s*$", r"\\\1", text)
    return re.sub(r"^(\d{1,9})([.)])(?=\s|$)", r"\1\\\2", text)


def safe_href(url: str | None) -> str | None:
    url = (url or "").strip()
    if not re.match(r"^(https?://|mailto:)", url, re.I) or re.search(r"[\x00-\x1f]", url):
        return None
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29").replace("<", "%3C").replace(">", "%3E")


def inline(frags: list[Frag], plain: bool = False) -> str:
    """Runs -> inline Markdown. ``plain`` drops bold/italic (headings)."""
    merged: list[Frag] = []
    for f in frags:
        if not f.text:
            continue
        key = (f.bold and not plain, f.italic and not plain, safe_href(f.href))
        # Spaces carry no visible style: keep them with the previous run so "**a** **b**" becomes "**a b**".
        if merged and (key == (merged[-1].bold, merged[-1].italic, merged[-1].href)
                       or (not f.text.strip() and "\n" not in f.text)):
            merged[-1].text += f.text
        else:
            merged.append(Frag(f.text, *key))
    out = ""
    for i, f in enumerate(merged):
        text = re.sub(r"[^\S\n]+", " ", f.text)
        core = text.strip()
        if not core:
            out += text
            continue
        lead, tail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()):]
        mark = ("**" if f.bold else "") + ("*" if f.italic else "")
        if mark and not f.href:
            # CommonMark: a closing ** after punctuation directly followed by a letter is not recognised.
            nxt = merged[i + 1].text[:1] if i + 1 < len(merged) else ""
            if not tail and nxt.isalnum():
                kept = re.sub(r"\W+$", "", core)
                core, tail = kept, core[len(kept):]
            if not core or (not lead and out[-1:].isalnum() and not core[0].isalnum()):
                mark = ""
        body = escape(core)
        if mark and core:
            body = "\n".join(f"{mark}{ln.strip()}{mark[::-1]}" if ln.strip() else ln for ln in body.split("\n"))
        if f.href:
            body = f"[{body.replace(chr(10), ' ')}]({f.href})"
        out += lead + body + (tail if tail.isspace() or not tail else escape(tail))
    return out.strip()


def image_md(name: str, alt: str, prefix: str) -> str:
    alt = re.sub(r"[\[\]\\`*_<>|]", " ", alt)
    return f"![{' '.join(alt.split())[:200]}]({prefix}/{name})"


def render_table(rows: list[list[str]]) -> str:
    width = max((len(r) for r in rows), default=0)
    cells = [[" ".join(c.split()).replace("|", r"\|") for c in r] + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(r) + " |" for r in cells]
    return "\n".join([lines[0], "| " + " | ".join(["---"] * width) + " |", *lines[1:]])


def to_markdown(blocks: list[Block], image_prefix: str) -> str:
    out: list[str] = []
    stack: list[int] = []  # content offset of each open list level
    last: dict[int, tuple[int | None, str]] = {}  # level -> (last number, delimiter)
    prev_list = False
    for b in blocks:
        if isinstance(b, ListItem):
            text = inline(b.frags)
            if not text:
                continue
            level = min(b.level, len(stack))
            for deeper in [k for k in last if k > level]:
                del last[deeper]
            if b.number is None:
                marker, entry = "- ", (None, ".")
            else:
                num, delim = last.get(level, (None, "."))
                # A restarted numbering right after another list needs a new delimiter to stay separate.
                if num is not None and b.number <= num:
                    delim = ")" if delim == "." else "."
                marker, entry = f"{b.number}{delim} ", (b.number, delim)
            last[level] = entry
            indent = " " * sum(stack[:level])
            stack = [*stack[:level], len(marker)]
            body = _escape_line_start(text).replace("\n", "  \n" + " " * sum(stack))
            out.append(("\n" if prev_list else "\n\n") + indent + marker + body)
            prev_list = True
            continue
        if isinstance(b, ImageBlock):
            # An image after a list item belongs to that step: indent it so the numbering continues.
            out.append("\n\n" + " " * sum(stack) + image_md(b.name, b.alt, image_prefix))
            if stack:
                prev_list = False
            continue
        if isinstance(b, Heading):
            text = inline(b.frags, plain=True).replace("\n", " ")
            block = "#" * max(1, min(6, b.level)) + " " + text if text else ""
        elif isinstance(b, Table):
            block = render_table(b.rows) if b.rows else ""
        else:
            block = "  \n".join(_escape_line_start(ln.strip()) for ln in inline(b.frags).split("\n") if ln.strip())
        if block:
            stack, last, prev_list = [], {}, False
            out.append("\n\n" + block)
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


# ----------------------------------------------------------------------------------------- finish
def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def settle_headings(doc: Document) -> None:
    """Pick the title and make the remaining headings start at level 2 (the title is the H1)."""
    heads = [b for b in doc.blocks if isinstance(b, Heading)]
    if heads:
        top = min(h.level for h in heads)
        tops = [h for h in heads if h.level == top]
        before = doc.blocks[: doc.blocks.index(heads[0])]
        # A single top-level heading with no text before it is the document title.
        if doc.title is None and tops == [heads[0]] and not any(isinstance(b, (Para, ListItem, Table)) for b in before):
            doc.title = frag_text(heads[0].frags)
        if doc.title and _norm(frag_text(heads[0].frags)) == _norm(doc.title):
            doc.blocks.remove(heads[0])
            heads = heads[1:]
    levels = {lv: i + 2 for i, lv in enumerate(sorted({h.level for h in heads}))}
    for h in heads:
        h.level = min(6, levels[h.level])


def check_text(blocks: list[Block], images: int, min_words: int = MIN_DISTINCT_WORDS) -> int:
    """Number of words, or an error when there is nothing to index."""
    words: list[str] = []
    for b in blocks:
        if isinstance(b, Table):
            words += _WORD_RE.findall(re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", " ".join(c for r in b.rows for c in r)))
        elif not isinstance(b, ImageBlock):
            words += _WORD_RE.findall("".join(f.text for f in b.frags))
    if len({w.lower() for w in words if not w.isdigit()}) < min_words:
        if images:
            raise ExtractionError("NO_TEXT", "This document only contains images, and no readable text was found in them. "
                                             "Scanned pages can be read when they are uploaded as a PDF with clear print.")
        raise ExtractionError("NO_TEXT", "No readable text was found in this document.")
    bad = sum(ch == "\ufffd" or "\ue000" <= ch <= "\uf8ff" for w in blocks_text(blocks) for ch in w)
    total = sum(len(w) for w in blocks_text(blocks))
    if total and bad / total > 0.2:
        raise ExtractionError("NO_TEXT", "The text in this document is not readable (its fonts have no character "
                                         "mapping). Export it again from the original application.")
    return len(words)


def blocks_text(blocks: list[Block]) -> list[str]:
    out = []
    for b in blocks:
        if isinstance(b, Table):
            out += [c for r in b.rows for c in r]
        elif not isinstance(b, ImageBlock):
            out.append("".join(f.text for f in b.frags))
    return out
