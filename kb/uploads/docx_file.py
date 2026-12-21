"""DOCX -> document blocks with python-docx, in document order.

Reads the body XML through python-docx (parts, styles, numbering, relationships) so headings, lists,
tables, hyperlinks and inline pictures keep their place. Nothing external is fetched.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import docx
from docx.oxml.ns import qn

from kb.uploads.document import (Block, Document, ExtractionError, Frag, Heading, ImageBlock, ImageSink, ListItem, Para,
                                 Table, frag_text, image_md, inline, list_marker, strip_prefix)

MAX_UNZIPPED = 400 * 1024 * 1024
MAX_PARTS = 5000
_EMBED = qn("r:embed")
_LINK = qn("r:link")
_V_IMAGE = "{urn:schemas-microsoft-com:vml}imagedata"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_M_TEXT = "{http://schemas.openxmlformats.org/officeDocument/2006/math}t"


def check_archive(path: Path) -> None:
    """Refuse broken files and zip bombs before anything is unpacked."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            names = {i.filename for i in infos}
    except (zipfile.BadZipFile, OSError, ValueError):
        raise ExtractionError("CORRUPT", "This DOCX file is damaged and cannot be opened.") from None
    if "word/document.xml" not in names and "[Content_Types].xml" not in names:
        raise ExtractionError("CORRUPT", "This file is not a Word document.")
    if len(infos) > MAX_PARTS or sum(i.file_size for i in infos) > MAX_UNZIPPED:
        raise ExtractionError("TOO_LARGE", "This DOCX file is too large when unpacked.")


class _Reader:
    def __init__(self, document, sink: ImageSink, image_prefix: str):
        self.doc = document
        self.part = document.part
        self.sink = sink
        self.prefix = image_prefix
        self.styles = {s.style_id: s for s in document.styles}
        self.default_style = next((s for s in document.styles if s.type == 1 and
                                   s.element.get(qn("w:default")) in ("1", "true")), None)
        self.counters: dict[str, dict[int, int]] = {}
        self.title: str | None = None
        self.linked_images = 0
        self._load_numbering()

    # ------------------------------------------------------------------------------ numbering
    def _load_numbering(self) -> None:
        self.num_abstract: dict[str, str] = {}
        self.levels: dict[tuple[str, int], tuple[str, int]] = {}  # (abstract, ilvl) -> (format, start)
        self.overrides: dict[tuple[str, int], int] = {}
        try:
            root = self.part.numbering_part.element
        except (KeyError, NotImplementedError, AttributeError):
            return
        for a in root.findall(qn("w:abstractNum")):
            for lvl in a.findall(qn("w:lvl")):
                fmt, start = lvl.find(qn("w:numFmt")), lvl.find(qn("w:start"))
                self.levels[(a.get(qn("w:abstractNumId")), int(lvl.get(qn("w:ilvl"), "0")))] = (
                    fmt.get(qn("w:val")) if fmt is not None else "decimal",
                    int(start.get(qn("w:val"), "1")) if start is not None else 1)
        for n in root.findall(qn("w:num")):
            num_id, ref = n.get(qn("w:numId")), n.find(qn("w:abstractNumId"))
            if ref is not None:
                self.num_abstract[num_id] = ref.get(qn("w:val"))
            for o in n.findall(qn("w:lvlOverride")):
                s = o.find(qn("w:startOverride"))
                if s is not None:
                    self.overrides[(num_id, int(o.get(qn("w:ilvl"), "0")))] = int(s.get(qn("w:val"), "1"))

    def _style_chain(self, p):
        ppr = p.find(qn("w:pPr"))
        ref = ppr.find(qn("w:pStyle")) if ppr is not None else None
        style = self.styles.get(ref.get(qn("w:val"))) if ref is not None else self.default_style
        seen = 0
        while style is not None and seen < 20:
            yield style
            style, seen = style.base_style, seen + 1

    def _ppr_values(self, p, tag: str):
        """The property element set on the paragraph itself, else on its style or that style's parents."""
        ppr = p.find(qn("w:pPr"))
        if ppr is not None and (el := ppr.find(qn(tag))) is not None:
            yield el
        for style in self._style_chain(p):
            sp = style.element.find(qn("w:pPr"))
            if sp is not None and (el := sp.find(qn(tag))) is not None:
                yield el

    def _list_info(self, p) -> tuple[int, int | None] | None:
        """(level, number or None for a bullet) when the paragraph is in a Word list."""
        num_id = ilvl = None
        for el in self._ppr_values(p, "w:numPr"):
            n, lv = el.find(qn("w:numId")), el.find(qn("w:ilvl"))
            if num_id is None and n is not None:
                num_id = n.get(qn("w:val"))
            if ilvl is None and lv is not None:
                ilvl = int(lv.get(qn("w:val"), "0"))
        if not num_id or num_id == "0":
            return None
        level = ilvl or 0
        fmt, start = self.levels.get((self.num_abstract.get(num_id, ""), level), ("bullet", 1))
        # "List Bullet 2" / "List Number 3" nest by style, with their own level-0 numbering.
        nested = next((int(m.group(1)) - 1 for s in self._style_chain(p)
                       if (m := re.fullmatch(r"list (?:bullet|number) (\d)", (s.name or "").lower()))), 0)
        if fmt in ("bullet", "none"):
            return level + nested, None
        counts = self.counters.setdefault(num_id, {})
        start = self.overrides.get((num_id, level), start)
        counts[level] = counts[level] + 1 if level in counts else start
        for deeper in [k for k in counts if k > level]:
            del counts[deeper]
        return level + nested, counts[level]

    def _heading_level(self, p) -> int | None:
        """0 = document title, 1-6 = heading, None = body text."""
        for style in self._style_chain(p):
            name = (style.name or "").strip().lower()
            if name == "title":
                return 0
            if m := re.fullmatch(r"heading (\d)", name):
                return min(6, int(m.group(1)))
        for el in self._ppr_values(p, "w:outlineLvl"):
            lv = int(el.get(qn("w:val"), "9"))
            return min(6, lv + 1) if lv < 9 else None
        return None

    # ----------------------------------------------------------------------------------- runs
    @staticmethod
    def _on(rpr, tag: str) -> bool:
        el = rpr.find(qn(tag)) if rpr is not None else None
        return el is not None and el.get(qn("w:val"), "1") not in ("0", "false", "none")

    def _picture(self, node) -> list:
        """Pictures inside one drawing/pict element, as image blocks."""
        out = []
        descr = next((d.get("descr") or "" for d in node.iter(qn("wp:docPr"))), "")
        for el in node.iter(qn("a:blip"), _V_IMAGE):
            box = next(el.iterancestors(qn("w:txbxContent")), None)
            if box is not None and node in box.iterancestors():
                continue  # belongs to a text box, which is read separately
            rid = el.get(_EMBED) or (el.get(qn("r:id")) if el.tag == _V_IMAGE else None)
            if not rid:
                self.linked_images += bool(el.get(_LINK))
                continue
            rel = self.part.rels.get(rid)
            if rel is None or rel.is_external:
                self.linked_images += 1
                continue
            # Honour Word's crop: what the author cut away must not reappear.
            src = el.getparent().find(qn("a:srcRect")) if el.tag != _V_IMAGE else None
            crop = tuple(max(0.0, int(src.get(k, "0")) / 100000) for k in "ltrb") if src is not None else None
            name = self.sink.add(rel.target_part.blob, crop if crop and any(crop) else None)
            if name:
                out.append(ImageBlock(name, descr))
        return out

    def _walk(self, node, href=None):
        """Yield Frag and block items (pictures, text boxes) of a paragraph in reading order."""
        for el in node:
            tag = el.tag
            if tag in (qn("w:del"), qn("w:moveFrom"), qn("w:pPr"), qn("w:rPr")) or not isinstance(tag, str):
                continue
            if tag == qn("w:hyperlink"):
                rel = self.part.rels.get(el.get(qn("r:id"), ""))
                yield from self._walk(el, rel.target_ref if rel is not None and rel.is_external else None)
            elif tag == qn("w:r"):
                yield from self._run(el, href)
            elif tag == _M_TEXT:
                yield Frag(el.text or "")
            else:  # w:ins, w:smartTag, w:sdt, w:fldSimple, m:oMath ...
                yield from self._walk(el, href)

    def _run(self, r, href):
        rpr = r.find(qn("w:rPr"))
        if self._on(rpr, "w:vanish"):
            return
        bold, italic = self._on(rpr, "w:b"), self._on(rpr, "w:i")
        for el in r:
            if el.tag == qn("w:t"):
                yield Frag(el.text or "", bold, italic, href)
            elif el.tag in (qn("w:tab"), qn("w:ptab")):
                yield Frag(" ", bold, italic, href)
            elif el.tag == qn("w:noBreakHyphen"):
                yield Frag("-", bold, italic, href)
            elif el.tag == qn("w:cr") or (el.tag == qn("w:br") and el.get(qn("w:type")) in (None, "textWrapping")):
                yield Frag("\n", bold, italic, href)
            elif el.tag in (qn("w:drawing"), qn("w:pict"), qn("w:object")):
                yield from self._drawing(el)
            elif el.tag == _MC + "AlternateContent":
                choice = el.find(_MC + "Choice")
                branch = choice if choice is not None else el.find(_MC + "Fallback")
                if branch is not None:
                    yield from self._drawing(branch)

    def _drawing(self, el):
        yield from self._picture(el)
        for box in el.iter(qn("w:txbxContent")):
            yield from self.blocks(box)

    # ---------------------------------------------------------------------------------- blocks
    def blocks(self, container) -> list[Block]:
        out: list[Block] = []
        for el in container:
            if el.tag == qn("w:p"):
                out += self._paragraph(el)
            elif el.tag == qn("w:tbl"):
                out += self._table(el)
            elif el.tag == qn("w:sdt"):
                # A generated table of contents repeats the headings with page numbers: leave it out.
                gallery = next(el.iter(qn("w:docPartGallery")), None)
                content = el.find(qn("w:sdtContent"))
                if content is not None and (gallery is None or gallery.get(qn("w:val")) != "Table of Contents"):
                    out += self.blocks(content)
            elif el.tag in (qn("w:ins"), qn("w:moveTo"), qn("w:customXml"), qn("w:smartTag")):
                out += self.blocks(el)
        return out

    def _paragraph(self, p) -> list[Block]:
        if any(re.fullmatch(r"toc( heading| \d)", (s.name or "").lower()) for s in self._style_chain(p)):
            return []
        level, item = self._heading_level(p), self._list_info(p)
        pieces: list = [[]]
        for part in self._walk(p):
            if isinstance(part, Frag):
                pieces[-1].append(part)
            else:
                pieces += [part, []]
        out: list[Block] = []
        first = True
        for piece in pieces:
            if not isinstance(piece, list):
                out.append(piece)
                continue
            text = "".join(f.text for f in piece)
            if not text.strip():
                continue
            if level == 0 and self.title is None:
                self.title = frag_text(piece)
            elif level is not None:
                out.append(Heading(max(1, level), piece))
            elif item and first:
                out.append(ListItem(item[0], piece, item[1]))
            elif first and (marker := list_marker(text)) and "\n" not in text.strip():
                out.append(ListItem(0, strip_prefix(piece, marker[0]), marker[1]))
            else:
                out.append(Para(piece))
            first = False
        return out

    def _table(self, tbl) -> list[Block]:
        grid: list[list[list[Block]]] = []
        for tr in tbl.iter(qn("w:tr")):
            if next(a for a in tr.iterancestors(qn("w:tbl"))) is not tbl:
                continue  # row of a nested table: handled with its cell
            row: list[list[Block]] = []
            for tc in tr.iter(qn("w:tc")):
                if next(a for a in tc.iterancestors(qn("w:tr"))) is not tr:
                    continue
                pr = tc.find(qn("w:tcPr"))
                span = pr.find(qn("w:gridSpan")) if pr is not None else None
                merge = pr.find(qn("w:vMerge")) if pr is not None else None
                continued = merge is not None and merge.get(qn("w:val"), "continue") == "continue"
                row.append([] if continued else self.blocks(tc))
                row += [[]] * (int(span.get(qn("w:val"), "1")) - 1 if span is not None else 0)
            if any(row):
                grid.append(row)
        if not grid:
            return []
        if len(grid) == 1 or max(len(r) for r in grid) == 1:
            return [b for row in grid for cell in row for b in cell]  # layout box, not a data table
        return [Table([[self._cell(c) for c in row] for row in grid])]

    def _cell(self, blocks: list[Block]) -> str:
        parts = []
        for b in blocks:
            if isinstance(b, ImageBlock):
                parts.append(image_md(b.name, b.alt, self.prefix))
            elif isinstance(b, Table):
                parts += [c for row in b.rows for c in row if c]
            elif isinstance(b, ListItem):
                parts.append((f"{b.number}. " if b.number is not None else "• ") + inline(b.frags))
            else:
                parts.append(inline(b.frags))
        return " ".join(parts)


def _promote_bold_lines(blocks: list[Block]) -> None:
    """Documents written without heading styles: short all-bold paragraphs act as headings."""
    if any(isinstance(b, Heading) for b in blocks):
        return
    for i, b in enumerate(blocks[:-1]):
        if isinstance(b, Para):
            text = frag_text(b.frags)
            if (text and len(text) <= 90 and text[-1] not in ".:;,!" and all(f.bold for f in b.frags if f.text.strip())
                    and not (isinstance(blocks[i + 1], Para) and all(f.bold for f in blocks[i + 1].frags if f.text.strip()))):
                blocks[i] = Heading(1, b.frags)


def extract_docx(path: Path, sink: ImageSink, image_prefix: str) -> Document:
    check_archive(path)
    try:
        document = docx.Document(str(path))
        reader = _Reader(document, sink, image_prefix)
        blocks = reader.blocks(document.element.body)
    except ExtractionError:
        raise
    except Exception:
        raise ExtractionError("CORRUPT", "This DOCX file is damaged or is not a standard Word document.") from None
    _promote_bold_lines(blocks)
    result = Document(blocks, title=reader.title)
    if reader.linked_images:
        result.warnings.append(f"{reader.linked_images} image(s) are linked from outside the document and were not included.")
    if next(document.element.body.iter(qn("w:footnoteReference"), qn("w:endnoteReference")), None) is not None:
        result.warnings.append("Footnotes and endnotes are not included.")
    return result
