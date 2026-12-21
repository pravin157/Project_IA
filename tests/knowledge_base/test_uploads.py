"""Manual uploads: PDF/DOCX extraction (CSV, Excel and OCR are in test_upload_formats.py), validation, drafts, publishing through the real ingest(), sync protection."""
from __future__ import annotations

import dataclasses
import io
import json
import re
import threading
import time
import urllib.error
import urllib.request

import docx
import pymupdf
import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches

from kb.content.inventory import scan
from kb.content.parser import parse_article
from kb.sync import freshdesk as F
from kb.uploads import document as D
from kb.uploads.document import ExtractionError, Frag, Heading, ImageBlock, ListItem, Para, Table
from kb.uploads.extract import extract, run_isolated
from kb.uploads.manager import UploadError, UploadManager, check_file, clean_title, resolve_folder

from .conftest import FakeEmbedder, png_bytes

PREFIX = "images/manual_x"
LOREM = ("Check the overlap of the survey photos before stitching because a low overlap leaves holes in the "
         "orthomosaic and the flight has to be repeated on another day.")


# ----------------------------------------------------------------------------------------- sample files
def make_docx(path, title="Drone Survey Uploads", extra=""):
    d = docx.Document()
    d.add_heading(title, 0)
    p = d.add_paragraph("Attach flights to a project. ")
    p.add_run("Survey Manager").bold = True
    p.add_run(f" role is needed for <Project> files. {extra}")
    d.add_heading("Upload a flight", 1)
    d.add_paragraph("Open Survey Flights.", style="List Number")
    d.add_picture(io.BytesIO(png_bytes(64, 40)), width=Inches(2))
    d.add_paragraph("Press Publish Flight.", style="List Number")
    d.add_paragraph("Orthomosaic", style="List Bullet")
    d.add_paragraph("GeoTIFF only", style="List Bullet 2")
    d.add_heading("Statuses", 2)
    t = d.add_table(rows=2, cols=2)
    for c, text in zip([c for r in t.rows for c in r.cells], ["Status", "Meaning", "Stitched", "Tiles a|b ready"]):
        c.text = text
    d.add_picture(io.BytesIO(png_bytes(50, 30, (1, 2, 200))), width=Inches(1))
    d.add_paragraph(LOREM)
    d.save(path)
    return path


def make_pdf(path, pages=3):
    pdf = pymupdf.open()
    for i in range(pages):
        pg = pdf.new_page()
        pg.insert_text((72, 30), "IntoAEC internal guide", fontsize=8)
        pg.insert_text((300, 820), f"Page {i + 1} of {pages}", fontsize=8)
        if i == 0:
            pg.insert_text((72, 90), "Crane Calendar", fontsize=24)
            pg.insert_textbox((72, 110, 500, 160), LOREM, fontsize=11)
            pg.insert_text((72, 190), "Reserve a crane", fontsize=16)
            pg.insert_text((72, 215), "1. Open Resources.", fontsize=11)
            pg.insert_image((72, 225, 272, 325), stream=png_bytes(200, 100))
            pg.insert_text((72, 345), "2. Pick a date.", fontsize=11)
            pg.insert_text((90, 362), "\u00b7 Half day", fontsize=11)
            pg.insert_text((72, 379), "3. Confirm.", fontsize=11)
            for y in (400, 420, 440):
                pg.draw_line((72, y), (372, y))
            for x in (72, 222, 372):
                pg.draw_line((x, 400), (x, 440))
            for (x, y), text in {(76, 414): "State", (226, 414): "Colour", (76, 434): "Held", (226, 434): "Amber"}.items():
                pg.insert_text((x, y), text, fontsize=11)
        else:
            pg.insert_text((72, 90), f"Chapter {'two' if i == 1 else 'three'} rules", fontsize=16)
            pg.insert_textbox((72, 110, 500, 160), LOREM, fontsize=11)
    pdf.save(path)
    return path


def make_scan(path):
    pdf = pymupdf.open()
    for i in range(3):
        pg = pdf.new_page()
        pg.insert_image(pg.rect, stream=png_bytes(60, 80, (i, 9, 9)))
    pdf.save(path)
    return path


def run_extract(path, tmp_path):
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return extract(path, path.suffix[1:], out, PREFIX)


# ------------------------------------------------------------------------------------------- extraction
def test_docx_keeps_structure_and_order(tmp_path):
    r = run_extract(make_docx(tmp_path / "a.docx"), tmp_path)
    assert r["title"] == "Drone Survey Uploads"
    md = r["markdown"]
    assert md.split("\n\n") == [
        "Attach flights to a project. **Survey Manager** role is needed for &lt;Project> files.",
        "## Upload a flight",
        "1. Open Survey Flights.",
        f"   ![]({PREFIX}/img-001.png)",
        "2. Press Publish Flight.\n- Orthomosaic\n  - GeoTIFF only",
        "### Statuses",
        "| Status | Meaning |\n| --- | --- |\n| Stitched | Tiles a\\|b ready |",
        f"![]({PREFIX}/img-002.png)",
        LOREM,
    ]
    assert [(i["width"], i["height"]) for i in r["images"]] == [(64, 40), (50, 30)]
    assert r["stats"]["tables"] == 1 and r["stats"]["headings"] == 2


def test_docx_crop_links_tracked_changes_and_hidden_text(tmp_path):
    d = docx.Document()
    p = d.add_paragraph("See ")
    rid = d.part.relate_to("https://intoaec.com/a b", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
                                                      "hyperlink", is_external=True)
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), rid)
    h.append(p.add_run("the policy")._r)
    p._p.append(h)
    gone = OxmlElement("w:del")
    gone.append(p.add_run("DELETED")._r)
    p._p.append(gone)
    p.add_run(" HIDDEN").font.hidden = True
    d.add_paragraph(LOREM)
    d.add_picture(io.BytesIO(png_bytes(100, 100)))
    blip = next(d.element.body.iter(qn("a:blip")))
    src = OxmlElement("a:srcRect")
    src.set("l", "50000")
    blip.addnext(src)
    d.save(tmp_path / "a.docx")
    r = run_extract(tmp_path / "a.docx", tmp_path)
    assert "[the policy](https://intoaec.com/a%20b)" in r["markdown"]
    assert "DELETED" not in r["markdown"] and "HIDDEN" not in r["markdown"]
    assert (r["images"][0]["width"], r["images"][0]["height"]) == (50, 100)  # the cropped-away half stays out


def test_docx_bold_lines_become_headings_only_without_heading_styles(tmp_path):
    d = docx.Document()
    for head in ("First topic", "Second topic"):
        d.add_paragraph().add_run(head).bold = True
        d.add_paragraph(LOREM)
    d.save(tmp_path / "a.docx")
    r = run_extract(tmp_path / "a.docx", tmp_path)
    assert r["title"] is None  # two equal headings: neither is the title
    assert "## First topic" in r["markdown"] and "## Second topic" in r["markdown"]


def test_pdf_keeps_structure_and_order(tmp_path):
    r = run_extract(make_pdf(tmp_path / "a.pdf"), tmp_path)
    assert r["title"] == "Crane Calendar"
    assert r["markdown"].split("\n\n") == [
        LOREM,
        "## Reserve a crane",
        "1. Open Resources.",
        f"   ![]({PREFIX}/img-001.png)",
        "2. Pick a date.\n   - Half day\n3. Confirm.",
        "| State | Colour |\n| --- | --- |\n| Held | Amber |",
        "## Chapter two rules", LOREM, "## Chapter three rules", LOREM,
    ]
    assert "internal guide" not in r["markdown"] and any("headers" in w for w in r["warnings"])
    assert r["stats"]["pages"] == 3


def test_pdf_columns_are_read_one_after_the_other(tmp_path):
    pdf = pymupdf.open()
    pg = pdf.new_page()
    pg.insert_text((72, 80), "Site notes", fontsize=22)
    left = ["Wind limits stop lifting", "when gusts pass the safe", "value for this crane."]
    right = ["Night work needs lights", "and a second operator on", "the ground at all times."]
    for i in range(3):
        pg.insert_text((72, 120 + 14 * i), left[i], fontsize=11)
        pg.insert_text((330, 120 + 14 * i), right[i], fontsize=11)
    pdf.save(tmp_path / "a.pdf")
    md = run_extract(tmp_path / "a.pdf", tmp_path)["markdown"]
    assert " ".join(left) in md and " ".join(right) in md and md.index("Wind") < md.index("Night")


@pytest.mark.parametrize("kind", ["pdf", "docx"])
def test_image_only_documents_are_rejected(tmp_path, kind):
    path = tmp_path / f"scan.{kind}"
    if kind == "pdf":
        make_scan(path)
    else:
        d = docx.Document()
        d.add_picture(io.BytesIO(png_bytes(80, 80)))
        d.save(path)
    with pytest.raises(ExtractionError, match="only contains images") as e:
        run_extract(path, tmp_path)
    assert e.value.code == "NO_TEXT"


def test_mixed_pdf_warns_about_image_only_pages(tmp_path):
    pdf = pymupdf.open()
    pdf.new_page().insert_textbox((72, 72, 500, 300), LOREM)
    pdf.new_page().insert_image((72, 72, 300, 300), stream=png_bytes(90, 90))
    pdf.save(tmp_path / "a.pdf")
    r = run_extract(tmp_path / "a.pdf", tmp_path)
    assert len(r["images"]) == 1 and any("Page(s) 2 contain only images" in w for w in r["warnings"])


def test_encrypted_and_damaged_files(tmp_path):
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), LOREM)
    pdf.save(tmp_path / "e.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(ExtractionError) as e:
        run_extract(tmp_path / "e.pdf", tmp_path)
    assert e.value.code == "ENCRYPTED"
    (tmp_path / "b.docx").write_bytes(b"PK\x03\x04 not really a zip")
    with pytest.raises(ExtractionError) as e:
        run_extract(tmp_path / "b.docx", tmp_path)
    assert e.value.code == "CORRUPT"


def test_extraction_runs_in_its_own_process(tmp_path):
    out = tmp_path / "o"
    out.mkdir()
    r = run_isolated(make_docx(tmp_path / "a.docx"), "docx", out, PREFIX)
    assert r["title"] == "Drone Survey Uploads" and (out / "images" / "img-001.png").is_file()
    with pytest.raises(ExtractionError, match="too long"):
        run_isolated(tmp_path / "a.docx", "docx", out, PREFIX, timeout=0.01)


def test_extraction_uses_no_network_or_downloaded_model():
    import kb.uploads.docx_file as dx
    import kb.uploads.extract as ex
    import kb.uploads.ocr as oc
    import kb.uploads.pdf_file as pf
    import kb.uploads.sheet_file as sf

    for mod in (dx, ex, oc, pf, sf):
        src = open(mod.__file__, encoding="utf-8").read()
        assert not re.search(r"get_textpage_ocr|pdfocr|onnx|import torch|transformers|pymupdf_layout|requests|urllib|boto3", src)


# ---------------------------------------------------------------------------------------------- renderer
def test_renderer_escapes_markdown_and_separates_lists():
    md = D.to_markdown([
        Para([Frag("# not a heading")]), Para([Frag("1. not *a* list [x](y) <b>hi</b> a_b")]),
        ListItem(0, [Frag("one")], 1), ListItem(0, [Frag("two")], 2), ListItem(0, [Frag("restart")], 1),
        ListItem(3, [Frag("deep")]), ImageBlock("img-001.png", "Alt [x]"), ListItem(0, [Frag("next")], 2),
        Heading(2, [Frag("Bold head", bold=True)]), Para([Frag("Note:", bold=True), Frag("text")]),
        Table([["a", "b|c"], ["d"]])], PREFIX)
    assert md == ("\\# not a heading\n\n1\\. not \\*a\\* list [x\\](y) &lt;b>hi&lt;/b> a_b\n\n"
                  "1. one\n2. two\n1) restart\n   - deep\n\n     ![Alt x](images/manual_x/img-001.png)\n\n2) next\n\n"
                  "## Bold head\n\n**Note**:text\n\n| a | b\\|c |\n| --- | --- |\n| d |  |")


# -------------------------------------------------------------------------------------------- validation
def test_file_validation():
    assert check_file("C:\\x\\Guide.PDF", b"%PDF-1.7 ...") == ("Guide.PDF", "pdf")
    for name, data, code in [("a.txt", b"x", "UNSUPPORTED_TYPE"), ("a.pdf", b"", "EMPTY_FILE"),
                             ("a.pdf", b"PK\x03\x04", "UNSUPPORTED_TYPE"), ("a.docx", b"%PDF-1.7", "UNSUPPORTED_TYPE"),
                             ("a.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ENCRYPTED"),
                             ("a.pdf", b"%PDF-" + b"0" * (25 * 1024 * 1024), "TOO_LARGE")]:
        with pytest.raises(UploadError) as e:
            check_file(name, data)
        assert e.value.code == code, name


def test_title_and_folder_validation(corpus):
    assert clean_title("  A \n title ") == "A title"
    for bad in ("", "ab", "x" * 201, "----", None):
        with pytest.raises(UploadError):
            clean_title(bad)
    assert resolve_folder(corpus, ["IntoAEC Help", "Lead"]) == corpus / "IntoAEC Help" / "Lead"
    for bad in (["IntoAEC Help"], ["..", "x"], ["IntoAEC Help", ".."], ["IntoAEC Help", "New"], ["IntoAEC Help/Lead", "x"],
                [".obsidian", "x"], "IntoAEC Help/Lead", None, ["C:", "Windows"]):
        with pytest.raises(UploadError):
            resolve_folder(corpus, bad)


# ------------------------------------------------------------------------------------- drafts and publish
LEAD = ["IntoAEC Help", "Lead"]


@pytest.fixture
def up_settings(settings, corpus, tmp_path):
    return dataclasses.replace(settings, content_root=corpus, image_storage_root=tmp_path / "images")


def make_manager(s, status="succeeded", seen=None):
    def index(inv):
        if seen is not None:
            seen.append(inv)
        if status == "raise":
            raise RuntimeError("database is down")
        return {"status": status}
    return UploadManager(s, index)


def wait(m, draft_id):
    for _ in range(600):
        st = m.status(draft_id)
        if st["status"] != "publishing":
            return st
        time.sleep(0.02)
    raise AssertionError("publish did not finish")


def docx_bytes(tmp_path, **kw):
    return make_docx(tmp_path / "src.docx", **kw).read_bytes()


def test_publish_writes_one_article_with_images(up_settings, tmp_path):
    seen = []
    m = make_manager(up_settings, seen=seen)
    d = m.create("drone.docx", docx_bytes(tmp_path))
    assert d["status"] == "ready" and d["title"] == "Drone Survey Uploads" and not d["similar"]
    assert m.image(d["id"], "img-001.png").startswith(b"\x89PNG")
    before = {p for p in up_settings.content_root.rglob("*") if p.is_file()}
    m.publish(d["id"], "My: own *title*", LEAD, "Lead", "IntoAEC Help")
    st = wait(m, d["id"])
    assert st["status"] == "published", st
    new = sorted(p.relative_to(up_settings.content_root).as_posix()
                 for p in up_settings.content_root.rglob("*") if p.is_file() and p not in before)
    aid = d["articleId"]
    assert new == [f"IntoAEC Help/Lead/My- own -title--{aid}.md", f"IntoAEC Help/Lead/images/{aid}/img-001.png",
                   f"IntoAEC Help/Lead/images/{aid}/img-002.png"]
    art = parse_article((up_settings.content_root / new[0]).read_text(encoding="utf-8"))
    fm = art.frontmatter
    assert (art.title, fm["source"], fm["category"], fm["parent_category"], fm["source_file"]) == \
        ("My: own *title*", "manual_upload", "Lead", "IntoAEC Help", "drone.docx")
    assert "source_url" not in fm and [i.target for i in art.images] == [f"images/{aid}/img-00{n}.png" for n in (1, 2)]
    assert [f.article_id for f in seen[0].files] == [aid]  # only the new article is indexed
    with pytest.raises(UploadError) as e:
        m.publish(d["id"], "Again", LEAD)
    assert e.value.code == "ALREADY_PUBLISHED"


@pytest.mark.parametrize("status", ["partial", "failed", "raise"])
def test_failed_indexing_leaves_nothing_behind_and_can_be_retried(up_settings, tmp_path, status):
    m = make_manager(up_settings, status)
    dropped = []
    m.deactivate = dropped.append
    digest = F.content_digest(up_settings.content_root)
    d = m.create("drone.docx", docx_bytes(tmp_path))
    m.publish(d["id"], "Drone", LEAD)
    st = wait(m, d["id"])
    assert st["status"] == "failed" and "database" not in st["error"]["message"]
    assert F.content_digest(up_settings.content_root) == digest and dropped == [d["articleId"]]
    assert not (up_settings.content_root / "IntoAEC Help/Lead/images").exists()
    m.index = lambda inv: {"status": "succeeded"}
    m.publish(d["id"], "Drone", LEAD)
    assert wait(m, d["id"])["status"] == "published"


def test_duplicates(up_settings, tmp_path):
    m = make_manager(up_settings)
    data = docx_bytes(tmp_path)
    first, twin = m.create("a.docx", data), m.create("b.docx", data)
    m.publish(first["id"], "Drone", LEAD)
    assert wait(m, first["id"])["status"] == "published"
    with pytest.raises(UploadError) as e:
        m.create("renamed.docx", data)
    assert e.value.code == "DUPLICATE_FILE" and e.value.article["id"] == first["articleId"]
    m.publish(twin["id"], "Other", LEAD)  # was drafted before the first one was published
    assert wait(m, twin["id"])["error"]["code"] == "DUPLICATE_FILE"
    with pytest.raises(UploadError) as e:  # different file (title), same text
        m.create("c.docx", docx_bytes(tmp_path, title="Another heading"))
    assert e.value.code == "DUPLICATE_CONTENT"
    near = m.create("d.docx", docx_bytes(tmp_path, extra="One more remark."))
    assert near["similar"][0]["id"] == first["articleId"] and near["similar"][0]["score"] > 0.6
    m.publish(near["id"], "convert a  LEAD", LEAD)
    assert wait(m, near["id"])["error"]["code"] == "DUPLICATE_TITLE"
    m.publish(near["id"], "Convert a Lead", ["IntoAEC Help", "Schedule — Plan"])  # same title elsewhere is fine
    assert wait(m, near["id"])["status"] == "published"


def test_drafts_are_validated_discarded_and_expire(up_settings, tmp_path, monkeypatch):
    m = make_manager(up_settings)
    for bad in ("../../etc", "0" * 32):
        with pytest.raises(UploadError):
            m.status(bad)
    d = m.create("a.docx", docx_bytes(tmp_path))
    with pytest.raises(UploadError):
        m.image(d["id"], "../draft.json")
    m.discard(d["id"])
    assert not list(m.drafts.iterdir())
    with pytest.raises(UploadError) as e:
        m.create("scan.pdf", make_scan(tmp_path / "s.pdf").read_bytes())
    assert (e.value.status, e.value.code) == (422, "NO_TEXT") and not list(m.drafts.iterdir())
    old = m.create("a.docx", docx_bytes(tmp_path))
    monkeypatch.setattr("kb.uploads.manager.DRAFT_TTL_S", -1)
    m.create("b.docx", docx_bytes(tmp_path, extra="x"))
    assert not (m.drafts / old["id"]).exists()


def test_status_can_be_read_while_the_draft_is_being_saved(up_settings, tmp_path):
    """Windows refuses to open a file for the instant in which it is replaced; polling must not fail then."""
    m = make_manager(up_settings)
    draft = m.create("guide.docx", docx_bytes(tmp_path))
    data = m._load(draft["id"])
    saving = threading.Event()

    def save():
        try:
            for _ in range(300):
                m._save(data)
        finally:
            saving.set()

    writer = threading.Thread(target=save)
    writer.start()
    reads = 0
    try:
        while not saving.is_set():
            assert m.status(draft["id"])["id"] == draft["id"]
            reads += 1
    finally:
        writer.join()
    assert reads


def test_publish_waits_for_a_running_sync(up_settings, tmp_path):
    m = make_manager(up_settings)
    d = m.create("a.docx", docx_bytes(tmp_path))
    with m.content_lock:
        m.publish(d["id"], "Drone", LEAD)
        time.sleep(0.2)
        st = m.status(d["id"])
        assert st["status"] == "publishing" and "Waiting" in st["message"]
        assert len(scan(up_settings.content_root).files) == 2
    assert wait(m, d["id"])["status"] == "published"


def test_publish_into_a_new_folder(up_settings, tmp_path):
    root = up_settings.content_root
    m = make_manager(up_settings, "failed")
    d = m.create("a.docx", docx_bytes(tmp_path))
    for bad, code in ((["IntoAEC Help", ".."], "INVALID_FOLDER_NAME"), (["IntoAEC Help", "images"], "INVALID_FOLDER_NAME"),
                      (["IntoAEC Help", "NUL"], "INVALID_FOLDER_NAME"), (["IntoAEC Help", "x" * 81], "INVALID_FOLDER_NAME"),
                      (["IntoAEC Help", None], "INVALID_FOLDER_NAME"), (["IntoAEC Help", " lead "], "FOLDER_EXISTS"),
                      (["No group", "New"], "INVALID_FOLDER"), (["..", "New"], "INVALID_FOLDER"), (["New"], "INVALID_FOLDER")):
        with pytest.raises(UploadError) as e:
            m.publish(d["id"], "Drone", bad, create_folder=True)
        assert e.value.code == code, bad
    with pytest.raises(UploadError):  # a missing folder is only created when asked to
        m.publish(d["id"], "Drone", ["IntoAEC Help", "Site visits"])
    m.publish(d["id"], "Drone", ["IntoAEC Help", "Safety/Site visits"], "Safety/Site visits", "IntoAEC Help", create_folder=True)
    assert wait(m, d["id"])["status"] == "failed" and not (root / "IntoAEC Help/Safety-Site visits").exists()
    m.index = lambda inv: {"status": "succeeded"}
    m.publish(d["id"], "Drone", ["IntoAEC Help", "Safety/Site visits"], "Safety/Site visits", "IntoAEC Help", create_folder=True)
    assert wait(m, d["id"])["status"] == "published"
    sf = next(f for f in scan(root).files if f.article_id == d["articleId"])
    assert sf.category == "Safety/Site visits" and sf.rel_path.startswith("IntoAEC Help/Safety-Site visits/Drone-")


def test_delete_moves_an_upload_to_the_archive(up_settings, tmp_path):
    s = dataclasses.replace(up_settings, sync_archive_root=tmp_path / "archive")
    root, m, gone = s.content_root, make_manager(s), []
    digest = F.content_digest(root)
    data = docx_bytes(tmp_path)
    d = m.create("a.docx", data)
    m.publish(d["id"], "Drone", ["IntoAEC Help", "Site visits"], create_folder=True)
    assert wait(m, d["id"])["status"] == "published"
    aid, published = d["articleId"], F.content_digest(root)
    for bad, code in (("1001", "NOT_AN_UPLOAD"), ("manual_" + "0" * 12, "NOT_FOUND")):
        with pytest.raises(UploadError) as e:
            m.delete_article(bad)
        assert e.value.code == code

    def broken(_):
        raise RuntimeError("database is down")
    m.deactivate = broken
    with pytest.raises(UploadError) as e:
        m.delete_article(aid)
    assert e.value.code == "DELETE_FAILED" and F.content_digest(root) == published

    m.deactivate = gone.append
    assert m.delete_article(aid)["title"] == "Drone"
    assert gone == [aid] and F.content_digest(root) == digest
    assert not (root / "IntoAEC Help/Site visits").exists() and (root / "IntoAEC Help/Lead").is_dir()
    kept = sorted(p.name for p in (tmp_path / "archive").rglob("*") if p.is_file())
    assert kept == [f"Drone-{aid}.md", "img-001.png", "img-002.png"]
    assert m.create("a.docx", data)["status"] == "ready"  # the same file can be uploaded again


# ------------------------------------------------------------------------------------------ scraper runs
def test_sync_never_touches_manual_uploads(tmp_path):
    from .test_sync_and_service import CATEGORY, PORTAL, FakeClient, article_page, site

    content = tmp_path / "content"
    (content / "General" / "Start").mkdir(parents=True)
    client = lambda pages: FakeClient(pages)  # noqa: E731
    F.sync(content, tmp_path / "archive", PORTAL, client=client(site()))
    img = content / "General" / "Start" / "images" / "manual_0a1b2c3d4e5f"
    img.mkdir(parents=True)
    (img / "img-001.png").write_bytes(png_bytes())
    for i in range(6):  # more uploads than the archive safety limit would allow to disappear
        aid = f"manual_0a1b2c3d4e5{i:x}"
        (content / "General" / "Start" / f"Up {i}-{aid}.md").write_text(
            f"---\narticle_id: {aid}\nsource: manual_upload\ntitle: Up {i}\n---\n\n# Up {i}\n\nText.\n", encoding="utf-8")
    broken = content / "General" / "Start" / "Broken-manual_ffffffffffff.md"
    broken.write_text("---\ntitle: [oops\n---\n\nText", encoding="utf-8")
    manual = {p: p.read_bytes() for p in content.rglob("*") if p.is_file() and "manual_" in str(p)}
    assert len(manual) == 8

    unchanged = F.sync(content, tmp_path / "archive", PORTAL, client=client(site()))
    assert unchanged.status == "completed" and unchanged.counts["archived"] == 0 and unchanged.counts["unchanged"] == 2
    # One scraped article changes and the other disappears: those are handled, the uploads stay.
    changed = F.sync(content, tmp_path / "archive", PORTAL, client=client(site(**{
        "/en/support/solutions/folders/21/page/2": "<main></main>",
        "/en/support/solutions/11": CATEGORY.replace("(2)", "(1)"),
        "/en/support/solutions/articles/1060000000101-login": article_page("Login", "New text.")})))
    assert changed.counts["updated"] == 1 and changed.counts["archived"] == 1
    assert {p: p.read_bytes() for p in manual} == manual
    assert not any("manual_" in p.name for p in (tmp_path / "archive").rglob("*"))


# --------------------------------------------------------------------------- real ingest() + PostgreSQL
@pytest.mark.db
def test_upload_is_indexed_like_a_scraped_article(db, settings, corpus, tmp_path, monkeypatch):
    from kb.content.chunker import ChunkingConfig
    from kb.content.tokens import WordPieceApproxCounter
    from kb.embeddings.base import profile_id_for
    from kb.ingestion import pipeline as PL
    from kb.retrieval.search import Searcher
    from kb.storage.provider import LocalStorageProvider

    cfg = ChunkingConfig(target_tokens=40, overlap_tokens=8, min_tokens=10)
    pid, emb = profile_id_for("minilm", cfg.config_id), FakeEmbedder()
    s = dataclasses.replace(settings, content_root=corpus, image_storage_root=tmp_path / "images",
                            database_url=settings.test_database_url)
    monkeypatch.setattr(PL.img, "fetch_url", lambda *a, **k: png_bytes())

    def ingest(**kw):
        return PL.ingest(db, s, profiles=[pid], embedder_factory=lambda k: emb, chunk_configs=[cfg],
                         counter=WordPieceApproxCounter(), **kw)

    assert ingest().status == "succeeded"
    m = UploadManager(s, lambda inv: {"status": ingest(inventory=inv, partial_source=True).status})
    d = m.create("drone.docx", docx_bytes(tmp_path))
    m.publish(d["id"], "Drone Survey Uploads", LEAD, "Lead", "IntoAEC Help")
    assert wait(m, d["id"])["status"] == "published"
    aid = d["articleId"]

    active = lambda: [r[0] for r in db.execute("SELECT article_id FROM articles WHERE is_active ORDER BY 1").fetchall()]  # noqa: E731
    assert active() == ["1001", "1002", aid]  # the others were neither deactivated nor re-embedded
    refs = db.execute("SELECT r.status, r.original_url, r.original_filename, a.storage_key, a.width, r.heading_path, r.description "
                      "FROM article_image_refs r JOIN image_assets a ON a.sha256 = r.asset_sha256 "
                      "WHERE r.article_id = %s ORDER BY r.ordinal", (aid,)).fetchall()
    assert [(r[0], r[1], r[2], r[4]) for r in refs] == [("stored", None, "img-001.png", 64), ("stored", None, "img-002.png", 50)]
    assert refs[0][5] == ["Drone Survey Uploads", "Upload a flight"] and "Drone Survey Uploads" in refs[0][6]
    store = LocalStorageProvider(s.image_storage_root)
    assert all(store.exists(r[3]) for r in refs)
    chunks, vectors = db.execute(
        "SELECT count(*), count(e.chunk_id) FROM published_chunks c LEFT JOIN chunk_embeddings e USING (chunk_id) "
        "WHERE c.article_id = %s", (aid,)).fetchone()
    assert chunks == vectors > 0
    searcher = Searcher(db, embedder_factory=lambda k: emb, provider=store)
    hits = searcher.search("orthomosaic holes overlap", mode="lexical", chunking_config_id=cfg.config_id).hits
    assert hits[0].article_id == aid and hits[0].category == "Lead"

    # A later full re-index after a sync (which may deactivate missing articles) keeps the upload.
    r = ingest(deactivate_missing=True)
    assert r.status == "succeeded" and r.counts["deactivated"] == [] and r.counts["new_revisions"] == 0
    assert aid in active()

    from kb.service import deactivate_article

    m.archive, m.deactivate = tmp_path / "archive", lambda a: deactivate_article(s, a)
    m.delete_article(aid)
    assert active() == ["1001", "1002"]
    assert not [h for h in searcher.search("orthomosaic holes overlap", mode="lexical", chunking_config_id=cfg.config_id).hits
                if h.article_id == aid]


def test_partial_ingest_cannot_deactivate(settings):
    from types import SimpleNamespace

    from kb.ingestion.pipeline import ingest

    conn = SimpleNamespace(autocommit=True)
    for kw in ({"partial_source": True}, {"partial_source": True, "inventory": object(), "deactivate_missing": True}):
        with pytest.raises(ValueError, match="partial_source"):
            ingest(conn, settings, profiles=[], embedder_factory=None, **kw)


# ---------------------------------------------------------------------------------------- HTTP endpoints
def test_second_service_on_the_same_port_is_refused(up_settings):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from kb.service import build_server

    s = dataclasses.replace(up_settings, service_token="t" * 32)
    # The plain server is what versions before this check used.
    for first in (build_server(s, port=0, load_engine=False), ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)):
        try:
            with pytest.raises(SystemExit, match="already running"):
                build_server(s, port=first.server_address[1], load_engine=False)
        finally:
            first.server_close()


def test_upload_endpoints(up_settings, tmp_path):
    from kb.service import build_server

    s = dataclasses.replace(up_settings, service_token="t" * 32, sync_archive_root=tmp_path / "archive")
    httpd = build_server(s, port=0, load_engine=False)
    httpd.uploads.index = lambda inv: {"status": "succeeded"}
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def req(method, path, body=None, **headers):
        r = urllib.request.Request(base + path, data=body, method=method, headers={"X-KB-Token": "t" * 32, **headers})
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                raw = resp.read()
                return resp.status, json.loads(raw) if resp.headers["Content-Type"].startswith("application/json") else raw
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        data = docx_bytes(tmp_path)
        code, d = req("POST", "/uploads", data, **{"X-File-Name": "Dr%C3%B6ne.docx"})
        assert code == 201 and d["fileName"] == "Dröne.docx" and str(tmp_path) not in json.dumps(d)
        assert req("POST", "/uploads", data, **{"X-File-Name": "a.exe"})[1]["code"] == "UNSUPPORTED_TYPE"
        assert req("GET", f"/uploads/{d['id']}/images/img-001.png")[1].startswith(b"\x89PNG")
        assert req("GET", f"/uploads/{d['id']}/images/img-999.png")[0] == 404
        bad = json.dumps({"title": "Drone", "folder": ["..", ".."]}).encode()
        assert req("POST", f"/uploads/{d['id']}/publish", bad)[1]["code"] == "INVALID_FOLDER"
        assert req("POST", f"/uploads/{d['id']}/publish", json.dumps({"title": "Drone", "folder": LEAD}).encode())[0] == 202
        assert wait(httpd.uploads, d["id"])["status"] == "published"
        assert req("GET", f"/uploads/{d['id']}")[1]["published"]["title"] == "Drone"
        assert req("DELETE", f"/uploads/{d['id']}")[0] == 200
        assert req("DELETE", "/articles/1001")[1]["code"] == "NOT_AN_UPLOAD"
        assert req("DELETE", "/articles/..%2F1001")[0] == 404
        httpd.uploads.deactivate = lambda aid: None
        assert req("DELETE", f"/articles/{d['articleId']}")[1]["ok"] is True
        assert req("DELETE", f"/articles/{d['articleId']}")[1]["code"] == "NOT_FOUND"
        assert req("GET", f"/uploads/{d['id']}")[0] == 404
        httpd.uploads.index = None
        code, d = req("POST", "/uploads", docx_bytes(tmp_path, extra="A new closing remark"), **{"X-File-Name": "n.docx"})
        code, err = req("POST", f"/uploads/{d['id']}/publish", json.dumps({"title": "New", "folder": LEAD}).encode())
        assert code == 503 and err["code"] == "INDEX_UNAVAILABLE"
    finally:
        httpd.shutdown()
