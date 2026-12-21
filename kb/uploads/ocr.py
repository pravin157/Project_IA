"""Local text recognition for scanned PDF pages. Nothing leaves this computer and nothing is downloaded.

Two engines, both optional: the one built into Windows 10/11 (called through PowerShell) and the
``tesseract`` program when it is on PATH. ``KB_OCR_ENGINE`` picks one: ``auto`` (default), ``windows``,
``tesseract`` or ``off``. ``KB_OCR_LANG`` sets the language (``en-US`` for Windows, ``eng`` for Tesseract).
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image

ENGINES = ("auto", "windows", "tesseract", "off")
DPI = 200
MAX_SIDE_PX = 9000  # the Windows engine accepts up to 10,000 pixels
THICK = 8  # pixels; a thicker "line" is an area
TIMEOUT_S = 90  # for one call (the PDF reader sends ten pages at a time)
_SCRIPT = Path(__file__).with_name("windows_ocr.ps1")


class OcrUnavailable(Exception):
    """No engine on this computer, or the engine failed. Never contains document text."""


Word = tuple[str, float, float, float, float]  # text, left, top, width, height in pixels


@dataclass
class OcrLine:
    text: str
    box: tuple[float, float, float, float]  # pixels


def _powershell() -> str | None:
    if sys.platform != "win32":
        return None
    path = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return str(path) if path.is_file() else None


def engine_name() -> str | None:
    """The engine that would be used, or None."""
    want = os.environ.get("KB_OCR_ENGINE", "").strip().lower() or "auto"
    if want not in ENGINES:
        raise OcrUnavailable(f"KB_OCR_ENGINE must be one of {', '.join(ENGINES)}")
    if want in ("auto", "tesseract") and shutil.which("tesseract"):
        return "tesseract"
    if want in ("auto", "windows") and _powershell():
        return "windows"
    return None


def _long_runs(dark: np.ndarray, length: int) -> np.ndarray:
    """Pixels that belong to a horizontal dark run of at least ``length``."""
    out = np.zeros_like(dark)
    rows = np.flatnonzero(np.count_nonzero(dark, axis=1) >= length)  # most rows cannot contain one
    if len(rows):
        total = np.cumsum(np.pad(dark[rows], ((0, 0), (1, 0))), axis=1, dtype=np.int32)
        starts = total[:, length:] - total[:, :-length] == length
        total = np.cumsum(np.pad(starts, ((0, 0), (length, length - 1))), axis=1, dtype=np.int32)
        out[rows] = total[:, length:] - total[:, :-length] > 0
    return out


def _blocks(dark: np.ndarray) -> np.ndarray:
    """Solid dark areas (a coloured banner, a photo), which are not lines. Works on tiles of THICK pixels."""
    h, w = dark.shape[0] // THICK, dark.shape[1] // THICK
    full = dark[:h * THICK, :w * THICK].reshape(h, THICK, w, THICK).all(axis=(1, 3))
    if not full.any():
        return np.zeros_like(dark)
    near = np.pad(full, 1)
    near = near[:-2] | near[1:-1] | near[2:]
    near = near[:, :-2] | near[:, 1:-1] | near[:, 2:]
    out = near.repeat(THICK, axis=0).repeat(THICK, axis=1)
    return np.pad(out, ((0, dark.shape[0] - h * THICK), (0, dark.shape[1] - w * THICK)), mode="edge")


def remove_rules(png: bytes) -> tuple[bytes, np.ndarray]:
    """Erase the lines of ruled tables and return where the vertical ones were.

    The Windows engine skips text inside ruled cells, and columns are easier to tell apart by their rules.
    """
    with Image.open(io.BytesIO(png)) as im:
        gray = np.asarray(im.convert("L")).copy()
    dark = gray < 160
    if min(dark.shape) > THICK:
        dark &= ~_blocks(dark)
    long = round(0.45 * DPI)  # longer than any stroke of a letter up to about 50 points
    across, down = _long_runs(dark, long), _long_runs(dark.T, long)
    # Shorter vertical lines (the side of one cell) only count when they end at a horizontal line.
    sides = _long_runs(dark.T, round(0.15 * DPI)) & ~down
    edges = np.diff(np.pad(sides, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    for (x, top), (_, bottom) in zip(np.argwhere(edges == 1), np.argwhere(edges == -1)):
        near = slice(max(0, x - 3), x + 4)
        if across[max(0, top - 4):top + 5, near].any() and across[max(0, bottom - 5):bottom + 4, near].any():
            down[x, top:bottom] = True
    down = down.T
    rules = across | down
    if not rules.any():
        return png, down
    wide = rules.copy()  # the soft edge of a line as well
    for n in (1, 2):
        wide[n:] |= rules[:-n]
        wide[:-n] |= rules[n:]
        wide[:, n:] |= rules[:, :-n]
        wide[:, :-n] |= rules[:, n:]
    gray[wide] = 255
    out = io.BytesIO()
    Image.fromarray(gray).save(out, "PNG", compress_level=1)
    return out.getvalue(), down


def _cells(words: list[Word], down: np.ndarray) -> list[list[Word]]:
    """Cut a line where a vertical rule stood between two words."""
    out = [[words[0]]]
    for prev, w in zip(words, words[1:]):
        y = int(prev[2] + prev[4] / 2)
        if down[max(0, y - 2):y + 3, int(prev[1] + prev[3] * 0.8):max(0, int(w[1] + w[3] * 0.2))].any():
            out.append([])
        out[-1].append(w)
    return out


def _straighten(lines: list[list[Word]]) -> list[list[Word]]:
    """Turn a tilted page back, using the slope of its longest lines."""
    slopes = []
    for words in lines:
        (_, x0, y0, w0, h0), (_, x1, y1, w1, h1) = words[0], words[-1]
        if x1 - x0 > 15 * max(h0, h1):
            slopes.append((y1 + h1 / 2 - y0 - h0 / 2) / (x1 + w1 / 2 - x0 - w0 / 2))
    slope = median(slopes) if slopes else 0.0
    if not 0.002 < abs(slope) < 0.2:
        return lines
    return [[(t, x + slope * (y + h / 2), y - slope * (x + w / 2), w, h) for t, x, y, w, h in words] for words in lines]


def _joined(words: list[Word]) -> str:
    """The Windows engine often splits numbers ("1 1 0", "21 :30", "1 ."): join them when the gap is small."""
    text = words[0][0]
    for prev, w in zip(words, words[1:]):
        gap = w[1] - (prev[1] + prev[3])
        number = (re.search(r"\d$", prev[0]) and re.match(r"[\d.,:%]", w[0])
                  or re.search(r"\d[.,:]$", prev[0]) and w[0][0].isdigit())
        text += w[0] if number and gap < 0.45 * max(prev[4], w[4]) else " " + w[0]
    return text


def _line(words: list[Word]) -> OcrLine:
    return OcrLine(_joined(words), (min(w[1] for w in words), min(w[2] for w in words),
                                    max(w[1] + w[3] for w in words), max(w[2] + w[4] for w in words)))


def _windows(files: list[Path], folder: Path) -> list[list[list[Word]]]:
    listing, out = folder / "pages.txt", folder / "ocr.json"
    listing.write_text("\n".join(str(f) for f in files), encoding="utf-8")
    cmd = [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(_SCRIPT),
           "-List", str(listing), "-Out", str(out)]
    if lang := os.environ.get("KB_OCR_LANG"):
        cmd += ["-Language", lang]
    r = subprocess.run(cmd, timeout=TIMEOUT_S, stdin=subprocess.DEVNULL, capture_output=True, check=False)
    if r.returncode or not out.is_file():
        raise OcrUnavailable("no OCR language is installed in Windows" if r.returncode == 3 else "Windows OCR failed")
    pages = json.loads(out.read_text(encoding="utf-8"))["pages"]
    return [[[tuple(w) for w in ln["words"]] for ln in p["lines"] if ln["words"]] for p in pages]


def parse_tesseract_tsv(tsv: str) -> list[list[Word]]:
    lines: dict[tuple, list[Word]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "5" and row["text"].strip() and float(row["conf"]) >= 30:
            lines.setdefault(tuple(int(row[k]) for k in ("block_num", "par_num", "line_num")), []).append(
                (row["text"], *(float(row[k]) for k in ("left", "top", "width", "height"))))
    return list(lines.values())


def _tesseract(files: list[Path], _folder: Path) -> list[list[list[Word]]]:
    out = []
    for f in files:
        r = subprocess.run(["tesseract", str(f), "stdout", "--dpi", str(DPI), "-l", os.environ.get("KB_OCR_LANG") or "eng", "tsv"],
                           timeout=TIMEOUT_S, stdin=subprocess.DEVNULL, capture_output=True, check=False)
        if r.returncode:
            raise OcrUnavailable("Tesseract failed")
        out.append(parse_tesseract_tsv(r.stdout.decode("utf-8", "replace")))
    return out


def recognize(images: list[bytes]) -> list[list[OcrLine]]:
    """Text lines of each grayscale PNG, with boxes in pixels."""
    engine = engine_name()
    if engine is None:
        raise OcrUnavailable("no OCR engine is available")
    with tempfile.TemporaryDirectory(prefix="kb-ocr-") as tmp:
        folder = Path(tmp)
        files, rules = [], []
        for i, data in enumerate(images):
            clean, down = remove_rules(data)
            rules.append(down)
            files.append(folder / f"page-{i:04d}.png")
            files[-1].write_bytes(clean)
        try:
            pages = {"windows": _windows, "tesseract": _tesseract}[engine](files, folder)
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
            raise OcrUnavailable(f"text recognition failed ({type(exc).__name__})") from None
    if len(pages) != len(images):
        raise OcrUnavailable("text recognition returned the wrong number of pages")
    return [[_line(ln) for ln in _straighten([c for words in page for c in _cells(words, down)])]
            for page, down in zip(pages, rules)]
