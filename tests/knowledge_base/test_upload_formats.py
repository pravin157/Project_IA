"""Uploads of CSV and Excel files and OCR of scanned PDFs. All documents are synthetic."""
from __future__ import annotations

import dataclasses
import io
import json
import sys
import zipfile

import numpy as np
import pymupdf
import pytest
from PIL import Image

from kb.evaluation.upload_set import SUFFIX, cases_for, load_documents, to_article, write_file, write_xlsx
from kb.uploads import ocr
from kb.uploads import sheet_file as S
from kb.uploads.document import ExtractionError, Heading, Para, Table
from kb.uploads.extract import extract
from kb.uploads.manager import UploadError, check_file

from .conftest import FakeEmbedder
from .test_uploads import LEAD, LOREM, make_manager, make_scan, up_settings, wait  # noqa: F401

PREFIX = "images/manual_x"
needs_ocr = pytest.mark.skipif(ocr.engine_name() is None, reason="no OCR engine on this computer")


def run(path, tmp_path, kind=None):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return extract(path, kind or path.suffix[1:], out, PREFIX)


def csv_file(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "a.csv"
    path.write_bytes(text if isinstance(text, bytes) else text.encode(encoding))
    return path


# --------------------------------------------------------------------------------------------------- CSV
SMALL = "Item,Unit,Note\nCement,bag,\"stored dry, off the floor\"\nGravel,tonne,a|b *washed*\nSand,tonne,river\n"
SMALL_MD = ("| Item | Unit | Note |\n| --- | --- | --- |\n| Cement | bag | stored dry, off the floor |\n"
            "| Gravel | tonne | a\\|b \\*washed\\* |\n| Sand | tonne | river |")


def test_csv_becomes_a_table(tmp_path):
    r = run(csv_file(tmp_path, SMALL), tmp_path)
    assert r["markdown"] == SMALL_MD
    assert r["title"] == "" and r["warnings"] == [] and r["stats"]["tables"] == 1


@pytest.mark.parametrize("text, encoding", [
    (SMALL, "utf-8-sig"), (SMALL, "utf-16"), (SMALL.replace("\n", "\r\n"), "utf-8"),
    ("sep=;\n" + SMALL.replace(",", ";").replace("dry;", "dry,"), "utf-8"),
    (SMALL.replace(",", "\t").replace("dry\t", "dry,"), "utf-8"),
    (SMALL.replace(",", ";").replace("dry;", "dry,"), "utf-8"),
])
def test_csv_encodings_and_separators(tmp_path, text, encoding):
    assert run(csv_file(tmp_path, text, encoding), tmp_path)["markdown"] == SMALL_MD


def test_csv_in_an_old_encoding_is_read_with_a_warning(tmp_path):
    r = run(csv_file(tmp_path, SMALL.replace("river", "Fluß"), "cp1252"), tmp_path)
    assert "Fluß" in r["markdown"] and "UTF-8" in r["warnings"][0]


def test_captions_blank_rows_and_missing_names():
    rows = [["Rates for 2027", "", ""], [], ["Item", "", "Rate"], ["Cement", "bag", "412"], [], ["Sand", "tonne", "90"],
            ["Prices without tax", "", ""], [], ["Contact", "Phone", ""], ["Asha", "4417", ""]]
    blocks = S.rows_to_blocks(rows)
    assert [type(b) for b in blocks] == [Para, Table, Para, Table]
    assert blocks[1].rows == [["Item", "Column 2", "Rate"], ["Cement", "bag", "412"], ["Sand", "tonne", "90"]]
    assert blocks[3].rows == [["Contact", "Phone"], ["Asha", "4417"]]


def test_long_tables_name_their_columns_in_every_search_chunk(tmp_path):
    from kb.content.chunker import ChunkingConfig, chunk_article
    from kb.content.parser import parse_article
    from kb.content.tokens import WordPieceApproxCounter

    text = "Asset,Custodian,Next service\n" + "".join(f"EQ-{i:03d},Person {i},2027-01-{i % 28 + 1:02d}\n" for i in range(100))
    md = run(csv_file(tmp_path, text), tmp_path)["markdown"]
    assert md.startswith("## Columns: Asset, Custodian, Next service\n\n| Asset |")
    chunks = chunk_article("a", parse_article(f"# Register\n\n{md}\n", "Register"), ChunkingConfig(), WordPieceApproxCounter())
    assert len(chunks) > 5 and all("Columns: Asset, Custodian, Next service" in c.embed_text for c in chunks)
    assert sum("EQ-099" in c.chunk_text for c in chunks) == 1


def test_csv_limits(tmp_path):
    with pytest.raises(ExtractionError, match="5,000 rows") as e:
        run(csv_file(tmp_path, "a,b\n" * 5002), tmp_path)
    assert e.value.code == "TOO_LARGE"
    with pytest.raises(ExtractionError) as e:
        run(csv_file(tmp_path, ",".join(map(str, range(61))) + "\n"), tmp_path)
    assert e.value.code == "TOO_LARGE"
    with pytest.raises(ExtractionError) as e:
        run(csv_file(tmp_path, "1,2\n3,4\n"), tmp_path)
    assert e.value.code == "NO_TEXT"


# ------------------------------------------------------------------------------------------------- Excel
NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def workbook(path, sheet, *, sheets='<sheet name="Sheet1" sheetId="1" r:id="rId1"/>', props="", extra=None):
    """A workbook with one hand-written sheet part, for details the fixture writer does not cover."""
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {NS} xmlns:r="{rel}">{props}<sheets>{sheets}</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="x"><Relationship Id="rId1" Target="/xl/worksheets/s1.xml"/>'
                                                 '<Relationship Id="rId2" Target="worksheets/s2.xml"/></Relationships>')
        z.writestr("xl/styles.xml", f'<styleSheet {NS}><numFmts><numFmt numFmtId="164" formatCode="dd&quot;.&quot;mm&quot;.&quot;yyyy hh:mm"/>'
                                    '<numFmt numFmtId="165" formatCode="[Red]#,##0.00 &quot;Rs&quot;"/></numFmts><cellXfs>'
                                    + "".join(f'<xf numFmtId="{n}"/>' for n in (0, 14, 10, 164, 165, 20)) + "</cellXfs></styleSheet>")
        z.writestr("xl/worksheets/s1.xml", f"<worksheet {NS}>{sheet}</worksheet>")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


def inline(ref, text):
    return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'


def test_excel_values(tmp_path):
    sheet = ("<sheetData><row r='1'>" + inline("A1", "Kind of value") + inline("C1", "Shown as text") + "</row>"
             + "".join(f"<row r='{n}'>{inline(f'A{n}', name)}{cell}</row>" for n, name, cell in [
                 (2, "whole number", "<c r='C2'><v>42</v></c>"), (3, "rounding", "<c r='C3'><v>0.30000000000000004</v></c>"),
                 (4, "day", "<c r='C4' s='1'><v>46376</v></c>"), (5, "percentage", "<c r='C5' s='2'><v>0.185</v></c>"),
                 (6, "moment", "<c r='C6' s='3'><v>46376.5</v></c>"), (7, "money", "<c r='C7' s='4'><v>1250.5</v></c>"),
                 (8, "clock", "<c r='C8' s='5'><v>0.75</v></c>"), (9, "switch", "<c r='C9' t='b'><v>1</v></c>"),
                 (10, "formula", "<c r='C10'><f>SUM(C2:C3)</f><v>43</v></c>"), (11, "pending", "<c r='C11'><f>NOW()</f></c>"),
                 (12, "broken", "<c r='C12' t='e'><v>#N/A</v></c>")]) + "</sheetData>")
    r = run(workbook(tmp_path / "a.xlsx", sheet), tmp_path)
    rows = dict(ln.strip("| ").split(" | ") for ln in r["markdown"].split("\n")[2:] if "pending" not in ln)
    assert rows == {"whole number": "42", "rounding": "0.3", "day": "2026-12-20", "percentage": "18.5%", "moment": "2026-12-20 12:00",
                    "money": "1250.5", "clock": "18:00", "switch": "TRUE", "formula": "43", "broken": "#N/A"}
    assert any("1 formula(s) have no saved result" in w for w in r["warnings"])


def test_excel_old_date_system():
    assert S.format_number("0", "date", date1904=True) == "1904-01-01"


def test_excel_hidden_content_is_left_out_and_merged_labels_are_repeated(tmp_path):
    sheet = ("<cols><col min='3' max='3' hidden='1'/></cols><sheetData>"
             "<row r='1'>" + inline("A1", "Category") + inline("B1", "Material") + inline("C1", "Margin") + inline("D1", "Unit") + "</row>"
             "<row r='2'>" + inline("A2", "Cement and concrete") + inline("B2", "White cement") + inline("C2", "SECRETMARGIN") + inline("D2", "kg") + "</row>"
             "<row r='3'>" + inline("B3", "Ready mix") + inline("D3", "cubic metre") + "</row>"
             "<row r='4' hidden='1'>" + inline("B4", "SECRETROW") + inline("D4", "x") + "</row>"
             "</sheetData><mergeCells><mergeCell ref='A2:A3'/></mergeCells><drawing/>")
    path = workbook(tmp_path / "a.xlsx", sheet, sheets='<sheet name="Rates" sheetId="1" r:id="rId1"/>'
                                                       '<sheet name="Draft" sheetId="2" state="hidden" r:id="rId2"/>',
                    extra={"xl/worksheets/s2.xml": f"<worksheet {NS}><sheetData><row>{inline('A1', 'SECRETSHEET')}</row></sheetData></worksheet>"})
    r = run(path, tmp_path)
    assert r["markdown"] == ("## Rates\n\n| Category | Material | Unit |\n| --- | --- | --- |\n| Cement and concrete | White cement | kg |\n"
                             "| Cement and concrete | Ready mix | cubic metre |")
    assert len(r["warnings"]) == 3 and "SECRET" not in json.dumps(r)


def test_excel_sheets_become_sections(tmp_path):
    table = [["Material", "Unit", "Ordered by"], ["Rebar", "tonne", "Structural team"], ["Cable", "metre", "Electrical team"]]
    write_xlsx([{"name": "North & South", "rows": table}, {"name": "West", "rows": table}], tmp_path / "a.xlsx")
    r = run(tmp_path / "a.xlsx", tmp_path)
    assert r["markdown"].count("| Rebar | tonne | Structural team |") == 2
    assert [ln for ln in r["markdown"].split("\n") if ln.startswith("#")] == ["## North & South", "## West"]


@pytest.mark.parametrize("make, code", [
    (lambda p: p.write_bytes(b"PK\x03\x04 broken"), "CORRUPT"),
    (lambda p: workbook(p, "<sheetData><row"), "CORRUPT"),
    (lambda p: workbook(p, "<!DOCTYPE x [<!ENTITY a 'b'>]><sheetData/>"), "CORRUPT"),
    (lambda p: workbook(p, "<sheetData><row r='1'><c r='A1' t='s'><v>9</v></c></row></sheetData>"), "CORRUPT"),
    (lambda p: workbook(p, "<sheetData/>"), "NO_TEXT"),
    (lambda p: workbook(p, "<sheetData>" + "<row><c><v>1</v></c></row>" * 5001 + "</sheetData>"), "TOO_LARGE"),
])
def test_damaged_empty_and_oversized_workbooks(tmp_path, make, code):
    make(tmp_path / "a.xlsx")
    with pytest.raises(ExtractionError) as e:
        run(tmp_path / "a.xlsx", tmp_path)
    assert e.value.code == code


def test_zip_bomb_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "MAX_UNZIPPED", 100)
    with pytest.raises(ExtractionError) as e:
        run(workbook(tmp_path / "a.xlsx", "<sheetData/>"), tmp_path)
    assert e.value.code == "TOO_LARGE"


def test_file_checks():
    assert check_file("Rates.XLSM", b"PK\x03\x04...") == ("Rates.XLSM", "xlsx")
    assert check_file("a.csv", b"a,b\n1,2") == ("a.csv", "csv")
    assert check_file("a.csv", "a,b".encode("utf-16"))[1] == "csv"
    for name, data, code, text in [("a.csv", b"PK\x03\x04", "UNSUPPORTED_TYPE", "CSV"), ("a.csv", b"a\0b", "UNSUPPORTED_TYPE", "CSV"),
                                   ("a.xlsx", b"a,b", "UNSUPPORTED_TYPE", "XLSX"), ("a.xls", b"x", "UNSUPPORTED_TYPE", r"\.xlsx"),
                                   ("a.xlsx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ENCRYPTED", r"old \.xls format")]:
        with pytest.raises(UploadError, match=text) as e:
            check_file(name, data)
        assert e.value.code == code


# --------------------------------------------------------------------------------------------------- OCR
def scan_of(tmp_path, draw, pages=1):
    """A PDF that contains only pictures of what ``draw`` put on the page."""
    digital, out = pymupdf.open(), pymupdf.open()
    for _ in range(pages):
        draw(digital.new_page())
    for page in digital:
        new = out.new_page()
        new.insert_image(new.rect, stream=page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY).tobytes("jpeg"))
    out.save(tmp_path / "scan.pdf")
    return tmp_path / "scan.pdf"


@needs_ocr
def test_scanned_pdf_keeps_headings_lists_and_ruled_tables(tmp_path):
    doc = next(d for d in load_documents(_benchmarks())["documents"] if d["id"] == "noise-notice")
    r = run(write_file(doc, "scan", tmp_path), tmp_path)
    assert r["title"] == "Night Work and Noise Notice" and r["stats"]["ocrPages"] == r["stats"]["pages"] == 1
    md = r["markdown"]
    for want in ("\n## Permitted hours\n", "allowed until 21:30 on weekdays", "\n2. Attach the list of machines",
                 "| Location | Day limit | Night limit |\n| --- | --- | --- |\n| School boundary | 55 dB | 45 dB |"):
        assert want in md
    assert md.endswith(f"![Scan of page 1]({PREFIX}/img-001.jpg)")  # the original stays available
    assert any("read from a scan (OCR)" in w for w in r["warnings"])


@needs_ocr
def test_tilted_noisy_scan_is_still_in_order(tmp_path):
    doc = next(d for d in load_documents(_benchmarks())["documents"] if d["id"] == "crane-inspection")
    article, found = to_article(doc, "scan-poor", tmp_path)
    assert all(c["evidence"] for c in cases_for(doc, "scan-poor", article))
    assert found["markdown"].index("1. Walk around") < found["markdown"].index("2. Confirm") < found["markdown"].index("## Function test")


@needs_ocr
def test_only_scanned_pages_of_a_mixed_pdf_are_recognised(tmp_path):
    scan_of(tmp_path, lambda pg: pg.insert_textbox((72, 72, 500, 300), "The lagoon pump starts when the basin level passes the red mark."))
    pdf = pymupdf.open()
    pdf.new_page().insert_textbox((72, 72, 500, 300), LOREM)
    pdf.insert_pdf(pymupdf.open(tmp_path / "scan.pdf"))
    pdf.save(tmp_path / "mixed.pdf")
    r = run(tmp_path / "mixed.pdf", tmp_path)
    assert LOREM in r["markdown"] and "lagoon pump starts" in r["markdown"]
    assert r["stats"]["ocrPages"] == 1 and any("page 2 was read from a scan" in w for w in r["warnings"])


def test_digital_pdfs_never_start_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr, "recognize", lambda images: pytest.fail("OCR must not run"))
    pdf = pymupdf.open()
    pdf.new_page().insert_textbox((72, 72, 500, 300), LOREM)
    pdf.save(tmp_path / "a.pdf")
    assert run(tmp_path / "a.pdf", tmp_path)["stats"]["ocrPages"] == 0


def test_scan_without_an_engine_is_refused_clearly(tmp_path, monkeypatch):
    monkeypatch.setenv("KB_OCR_ENGINE", "off")
    with pytest.raises(ExtractionError, match="no text recognition") as e:
        run(make_scan(tmp_path / "s.pdf"), tmp_path)
    assert e.value.code == "OCR_UNAVAILABLE"


def test_failing_engine_and_too_many_scans(tmp_path, monkeypatch):
    def broken(images):
        raise ocr.OcrUnavailable("x")

    monkeypatch.setattr(ocr, "engine_name", lambda: "windows")
    monkeypatch.setattr(ocr, "recognize", broken)
    with pytest.raises(ExtractionError, match="failed on the server") as e:
        run(make_scan(tmp_path / "s.pdf"), tmp_path)
    assert e.value.code == "OCR_UNAVAILABLE"
    monkeypatch.setattr("kb.uploads.pdf_file.MAX_OCR_PAGES", 2)
    with pytest.raises(ExtractionError, match="3 scanned pages") as e:
        run(make_scan(tmp_path / "s.pdf"), tmp_path)
    assert e.value.code == "TOO_LARGE"


def test_engine_choice(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr, "_powershell", lambda: None)
    for want, got in (("auto", "tesseract"), ("windows", None), ("off", None)):
        monkeypatch.setenv("KB_OCR_ENGINE", want)
        assert ocr.engine_name() == got
    monkeypatch.setenv("KB_OCR_ENGINE", "cloud")
    with pytest.raises(ocr.OcrUnavailable, match="must be one of"):
        ocr.engine_name()


def png(array):
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, "PNG")
    return buffer.getvalue()


def test_tesseract_output_with_a_stand_in_program(monkeypatch):
    """The program is not installed here: only the command and the parsing of its documented TSV output are tested."""
    tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
           "4\t1\t1\t1\t1\t0\t10\t10\t90\t20\t-1\t\n5\t1\t1\t1\t1\t1\t10\t10\t40\t20\t96.1\tLoad\n"
           "5\t1\t1\t1\t1\t2\t60\t10\t40\t20\t91\t\"limit\"\n5\t1\t1\t1\t2\t1\t10\t40\t9\t20\t12\t~\n")
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return type("R", (), {"returncode": 0, "stdout": tsv.encode()})()

    monkeypatch.setenv("KB_OCR_ENGINE", "tesseract")
    monkeypatch.setattr(ocr.shutil, "which", lambda name: name)
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    [[line]] = ocr.recognize([png(np.full((60, 120), 255, "uint8"))])
    assert line.text == 'Load "limit"' and line.box == (10, 10, 100, 30)
    assert calls[0][0] == "tesseract" and calls[0][-1] == "tsv"


def test_table_rules_are_erased_but_letters_and_banners_stay():
    page = np.full((400, 600), 255, "uint8")
    page[50:53, 100:500] = page[110:113, 100:500] = 0  # horizontal rules
    page[50:113, 100:103] = page[50:113, 300:303] = 0  # sides of two cells
    page[70:90, 150:154] = 0  # the stroke of a letter
    page[200:300, 50:550] = 0  # dark banner
    page[240:260, 100:110] = 255
    cleaned, down = ocr.remove_rules(png(page))
    out = np.asarray(Image.open(io.BytesIO(cleaned)))
    assert (out[45:120, 95:140] == 255).all() and (out[70:90, 150:154] == 0).all() and (out[210:290, 120:540] == 0).all()
    assert down[80, 301] and not down[80, 151]
    words = [("Wire", 120, 70, 40, 20), ("rope", 170, 70, 40, 20), ("Daily", 320, 70, 50, 20)]
    assert [[w[0] for w in cell] for cell in ocr._cells(words, down)] == [["Wire", "rope"], ["Daily"]]


def test_split_numbers_and_tilted_lines():
    assert ocr._joined([("at", 0, 0, 20, 20), ("1", 30, 0, 8, 20), ("1", 46, 0, 8, 20), ("0", 62, 0, 14, 20), ("kg", 90, 0, 20, 20)]) == "at 110 kg"
    assert ocr._joined([("5", 0, 0, 10, 20), ("6", 30, 0, 10, 20)]) == "5 6"  # a real gap
    line = [(str(i), i * 50.0, 100 + i * 50 * 0.02, 40, 20) for i in range(20)]
    flat = ocr._straighten([line])[0]
    assert max(w[2] for w in flat) - min(w[2] for w in flat) < 1


# ------------------------------------------------------------------------------------- every format, end to end
def _benchmarks():
    from kb.config import PROJECT_ROOT

    return PROJECT_ROOT / "benchmarks"


FORMATS = [(d["id"], f) for d in load_documents(_benchmarks())["documents"] for f in d["formats"]]


@pytest.mark.parametrize("doc_id, fmt", FORMATS)
def test_answers_survive_extraction(tmp_path, doc_id, fmt):
    if fmt.startswith("scan") and ocr.engine_name() is None:
        pytest.skip("no OCR engine on this computer")
    doc = next(d for d in load_documents(_benchmarks())["documents"] if d["id"] == doc_id)
    article, _ = to_article(doc, fmt, tmp_path)
    assert [c["evidence_text"] for c in cases_for(doc, fmt, article) if not c["evidence"]] == []


@pytest.mark.parametrize("fmt", ["csv", "xlsx", "scan"])
def test_new_formats_are_published_and_indexed(db, settings, corpus, tmp_path, fmt):
    from kb.content.chunker import ChunkingConfig
    from kb.content.tokens import WordPieceApproxCounter
    from kb.embeddings.base import profile_id_for
    from kb.ingestion.pipeline import ingest
    from kb.retrieval.search import Searcher
    from kb.uploads.manager import UploadManager

    if fmt == "scan" and ocr.engine_name() is None:
        pytest.skip("no OCR engine on this computer")
    cfg = ChunkingConfig()
    pid, emb = profile_id_for("minilm", cfg.config_id), FakeEmbedder()
    s = dataclasses.replace(settings, content_root=corpus, image_storage_root=tmp_path / "images",
                            database_url=settings.test_database_url)

    def index(inv):
        r = ingest(db, s, profiles=[pid], embedder_factory=lambda k: emb, chunk_configs=[cfg], counter=WordPieceApproxCounter(),
                   inventory=inv, partial_source=True, fetch_images=False)
        return {"status": r.status}

    doc = next(d for d in load_documents(settings.benchmarks_dir)["documents"] if fmt in d["formats"] and d["id"] != "crane-inspection")
    m = UploadManager(s, index)
    d = m.create(f"{doc['id']}.{SUFFIX[fmt]}", write_file(doc, fmt, tmp_path / "src").read_bytes())
    assert d["kind"] == SUFFIX[fmt] and d["title"]
    m.publish(d["id"], doc["title"], LEAD)
    assert wait(m, d["id"])["status"] == "published"
    q = doc["queries"][0]
    hits = Searcher(db).search(q["q"], mode="lexical", chunking_config_id=cfg.config_id).hits
    assert hits[0].article_id == d["articleId"]
    assert db.execute("SELECT count(*) FROM published_chunks c LEFT JOIN chunk_embeddings e USING (chunk_id) WHERE e.chunk_id IS NULL"
                      ).fetchone()[0] == 0


def test_extraction_process_gets_the_ocr_setting(up_settings, tmp_path):  # noqa: F811
    m = make_manager(dataclasses.replace(up_settings, ocr_engine="off"))
    with pytest.raises(UploadError) as e:
        m.create("s.pdf", make_scan(tmp_path / "s.pdf").read_bytes())
    assert e.value.code == "OCR_UNAVAILABLE"
