"""PDF -> document blocks with PyMuPDF: text layer, embedded images and ruled tables, in reading order.

PDFs store positioned glyphs, not structure, so headings come from font size/weight, lists from their
markers and indentation, and paragraphs from line spacing. Pages that are only a picture (scans) go
through the local OCR engine (``ocr.py``); its lines then take the same path as normal text lines.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

import pymupdf

from kb.uploads import ocr
from kb.uploads.document import (Block, Document, ExtractionError, Frag, Heading, ImageBlock, ImageSink, ListItem, Para,
                                 Table, frag_text, inline, list_marker, strip_prefix)

MAX_PAGES = 300
MIN_IMAGE_PT = 14  # smaller pictures are bullets, rules and other decoration
MAX_OCR_PAGES = 100  # about one second a page, and the whole document has three minutes
SCAN_AREA = 0.5  # a picture covering this share of a page that has hardly any text is a scan
SCAN_WORDS = 15
MARGIN = 0.08  # share of the page height searched for running headers/footers
_FLAGS = (pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_IMAGES | pymupdf.TEXT_MEDIABOX_CLIP
          | pymupdf.TEXT_CID_FOR_UNKNOWN_UNICODE)
_PAGE_NO = re.compile(r"^(page\s*)?[-–—]?\s*\d{1,4}\s*[-–—]?(\s*(of|/)\s*\d{1,4})?$", re.I)
# Page stamps a browser adds when printing: "1/2", the page address, "18/12/2026, 10:04 ...".
_STAMP = re.compile(r"(page )?# ?(/|of) ?#|(https?|file)://\S+( #/#)?|#[/.]#[/.]#, #:#.*")
Box = tuple[float, float, float, float]


@dataclass
class Line:
    box: Box
    frags: list[Frag]
    size: float
    bold: bool
    block: int  # MuPDF text block on the page

    @property
    def text(self) -> str:
        return "".join(f.text for f in self.frags)


@dataclass
class Item:
    """Something placed on a page: a text line, an image or a table."""

    box: Box
    line: Line | None = None
    block: Block | None = None


@dataclass
class _State:
    blocks: list[Block] = field(default_factory=list)
    prev: Line | None = None
    prev_page: int = -1
    bullets: list[float] = field(default_factory=list)  # x position of each open list level
    text_x: float = 0.0  # where the text of the current list item starts


def _union(boxes) -> Box:
    boxes = list(boxes)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _inside(box: Box, outer: Box) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return outer[0] - 1 <= cx <= outer[2] + 1 and outer[1] - 1 <= cy <= outer[3] + 1


# ------------------------------------------------------------------------------------------ text
def _page_links(page) -> list[tuple[Box, str, str]]:
    """(area, URL, text under it) of every web link."""
    return [(tuple(k["from"]), k["uri"], " ".join(page.get_text("text", clip=k["from"]).split()))
            for k in page.get_links() if k.get("uri")]


def _split_links(frag: Frag, box: Box, links: list[tuple[Box, str, str]]) -> list[Frag]:
    """A link often covers only part of a span: cut the span around the linked words."""
    for area, url, text in links:
        cy = (box[1] + box[3]) / 2
        if not text or not area[1] <= cy <= area[3] or area[2] <= box[0] or area[0] >= box[2]:
            continue
        # A link over several lines lists them all; take the part that is in this span.
        label = text if text in frag.text else frag.text.strip() if frag.text.strip() in text else None
        if not label:
            continue
        at = frag.text.index(label)
        before, after = frag.text[:at], frag.text[at + len(label):]
        rest = _split_links(Frag(after, frag.bold, frag.italic), box, [k for k in links if k[0] != area])
        return [Frag(before, frag.bold, frag.italic), Frag(label, frag.bold, frag.italic, url), *rest]
    return [frag]


def _drawn_bullets(page) -> list[Box]:
    """Browsers print list bullets as small shapes instead of characters."""
    out = []
    for d in page.get_drawings():
        x0, y0, x1, y1 = d["rect"]
        if 1.5 < x1 - x0 < 8 and abs((x1 - x0) - (y1 - y0)) < 1:
            out.append((x0, y0, x1, y1))
    return out


def _mark_drawn_bullets(lines: list[Line], bullets: list[Box]) -> None:
    for ln in lines:
        height = ln.box[3] - ln.box[1]
        for b in bullets:
            if 1 < ln.box[0] - b[2] < 24 and abs((b[1] + b[3]) / 2 - (ln.box[1] + ln.box[3]) / 2) < 0.35 * height:
                if not list_marker(ln.text):
                    ln.frags.insert(0, Frag("• "))
                    ln.box = (b[0], *ln.box[1:])
                break


def _page_lines(data: dict, links: list[tuple[Box, str, str]]) -> list[Line]:
    lines: list[Line] = []
    for bi, block in enumerate(data["blocks"]):
        if block["type"] != 0:
            continue
        for ln in block["lines"]:
            if abs(ln["dir"][1]) > 0.05 or ln["dir"][0] < 0:
                continue  # rotated text: watermarks and margin stamps
            frags, chars, bold, size = [], 0, 0, Counter()
            for sp in ln["spans"]:
                text = sp["text"].replace("\xad", "").replace("\u200b", "").replace("\t", " ")
                if not text:
                    continue
                is_bold = bool(sp["flags"] & 16) or bool(re.search(r"bold|black|heavy", sp["font"], re.I))
                # Word's second-level bullet is the letter "o" in a symbol/monospace font.
                if text.strip() == "o" and not frags and re.search(r"courier|symbol|wingding", sp["font"], re.I):
                    text = text.replace("o", "◦")
                frags += _split_links(Frag(text, is_bold, bool(sp["flags"] & 2)), sp["bbox"], links)
                n = len(text.strip())
                chars += n
                bold += n * is_bold
                size[round(sp["size"] * 2) / 2] += n
            if chars:
                lines.append(Line(tuple(ln["bbox"]), frags, size.most_common(1)[0][0], bold == chars, bi))
    return _join_same_baseline(lines)


def _join_same_baseline(lines: list[Line]) -> list[Line]:
    """MuPDF reports "•" and its text (or words split by wide gaps) as separate lines: glue them."""
    out: list[Line] = []
    for ln in lines:
        p = out[-1] if out else None
        if p is not None:
            height = min(p.box[3] - p.box[1], ln.box[3] - ln.box[1])
            overlap = min(p.box[3], ln.box[3]) - max(p.box[1], ln.box[1])
            gap = ln.box[0] - p.box[2]
            marker = list_marker(p.text + " ") if len(p.text.strip()) <= 4 else None
            only_marker = marker is not None and (not marker[0] or not p.text[marker[0]:].strip())
            if overlap > 0.5 * height and gap > -2 and (only_marker and gap < 60 or (p.block == ln.block and gap < 3 * p.size)):
                space = "" if p.text.endswith(" ") or ln.text.startswith(" ") or gap < 0.15 * p.size else " "
                p.frags = [*p.frags, Frag(space, p.frags[-1].bold, p.frags[-1].italic), *ln.frags]
                p.box, p.block = _union([p.box, ln.box]), ln.block
                p.bold = ln.bold and (p.bold or only_marker)
                p.size = ln.size if only_marker else max(p.size, ln.size)
                continue
        out.append(ln)
    return out


def _running_text(pages: list[list[Line]], heights: list[float]) -> set[tuple[int, int]]:
    """(page, line index) of repeated headers/footers and page numbers."""
    seen: dict[str, set[int]] = {}
    spots: list[tuple[int, int, str]] = []
    for pi, lines in enumerate(pages):
        for li, ln in enumerate(lines):
            if ln.box[3] < heights[pi] * MARGIN or ln.box[1] > heights[pi] * (1 - MARGIN):
                key = re.sub(r"\d+", "#", " ".join(ln.text.split()).lower())
                spots.append((pi, li, key))
                seen.setdefault(key, set()).add(pi)
    need = max(3, len(pages) * 0.5)
    return {(pi, li) for pi, li, key in spots
            if len(seen[key]) >= need or _STAMP.fullmatch(key)
            or (len(pages) > 1 and _PAGE_NO.match(key.replace("#", "1")))}


# ---------------------------------------------------------------------------------------- images
def _page_images(page, data: dict) -> list[tuple[Box, bytes]]:
    """Embedded pictures with their position. Slices of one picture are put back together."""
    found = []
    for b in data["blocks"]:
        if b["type"] != 1:
            continue
        box = tuple(b["bbox"])
        if box[2] - box[0] < MIN_IMAGE_PT or (box[3] - box[1] < MIN_IMAGE_PT and box[2] - box[0] < 100):
            continue
        a, bb, c, d = b["transform"][:4]
        upright = abs(bb) < 1e-3 * abs(a or 1) and abs(c) < 1e-3 * abs(d or 1) and a > 0 and d > 0
        found.append({"boxes": [box], "box": box, "upright": upright, "b": b})
    merged: list[dict] = []
    for im in found:
        for m in merged:
            p, q = m["box"], im["box"]
            same_x = abs(p[0] - q[0]) < 1.5 and abs(p[2] - q[2]) < 1.5 and -1 < q[1] - p[3] < 1
            same_y = abs(p[1] - q[1]) < 1.5 and abs(p[3] - q[3]) < 1.5 and -1 < q[0] - p[2] < 1
            if same_x or same_y:
                m["box"] = _union([p, q])
                m["boxes"].append(q)
                break
        else:
            merged.append(im)
    out = []
    for m in merged:
        box = m["box"]
        if box[3] - box[1] < MIN_IMAGE_PT:
            continue
        if m["upright"] and len(m["boxes"]) == 1:
            data_bytes = _image_bytes(m["b"])
        else:  # rotated, mirrored or sliced: render exactly what the page shows
            scale = min(4.0, max(1.0, m["b"]["width"] / max(1.0, m["boxes"][0][2] - m["boxes"][0][0])))
            data_bytes = page.get_pixmap(clip=pymupdf.Rect(box), matrix=pymupdf.Matrix(scale, scale)).tobytes("png")
        out.append((box, data_bytes))
    return out


def _image_bytes(b: dict) -> bytes:
    data, mask = b["image"], b.get("mask")
    try:
        if mask:
            base = pymupdf.Pixmap(data)
            if base.alpha:
                base = pymupdf.Pixmap(base, 0)
            if base.colorspace and base.colorspace.n > 3:
                base = pymupdf.Pixmap(pymupdf.csRGB, base)
            return pymupdf.Pixmap(base, pymupdf.Pixmap(mask)).tobytes("png")
        if b["ext"] not in ("png", "jpeg", "jpg", "gif"):
            pix = pymupdf.Pixmap(data)
            return (pymupdf.Pixmap(pymupdf.csRGB, pix) if pix.colorspace and pix.colorspace.n > 3 else pix).tobytes("png")
    except Exception:  # keep the original bytes; the image sink validates them
        pass
    return data


# ---------------------------------------------------------------------------------------- tables
def _page_tables(page, lines: list[Line], images: list[tuple[Box, bytes]]) -> list[tuple[Box, list[list[str]]]]:
    out = []
    try:
        tables = page.find_tables().tables
    except Exception:  # table detection is best effort: the text is still extracted line by line
        return out
    for t in tables:
        rows = [[" ".join((c or "").split()) for c in r] for r in t.extract()]
        box = tuple(t.bbox)
        rows = [r for r in rows if any(r)]
        keep = [i for i in range(max((len(r) for r in rows), default=0)) if any(i < len(r) and r[i] for r in rows)]
        rows = [[r[i] if i < len(r) else "" for i in keep] for r in rows]
        filled = sum(bool(c) for r in rows for c in r)
        # A frame around text or screenshots is not a data table.
        if len(rows) < 2 or len(keep) < 2 or filled < 0.4 * len(rows) * len(keep):
            continue
        if filled < 0.75 * len(rows) * len(keep) and any(_inside(b, box) for b, _ in images):
            continue
        out.append((box, [[inline([Frag(c)]) for c in r] for r in rows]))
    return out


# --------------------------------------------------------------------------------- reading order
def _bands(items: list[Item], axis: int) -> list[list[Item]]:
    """Split into groups separated by empty space along an axis (1 = rows, 0 = columns)."""
    out: list[list[Item]] = []
    end = float("-inf")
    for it in sorted(items, key=lambda i: i.box[axis]):
        if out and it.box[axis] < end - 1:
            out[-1].append(it)
        else:
            out.append([it])
        end = max(end, it.box[axis + 2])
    return out


def _columns(items: list[Item], width: float) -> list[list[Item]] | None:
    """Text columns: side-by-side groups with a clear gutter and several lines in each."""
    cols = _bands(items, 0)
    if not 2 <= len(cols) <= 4:
        return None
    boxes = [_union(i.box for i in c) for c in cols]
    for c, b in zip(cols, boxes):
        if len(c) < 3 or b[2] - b[0] < 0.18 * width:
            return None
    if any(b[0] - a[2] < 10 for a, b in zip(boxes, boxes[1:])):
        return None
    return cols


def _order(items: list[Item], width: float) -> list[Item]:
    rows = _bands(items, 1)
    out: list[Item] = []
    i = 0
    while i < len(rows):
        for j in range(len(rows), i, -1):
            group = [it for row in rows[i:j] for it in row]
            cols = _columns(group, width)
            if cols:
                for c in cols:
                    out += _order(c, width)
                i = j
                break
        else:
            out += sorted(rows[i], key=lambda it: (it.box[0], it.box[1])) if len(rows[i]) > 1 else rows[i]
            i += 1
    return out


# ------------------------------------------------------------------------------------- structure
def _heading_sizes(pages: list[list[Line]]) -> tuple[float, list[float]]:
    chars = Counter()
    for lines in pages:
        for ln in lines:
            chars[ln.size] += len(ln.text.strip())
    if not chars:
        return 0.0, []
    body = chars.most_common(1)[0][0]
    total = sum(chars.values())
    # Larger than the body text and used sparingly.
    return body, sorted((s for s, n in chars.items() if s >= body * 1.12 and n < 0.3 * total), reverse=True)


def _heading_level(ln: Line, body: float, sizes: list[float]) -> int | None:
    text = " ".join(ln.text.split())
    if len(text) > 200 or not re.search(r"\w", text):
        return None
    if ln.size in sizes:
        # Nearly equal sizes are one level.
        level, last = 0, None
        for s in sizes:
            if last is None or last - s > 0.5:
                level, last = level + 1, s
            if s == ln.size:
                return min(level, 5)
    if ln.bold and ln.size >= body and len(text) <= 90 and text[-1] not in ".:;,!?)" and not list_marker(text):
        return 6  # bold line in body size: the lowest level, settled later
    return None


def _add_line(st: _State, ln: Line, page: int, body: float, sizes: list[float]) -> None:
    text = ln.text
    prev, last = st.prev, st.blocks[-1] if st.blocks else None
    gap = ln.box[1] - prev.box[3] if prev and st.prev_page == page else None
    close = gap is not None and -prev.size < gap < 0.75 * prev.size
    st.prev, st.prev_page = ln, page
    level = _heading_level(ln, body, sizes)
    if level is not None:
        if isinstance(last, Heading) and last.level == level and close and prev.size == ln.size:
            last.frags += [Frag(" "), *ln.frags]
        else:
            st.blocks.append(Heading(level, list(ln.frags)))
            st.bullets = []
        return

    marker = list_marker(text)
    if (marker and (marker[1] or 0) > 1 and close and isinstance(last, Para) and prev.block == ln.block
            and frag_text(last.frags)[-1:] not in ".!?:;"):
        marker = None  # "… on channel / 7. Only …": a sentence that happens to wrap before a number
    if marker:
        length, number = marker
        x = ln.box[0]
        while st.bullets and x < st.bullets[-1] - 4:
            st.bullets.pop()
        if not st.bullets or x > st.bullets[-1] + 6:
            st.bullets.append(x)
        st.text_x = x + (ln.box[2] - x) * (length / max(1, len(text)))
        st.blocks.append(ListItem(len(st.bullets) - 1, strip_prefix(ln.frags, length) if length else list(ln.frags), number))
        return

    if isinstance(last, (Para, ListItem)) and prev is not None:
        so_far = frag_text(last.frags)
        ends = so_far[-1:] in ".!?:;"
        lower = text.lstrip()[:1].islower()
        same_style = abs(prev.size - ln.size) < 0.6
        if isinstance(last, ListItem):
            joined = same_style and close and (ln.box[0] >= st.bullets[-1] + 4 if st.bullets else True)
        else:
            # A clearly short line that ends a sentence closes its paragraph.
            short = prev.block == ln.block and prev.box[2] < ln.box[2] - 0.25 * (ln.box[2] - ln.box[0])
            joined = same_style and close and not (ends and short) and (prev.block == ln.block or not ends)
        # Sentence running over a page or column break.
        if joined or (same_style and not close and not ends and lower and prev.box[2] > ln.box[0]):
            glue = "" if so_far.endswith("-") and lower else " "
            last.frags += [Frag(glue), *ln.frags]
            return
    if not (st.bullets and ln.box[0] >= st.bullets[-1] + 4):
        st.bullets = []
    st.blocks.append(Para(list(ln.frags)))


def extract_pdf(path: Path, sink: ImageSink) -> Document:
    try:
        pdf = pymupdf.open(str(path), filetype="pdf")
    except Exception:
        raise ExtractionError("CORRUPT", "This PDF is damaged and cannot be opened.") from None
    with pdf:
        if pdf.needs_pass:
            raise ExtractionError("ENCRYPTED", "This PDF is password protected. Remove the password and upload it again.")
        if pdf.page_count == 0:
            raise ExtractionError("CORRUPT", "This PDF has no pages.")
        if pdf.page_count > MAX_PAGES:
            raise ExtractionError("TOO_LARGE", f"This PDF has {pdf.page_count} pages; the limit is {MAX_PAGES}.")
        try:
            return _extract(pdf, sink)
        except ExtractionError:
            raise
        except Exception:
            raise ExtractionError("CORRUPT", "This PDF could not be read. Try exporting it again.") from None


# -------------------------------------------------------------------------------------------- scans
def _is_scan(page, lines: list[Line], images: list[tuple[Box, bytes]]) -> bool:
    text = " ".join(ln.text for ln in lines)
    if not text.strip():
        return bool(images) or len(page.get_drawings()) > 20  # letters drawn as shapes
    unreadable = sum(ch == "\ufffd" or "\ue000" <= ch <= "\uf8ff" for ch in text)
    if unreadable > 0.2 * len(text.replace(" ", "")):
        return True
    area = page.rect.width * page.rect.height
    return len(re.findall(r"\w+", text)) < SCAN_WORDS and any(
        (b[2] - b[0]) * (b[3] - b[1]) >= SCAN_AREA * area for b, _ in images)


def _font_size(text: str, height: float) -> tuple[float, float, float]:
    """(font size, space above, space below) from the height of the visible ink, which depends on the letters."""
    up = bool(re.search(r"[A-Zbdfhklt0-9(|]", text))
    down = bool(re.search(r"[gjpqy,;(|]", text))
    size = height / (0.5 + 0.22 * up + 0.21 * down)
    return size, 0 if up else 0.22 * size, 0 if down else 0.21 * size


def _ocr_lines(found: list[ocr.OcrLine], scale: float) -> list[Line]:
    lines = []
    for ln in found:
        text = " ".join(ln.text.split())
        if not re.search(r"\w", text):
            continue
        text = re.sub(r"^o (?=[A-Z])", "◦ ", text)  # hollow bullet
        x0, y0, x1, y1 = (v * scale for v in ln.box)
        size, above, below = _font_size(text, y1 - y0)
        lines.append(Line((x0, y0 - above, x1, y1 + below), [Frag(text)], size, False, 0))
    return lines


def _settle_sizes(pages: list[list[Line]]) -> None:
    """Measured sizes vary by a few percent: one size for body text, and one for each group of similar headings."""
    sizes = [ln.size for lines in pages for ln in lines for _ in range(max(1, len(ln.text) // 10))]
    if not sizes:
        return
    body = median(sizes)
    level = first = round(2 * body) / 2
    for ln in sorted((ln for lines in pages for ln in lines), key=lambda i: i.size):
        size = ln.size
        if size >= 1.22 * body and size > 1.18 * first:
            level, first = round(2 * size) / 2, size
        ln.size = level


def _scan_tables(lines: list[Line]) -> list[tuple[Box, list[list[str]]]]:
    """OCR returns the cells of a table as separate short lines: three or more rows with aligned cells."""
    rows = [sorted(r, key=lambda i: i.box[0]) for r in _bands([Item(ln.box, line=ln) for ln in lines], 1)]
    out: list[tuple[Box, list[list[str]]]] = []
    group: list[list[Item]] = []
    anchors: list[float] = []

    def close() -> None:
        if len(group) >= 3 and len(anchors) >= 2:
            cells = [["" for _ in anchors] for _ in group]
            for r, row in enumerate(group):
                for it in row:
                    c = min(range(len(anchors)), key=lambda k: abs(anchors[k] - it.box[0]))
                    cells[r][c] = f"{cells[r][c]} {it.line.text}".strip()
            # Two columns of running text also line up.
            if len(anchors) > 2 or median(len(c) for r in cells for c in r) <= 30:
                out.append((_union(it.box for row in group for it in row), [[inline([Frag(c)]) for c in r] for r in cells]))
        group.clear()

    for row in rows:
        near = 1.2 * row[0].line.size
        if group and (len(row) < 2 or row[0].box[1] - max(i.box[3] for i in group[-1]) > 4 * row[0].line.size
                      or any(min(abs(a - i.box[0]) for a in anchors) > near for i in row)):
            close()
        if len(row) >= 2:
            if not group:
                anchors = [i.box[0] for i in row]
            group.append(row)
    close()
    return out


def _read_scans(pdf, scans: list[int], pages: list[list[Line]]) -> str | None:
    """Replace the lines of scanned pages with recognised text. Returns why that was not possible, if so."""
    if len(scans) > MAX_OCR_PAGES:
        raise ExtractionError("TOO_LARGE", f"This PDF has {len(scans)} scanned pages; the limit is {MAX_OCR_PAGES}. Split it "
                                           "into smaller files.")
    try:
        if ocr.engine_name() is None:
            return "no text recognition (OCR) is available on the server"
        found: list[list[Line]] = []
        for at in range(0, len(scans), 10):  # a few at a time: rendered pages are large
            images, scales = [], []
            for pi in scans[at:at + 10]:
                page = pdf[pi]
                dpi = min(ocr.DPI, ocr.MAX_SIDE_PX * 72 / max(page.rect.width, page.rect.height, 1))
                images.append(page.get_pixmap(dpi=max(10, int(dpi)), colorspace=pymupdf.csGRAY).tobytes("png"))
                scales.append(72 / max(10, int(dpi)))
            found += [_ocr_lines(r, s) for r, s in zip(ocr.recognize(images), scales)]
    except ocr.OcrUnavailable:
        return "text recognition (OCR) failed on the server"
    _settle_sizes(found)
    for pi, lines in zip(scans, found):
        if lines:
            pages[pi] = lines
    return None


def _extract(pdf, sink: ImageSink) -> Document:
    pages: list[list[Line]] = []
    heights: list[float] = []
    raw: list[tuple[float, list, list]] = []
    image_pages: Counter = Counter()
    scans: list[int] = []
    for page in pdf:
        data = page.get_text("dict", flags=_FLAGS)
        lines = _page_lines(data, _page_links(page))
        _mark_drawn_bullets(lines, _drawn_bullets(page))
        images = _page_images(page, data)
        pages.append(lines)
        heights.append(page.rect.height)
        raw.append((page.rect.width, images, _page_tables(page, lines, images)))
        image_pages.update({hash(b) for _, b in images})
        if _is_scan(page, lines, images):
            scans.append(page.number)
    n = len(pages)
    digital = {pi: pages[pi] for pi in scans}
    ocr_problem = _read_scans(pdf, scans, pages) if scans else None
    recognised = [pi for pi in scans if pages[pi] is not digital[pi]]
    for pi in recognised:
        raw[pi] = (raw[pi][0], raw[pi][1], _scan_tables(pages[pi]))
    dropped = _running_text(pages, heights)
    body, sizes = _heading_sizes(pages)

    st = _State()
    for pi, (width, images, tables) in enumerate(raw):
        items = [Item(ln.box, line=ln) for li, ln in enumerate(pages[pi])
                 if (pi, li) not in dropped and not any(_inside(ln.box, b) for b, _ in tables)]
        page_scan: list[Item] = []
        for box, data in images:
            if n >= 3 and image_pages[hash(data)] >= max(3, n * 0.5):
                continue  # logo or background repeated on most pages
            name = sink.add(data)
            if not name:
                continue
            if pi in recognised and (box[2] - box[0]) * (box[3] - box[1]) >= SCAN_AREA * width * heights[pi]:
                # Kept after its text, so readers can compare the two.
                page_scan.append(Item(box, block=ImageBlock(name, f"Scan of page {pi + 1}")))
            else:
                items.append(Item(box, block=ImageBlock(name)))
        items += [Item(box, block=Table(rows)) for box, rows in tables]
        for k, it in enumerate([*_order(items, width), *page_scan]):
            if it.line is not None:
                _add_line(st, it.line, pi, body, sizes)
                continue
            last = st.blocks[-1] if st.blocks else None
            if (k == 0 and isinstance(it.block, Table) and isinstance(last, Table)
                    and len(last.rows[0]) == len(it.block.rows[0])):
                # Table continued from the previous page; a repeated header row is dropped.
                last.rows += it.block.rows[1:] if it.block.rows[0] == last.rows[0] else it.block.rows
                continue
            st.blocks.append(it.block)
            st.prev = None
    doc = Document(st.blocks, pages=n, ocr_pages=len(recognised))
    if recognised:
        doc.warnings.append(f"The text of {'page' if len(recognised) == 1 else 'pages'} {_page_list(recognised)} was read from a scan "
                            "(OCR). Check names, numbers and tables in the preview before publishing.")
    if dropped:
        doc.warnings.append("Repeated page headers, footers and page numbers were left out.")
    blank = [pi + 1 for pi, (_, images, _t) in enumerate(raw) if images and not pages[pi]]
    if blank and len(blank) < n:
        why = f": {ocr_problem}" if ocr_problem else ""
        doc.warnings.append(f"Page(s) {_page_list(p - 1 for p in blank)} contain only images. The images are included, but no text "
                            f"could be read from them{why}.")
    elif blank and ocr_problem:
        raise ExtractionError("OCR_UNAVAILABLE", f"This PDF only contains images (it looks scanned), and {ocr_problem}. Upload a "
                                                 "version with selectable text.")
    return doc


def _page_list(pages) -> str:
    numbers = [p + 1 for p in pages]
    return ", ".join(map(str, numbers[:10])) + ("…" if len(numbers) > 10 else "")
