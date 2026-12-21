"""Extract one uploaded file. Runs in its own process (see ``run_isolated``) so that a malformed or
very slow document can never block or crash the search service.

    python -m kb.uploads.extract <file> <kind> <output dir> <image prefix>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from kb.config import PROJECT_ROOT
from kb.uploads.document import (Document, ExtractionError, Heading, ImageSink, ListItem, Table, check_text,
                                 settle_headings, to_markdown)

TIMEOUT_S = 180
MAX_MARKDOWN = 2 * 1024 * 1024


def extract(path: Path, kind: str, out_dir: Path, image_prefix: str) -> dict:
    sink = ImageSink(out_dir / "images")
    if kind == "pdf":
        from kb.uploads.pdf_file import extract_pdf

        doc: Document = extract_pdf(path, sink)
    elif kind in ("csv", "xlsx"):
        from kb.uploads.sheet_file import extract_csv, extract_xlsx

        doc = extract_csv(path) if kind == "csv" else extract_xlsx(path)
    else:
        from kb.uploads.docx_file import extract_docx

        doc = extract_docx(path, sink, image_prefix)
    # A spreadsheet can be mostly numbers: its column names are enough.
    words = check_text(doc.blocks, len(sink.images) + sum(sink.skipped.values()), *((2,) if kind in ("csv", "xlsx") else ()))
    settle_headings(doc)
    markdown = to_markdown(doc.blocks, image_prefix)
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN:
        raise ExtractionError("TOO_LARGE", "This document has too much text for one article. Split it into smaller files.")
    doc.warnings += [f"{n} image(s) skipped: {reason}." for reason, n in sink.skipped.items()]

    def count(cls) -> int:
        return sum(isinstance(b, cls) for b in doc.blocks)

    return {"title": doc.title, "markdown": markdown, "images": sink.images, "warnings": doc.warnings,
            "stats": {"pages": doc.pages, "ocrPages": doc.ocr_pages, "words": words, "headings": count(Heading), "tables": count(Table),
                      "listItems": count(ListItem), "images": len(sink.images)}}


def run_isolated(path: Path, kind: str, out_dir: Path, image_prefix: str, timeout: float = TIMEOUT_S,
                 env: dict[str, str] | None = None) -> dict:
    result = out_dir / "extracted.json"
    try:
        subprocess.run([sys.executable, "-m", "kb.uploads.extract", str(path), kind, str(out_dir), image_prefix],
                       cwd=PROJECT_ROOT, timeout=timeout, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False, env={**os.environ, **(env or {})})
    except subprocess.TimeoutExpired:
        raise ExtractionError("TOO_LARGE", "Reading this document took too long. Split it into smaller files.") from None
    try:
        data = json.loads(result.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ExtractionError("CORRUPT", "This document could not be read. It may be damaged.") from None
    if "error" in data:
        raise ExtractionError(data["error"]["code"], data["error"]["message"])
    return data


def main(argv: list[str]) -> None:
    path, kind, out_dir, prefix = Path(argv[0]), argv[1], Path(argv[2]), argv[3]
    try:
        data = extract(path, kind, out_dir, prefix)
    except ExtractionError as exc:
        data = {"error": {"code": exc.code, "message": str(exc)}}
    (out_dir / "extracted.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
