"""Synthetic upload documents (``benchmarks/uploads_v1``) in every supported format.

The files are generated from ``documents.json`` each time, run through the real upload extractor and
become articles exactly as a published upload would. "scan" is a page image at 200 dpi; "scan-poor" is
a tilted, blurred and noisy 130 dpi copy.
"""
from __future__ import annotations

import csv
import io
import json
import random
import zipfile
from datetime import date
from html import escape
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from kb.content.inventory import SourceFile
from kb.content.parser import parse_article
from kb.evaluation.dataset import find_evidence

SUFFIX = {"pdf": "pdf", "scan": "pdf", "scan-poor": "pdf", "docx": "docx", "csv": "csv", "xlsx": "xlsx"}


def load_documents(benchmarks: Path) -> dict:
    return json.loads((benchmarks / "uploads_v1" / "documents.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------------------------ file writers
def write_pdf(doc: dict, path: Path) -> None:
    import pymupdf

    html = [f"<h1>{escape(doc['title'])}</h1>"]
    for kind, value in doc["body"]:
        if kind == "n":
            html.append("<ol>" + "".join(f"<li>{escape(i)}</li>" for i in value) + "</ol>")
        elif kind == "t":
            html.append("<table>" + "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in value) + "</table>")
        else:
            html.append(f"<{'h2' if kind == 'h' else 'p'}>{escape(value)}</{'h2' if kind == 'h' else 'p'}>")
    css = "body{font-family:sans-serif;font-size:11px} h1{font-size:22px} h2{font-size:15px} td{border:1px solid #444;padding:4px}"
    story, buffer = pymupdf.Story("".join(html), user_css=css), io.BytesIO()
    writer, page = pymupdf.DocumentWriter(buffer), pymupdf.paper_rect("a4")
    more = 1
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(page + (56, 56, -56, -56))
        story.draw(device)
        writer.end_page()
    writer.close()
    path.write_bytes(buffer.getvalue())


def scan_pdf(source: Path, path: Path, poor: bool = False) -> None:
    import numpy as np
    import pymupdf
    from PIL import Image, ImageFilter

    noise = np.random.default_rng(20261220)
    out = pymupdf.open()
    with pymupdf.open(source) as pdf:
        for page in pdf:
            pix = page.get_pixmap(dpi=130 if poor else 200, colorspace=pymupdf.csGRAY)
            im = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            if poor:
                im = im.rotate(1.2, resample=Image.Resampling.BICUBIC, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
                im = Image.fromarray(np.clip(np.asarray(im) * 0.85 + 20 + noise.normal(0, 14, (im.height, im.width)), 0, 255).astype("uint8"))
            buffer = io.BytesIO()
            im.save(buffer, "JPEG", quality=45 if poor else 80)
            new = out.new_page(width=page.rect.width, height=page.rect.height)
            new.insert_image(new.rect, stream=buffer.getvalue())
    out.save(path)


def write_docx(doc: dict, path: Path) -> None:
    import docx

    d = docx.Document()
    d.add_heading(doc["title"], 0)
    for kind, value in doc["body"]:
        if kind == "n":
            for item in value:
                d.add_paragraph(item, style="List Number")
        elif kind == "t":
            t = d.add_table(rows=0, cols=len(value[0]))
            for r in value:
                for cell, text in zip(t.add_row().cells, r):
                    cell.text = text
        elif kind == "h":
            d.add_heading(value, 1)
        else:
            d.add_paragraph(value)
    d.save(path)


def write_csv(rows: list[list[str]], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)


def column_name(i: int) -> str:
    return (column_name(i // 26 - 1) if i >= 26 else "") + chr(65 + i % 26)


def write_xlsx(sheets: list[dict], path: Path) -> None:
    """A small workbook the way Excel stores it: shared strings, date serials, percentages and merged cells."""
    strings: dict[str, int] = {}
    parts = {}
    for n, sheet in enumerate(sheets, 1):
        rows, merges, start = [], [], None
        for r, row in enumerate(sheet["rows"], 1):
            if row[0]:
                start = r
            elif r == len(sheet["rows"]) or sheet["rows"][r][0]:
                merges.append(f"A{start}:A{r}")
            cells = []
            for c, v in enumerate(row):
                ref = f"{column_name(c)}{r}"
                if isinstance(v, str) and len(v) == 10 and v[:4].isdigit() and v[4] == "-":
                    cells.append(f'<c r="{ref}" s="1"><v>{(date.fromisoformat(v) - date(1899, 12, 30)).days}</v></c>')
                elif isinstance(v, str):
                    cells.append(f'<c r="{ref}" t="s"><v>{strings.setdefault(v, len(strings))}</v></c>' if v else f'<c r="{ref}"/>')
                else:
                    cells.append(f'<c r="{ref}"{" s=" + chr(34) + "2" + chr(34) if isinstance(v, float) else ""}><v>{v}</v></c>')
            rows.append(f'<row r="{r}">{"".join(cells)}</row>')
        merged = f'<mergeCells>{"".join(f"<mergeCell ref={chr(34)}{m}{chr(34)}/>" for m in merges)}</mergeCells>' if merges else ""
        parts[f"xl/worksheets/sheet{n}.xml"] = f"<sheetData>{''.join(rows)}</sheetData>{merged}"
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", f'<workbook {ns} xmlns:r="{rel}"><sheets>' + "".join(
            f'<sheet name="{xml_escape(s["name"])}" sheetId="{n}" r:id="rId{n}"/>' for n, s in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
            f'<Relationship Id="rId{n}" Type="{rel}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1)) + "</Relationships>")
        z.writestr("xl/styles.xml", f'<styleSheet {ns}><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="9"/></cellXfs></styleSheet>')
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>" + "".join(f"<si><t>{xml_escape(s)}</t></si>" for s in strings) + "</sst>")
        for name, body in parts.items():
            z.writestr(name, f"<worksheet {ns}>{body}</worksheet>")


def write_file(doc: dict, fmt: str, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{doc['id']}-{fmt}.{SUFFIX[fmt]}"
    if fmt == "pdf":
        write_pdf(doc, path)
    elif fmt.startswith("scan"):
        write_pdf(doc, digital := folder / f"{doc['id']}-digital.pdf")
        scan_pdf(digital, path, poor=fmt == "scan-poor")
        digital.unlink()
    elif fmt == "docx":
        write_docx(doc, path)
    elif fmt == "csv":
        write_csv(doc["rows"], path)
    else:
        write_xlsx(doc["sheets"], path)
    return path


# ---------------------------------------------------------------------------------- file -> article
def to_article(doc: dict, fmt: str, folder: Path) -> tuple[SourceFile, dict]:
    """The article an upload of this file would publish, plus the extractor's statistics."""
    from kb.uploads.extract import run_isolated
    from kb.uploads.manager import UploadManager

    path = write_file(doc, fmt, folder)
    out = folder / f"{doc['id']}-{fmt}"
    out.mkdir(exist_ok=True)
    aid = "manual_" + random.Random(doc["id"]).randbytes(6).hex()
    found = run_isolated(path, SUFFIX[fmt], out, f"images/{aid}")
    draft = {"articleId": aid, "fileName": path.name, "sha256": "0" * 64, "markdown": found["markdown"]}
    parsed = parse_article(UploadManager._render(draft, doc["title"], "Uploads", "Uploads"))
    return SourceFile(article_id=aid, rel_path=f"Uploads/{path.name}.md", title=doc["title"], parent_category="Uploads",
                      category="Uploads", category_path=["Uploads"], source_url=None, content_sha256=parsed.content_sha256,
                      bytes=len(parsed.raw_markdown), parsed=parsed), found


def cases_for(doc: dict, fmt: str, article: SourceFile) -> list[dict]:
    """Queries of one document. ``evidence`` is empty when the extracted text does not contain the answer."""
    out = []
    for i, q in enumerate(doc["queries"]):
        span = find_evidence(article.parsed.normalized_markdown, q["ev"])
        out.append({"query_id": f"{doc['id']}-{fmt}-{i}", "query": q["q"], "query_type": fmt, "answerable": True, "split": "dev",
                    "module": doc["id"], "relevant": {article.article_id: 2}, "evidence_text": q["ev"],
                    "evidence": [{"article_id": article.article_id, "text": q["ev"], "char_start": span[0],
                                  "char_end": span[1]}] if span else []})
    return out
