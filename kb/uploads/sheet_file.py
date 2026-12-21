"""CSV and Excel (.xlsx/.xlsm) -> document blocks, with the standard library only.

Every sheet becomes a heading plus tables. Formulas keep the result Excel stored; macros are never run
and nothing external is opened. A table that will not fit in one search chunk gets a heading that names
its columns: the chunker puts headings into every chunk, so rows far down keep their column names.
"""
from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

from kb.content.tokens import WordPieceApproxCounter
from kb.uploads.document import Block, Document, ExtractionError, Frag, Heading, Para, Table, inline

MAX_ROWS = 5000  # over all sheets
MAX_COLS = 60
MAX_PARTS = 5000
MAX_UNZIPPED = 400 * 1024 * 1024
ONE_CHUNK_TOKENS = 150
COLUMN_NAME_TOKENS = 26  # the chunker allows 48 tokens for title and headings together
DELIMITERS = ",;\t|"

Row = list[str]
_COUNT = WordPieceApproxCounter().count
_NUMERIC = re.compile(r"[-+(]?\s?[₹$€£]?\s?\d[\d.,:/ T-]*\s?%?\)?")


def _too_large() -> ExtractionError:
    return ExtractionError("TOO_LARGE", f"This file has more than {MAX_ROWS:,} rows or {MAX_COLS} columns. Split it into "
                                        "smaller files.")


# ---------------------------------------------------------------------------------- rows -> blocks
def _para(text: str) -> Para:
    return Para([Frag(text)])


def _is_number(text: str) -> bool:
    return bool(_NUMERIC.fullmatch(text))


def _column_heading(header: Row) -> str:
    names, used = [], 0
    for name in header:
        used += _COUNT(name) + 1
        if used > COLUMN_NAME_TOKENS:
            names.append("…")
            break
        names.append(name)
    return "Columns: " + ", ".join(names)


def _table(rows: list[Row], level: int) -> list[Block]:
    header = [c or f"Column {i}" for i, c in enumerate(rows[0], 1)]
    rows = [header, *rows[1:]]
    out: list[Block] = []
    if sum(_COUNT(c) + 1 for r in rows for c in r) > ONE_CHUNK_TOKENS:
        out.append(Heading(level, [Frag(_column_heading(header))]))
    return [*out, Table([[inline([Frag(c)]) for c in r] for r in rows])]


def rows_to_blocks(rows: list[Row], level: int = 2) -> list[Block]:
    """Blank rows separate tables; a row with a single filled cell above or below a table is a caption or note."""
    regions: list[list[Row]] = [[]]
    for r in rows:
        if any(r):
            regions[-1].append(r)
        elif regions[-1]:
            regions.append([])
    tables: list[dict] = []  # {"before": notes, "cols": used columns, "rows": rows, "after": notes}
    for region in filter(None, regions):
        top, bottom = 0, len(region)
        while top < bottom and sum(map(bool, region[top])) == 1:
            top += 1
        while bottom > top and sum(map(bool, region[bottom - 1])) == 1 and not _is_number("".join(region[bottom - 1])):
            bottom -= 1
        body = region[top:bottom]
        cols = [i for i in range(max((len(r) for r in body), default=0)) if any(i < len(r) and r[i] for r in body)]
        body = [[r[i] if i < len(r) else "" for i in cols] for r in body]
        notes = lambda part: ["".join(r) for r in part]  # noqa: E731
        prev = tables[-1] if tables else None
        # A blank line inside a list: same columns, and the first row already holds values instead of names.
        if (prev and body and not top and not prev["after"] and prev["cols"] == cols
                and any(_is_number(c) and _is_number(p) for c, p in zip(body[0], prev["rows"][-1]))
                and not any(_is_number(c) for c in prev["rows"][0])):
            prev["rows"] += body
            prev["after"] = notes(region[bottom:])
        else:
            tables.append({"before": notes(region[:top]), "cols": cols, "rows": body, "after": notes(region[bottom:])})
    out: list[Block] = []
    for t in tables:
        out += [_para(n) for n in t["before"]]
        if len(t["rows"]) == 1:
            out.append(_para(" – ".join(filter(None, t["rows"][0]))))
        elif t["rows"]:
            out += _table(t["rows"], level)
        out += [_para(n) for n in t["after"]]
    return out


# --------------------------------------------------------------------------------------------- CSV
def decode_text(data: bytes) -> tuple[str, bool]:
    """(text, certain). UTF-8 and UTF-16 with a byte order mark are certain; anything else is read as Windows-1252."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), True
    try:
        return data.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace"), False


def _delimiter(text: str) -> str:
    """The separator that gives the most columns on most of the first lines."""
    def score(d: str) -> tuple[float, int]:
        widths = []
        for row in csv.reader(io.StringIO(text), delimiter=d):
            if any(row):
                widths.append(len(row))
            if len(widths) >= 50:
                break
        common = max(set(widths), key=lambda w: (widths.count(w), w)) if widths else 1
        return (widths.count(common) / len(widths) if common > 1 else 0.0, common)

    return max(DELIMITERS, key=score)


def extract_csv(path: Path) -> Document:
    try:
        text, certain = decode_text(path.read_bytes())
        delimiter = None
        if m := re.match(r"sep=(.)\r?\n", text):  # written by Excel
            delimiter, text = m.group(1), text[m.end():]
        rows = []
        for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter or _delimiter(text)):
            rows.append([" ".join(c.split()) for c in row])
            if len(rows) > MAX_ROWS or len(row) > MAX_COLS and any(row[MAX_COLS:]):
                raise _too_large()
    except (csv.Error, UnicodeDecodeError):
        raise ExtractionError("CORRUPT", "This CSV file could not be read. Save it again as CSV (UTF-8).") from None
    doc = Document(rows_to_blocks(rows), title="")  # no title inside: the file name is suggested
    if not certain:
        doc.warnings.append("The file is not in UTF-8. Check that accents and symbols look right, or save it as CSV UTF-8.")
    return doc


# ------------------------------------------------------------------------------------------- Excel
def _local(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def _attr(el, name: str) -> str | None:
    return next((v for k, v in el.attrib.items() if k.rsplit("}", 1)[-1] == name), None)


def _column(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _text(el) -> str:
    """Text of a shared or inline string, without phonetic hints."""
    return "".join((c.text or "") if _local(c) == "t" else _text(c) for c in el if _local(c) in ("t", "r"))


def _number_format(code: str) -> str:
    code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]|_.', "", code.split(";")[0]).lower()
    if "%" in code:
        return "percent"
    if code in ("general", "@"):
        return "number"
    return ("date" if re.search(r"[yd]", code) else "") + ("time" if re.search(r"[hs]", code) else "") or \
        ("date" if "mmm" in code else "number")


_BUILTIN = {**dict.fromkeys((9, 10), "percent"), **dict.fromkeys((14, 15, 16, 17), "date"),
            **dict.fromkeys((18, 19, 20, 21, 45, 46, 47), "time"), 22: "datetime"}


def format_number(raw: str, kind: str, date1904: bool = False) -> str:
    value = float(raw)
    if kind == "percent":
        return f"{value * 100:.10g}%"
    if kind != "number" and 0 <= value < 2958466:
        moment = datetime(1904, 1, 1) if date1904 else datetime(1899, 12, 30)
        moment += timedelta(seconds=round(value * 86400))
        time = f"{moment:%H:%M:%S}".removesuffix(":00")
        if kind == "time":
            return time if value < 1 else f"{value * 24:.10g} h"
        return f"{moment:%Y-%m-%d}" + (f" {time}" if kind == "datetime" and value % 1 else "")
    return f"{value:.15g}" if abs(value) < 1e15 else raw


class _Workbook:
    def __init__(self, z: zipfile.ZipFile):
        self.z = z
        self.names = set(z.namelist())
        root = self._xml("xl/workbook.xml")
        rels = self._rels("xl/workbook.xml")
        self.date1904 = any(_local(e) == "workbookPr" and e.get("date1904") in ("1", "true") for e in root.iter())
        self.sheets = [(e.get("name") or "Sheet", rels.get(_attr(e, "id") or "", ""), e.get("state", "visible") == "visible")
                       for e in root.iter() if _local(e) == "sheet"]
        strings = next((n for n in self.names if n.lower() == "xl/sharedstrings.xml"), None)
        self.strings = [_text(si) for si in self._xml(strings) if _local(si) == "si"] if strings else []
        self.formats = self._formats() if "xl/styles.xml" in self.names else []
        self.rows_read = 0
        self.hidden = self.uncalculated = self.drawings = 0

    def _bytes(self, name: str) -> bytes:
        data = self.z.read(name)
        if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
            raise ExtractionError("CORRUPT", "This Excel file could not be read.")
        return data

    def _xml(self, name: str):
        return ET.fromstring(self._bytes(name))

    def _rels(self, part: str) -> dict[str, str]:
        folder, file = posixpath.split(part)
        name = f"{folder}/_rels/{file}.rels"
        if name not in self.names:
            return {}
        return {e.get("Id", ""): posixpath.normpath(posixpath.join("/" + folder, e.get("Target", ""))).lstrip("/")
                for e in self._xml(name) if e.get("TargetMode") != "External"}

    def _formats(self) -> list[str]:
        root = self._xml("xl/styles.xml")
        custom = {e.get("numFmtId"): _number_format(e.get("formatCode", "")) for e in root.iter() if _local(e) == "numFmt"}
        xfs = next((e for e in root if _local(e) == "cellXfs"), ())
        return [custom.get(x.get("numFmtId")) or _BUILTIN.get(int(x.get("numFmtId") or 0), "number") for x in xfs]

    def _value(self, cell) -> str:
        kind = cell.get("t", "n")
        parts = {_local(c): c for c in cell}
        if kind == "inlineStr":
            return _text(parts["is"]) if "is" in parts else ""
        raw = parts["v"].text if "v" in parts else None
        if raw is None:
            self.uncalculated += "f" in parts
            return ""
        if kind == "s":
            return self.strings[int(raw)]
        if kind == "b":
            return "TRUE" if raw == "1" else "FALSE"
        if kind == "d":
            return raw.replace("T00:00:00", "").replace("T", " ")
        if kind != "n":
            return raw  # formula text or an error such as #N/A
        style = int(cell.get("s") or 0)
        return format_number(raw, self.formats[style] if style < len(self.formats) else "number", self.date1904)

    def rows(self, part: str) -> list[Row]:
        rows: dict[int, Row] = {}
        hidden_cols: set[int] = set()
        merges: list[str] = []
        number = -1
        for _, el in ET.iterparse(io.BytesIO(self._bytes(part))):
            tag = _local(el)
            if tag == "col" and el.get("hidden") in ("1", "true"):
                hidden_cols.update(range(int(el.get("min")) - 1, min(int(el.get("max")), 16384)))
            elif tag == "mergeCell":
                merges.append(el.get("ref", ""))
            elif tag == "drawing":
                self.drawings += 1
            elif tag == "row":
                number = int(el.get("r") or number + 2) - 1
                cells: Row = []
                at = -1
                for c in el:
                    if _local(c) != "c":
                        continue
                    at = _column(c.get("r")) if c.get("r") else at + 1
                    value = " ".join(self._value(c).split())
                    if not value:
                        continue
                    if at in hidden_cols:
                        self.hidden += 1
                        continue
                    if at >= 16384:
                        raise ExtractionError("CORRUPT", "This Excel file could not be read.")
                    cells += [""] * (at + 1 - len(cells))
                    cells[at] = value
                if cells and el.get("hidden") in ("1", "true"):
                    self.hidden += 1
                elif cells:
                    rows[number] = cells
                    self.rows_read += 1
                    if self.rows_read > MAX_ROWS or sum(map(bool, cells)) > MAX_COLS:
                        raise _too_large()
                el.clear()
        for ref in merges:  # a label merged over several rows belongs to each of them
            m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref)
            if m and m[1] == m[3]:
                col, first, last = _column(m[1]), int(m[2]) - 1, int(m[4]) - 1
                source = rows.get(first, [])
                for r in range(first + 1, last + 1) if col < len(source) else ():
                    if r in rows:
                        rows[r] += [""] * (col + 1 - len(rows[r]))
                        rows[r][col] = rows[r][col] or source[col]
        out: list[Row] = []
        last = None
        for n in sorted(rows):
            if last is not None and n > last + 1:
                out.append([])
            out.append(rows[n])
            last = n
        return out


def extract_xlsx(path: Path) -> Document:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if "xl/workbook.xml" not in z.namelist():
                if any(n.endswith("workbook.bin") for n in z.namelist()):
                    raise ExtractionError("CORRUPT", "Binary Excel files (.xlsb) cannot be read. Save the file as .xlsx.")
                raise ExtractionError("CORRUPT", "This file is not an Excel workbook.")
            if len(infos) > MAX_PARTS or sum(i.file_size for i in infos) > MAX_UNZIPPED:
                raise ExtractionError("TOO_LARGE", "This Excel file is too large when unpacked.")
            book = _Workbook(z)
            visible = [(name, part) for name, part, shown in book.sheets if shown and part.startswith("xl/worksheets/")]
            named = len(visible) > 1 or any(not re.fullmatch(r"sheet\s?\d*", name, re.I) for name, _ in visible)
            blocks: list[Block] = []
            for name, part in visible:
                found = rows_to_blocks(book.rows(part), level=2)
                if found and named:
                    blocks.append(Heading(1, [Frag(name)]))
                blocks += found
    except ExtractionError:
        raise
    except Exception:  # any malformed part: the message is for the person who uploaded the file
        raise ExtractionError("CORRUPT", "This Excel file could not be read. Save it again in Excel as .xlsx.") from None
    doc = Document(blocks, title="")
    if hidden := sum(not shown for *_, shown in book.sheets):
        doc.warnings.append(f"{hidden} hidden sheet(s) left out.")
    if book.hidden:
        doc.warnings.append("Hidden or filtered rows and columns were left out.")
    if book.uncalculated:
        doc.warnings.append(f"{book.uncalculated} formula(s) have no saved result and are empty. Open and save the file in Excel "
                            "to fill them.")
    if book.drawings:
        doc.warnings.append("Charts and pictures in the workbook were left out.")
    return doc
