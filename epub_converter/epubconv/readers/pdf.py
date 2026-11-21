"""PDF with a text layer (scans need OCR first and are rejected with a clear message)."""
from __future__ import annotations

import io
import re
from collections import Counter

from ..model import Book, ConvertError, Source
from ..textutil import chapters_from_paragraphs, split_paragraphs

_DIGITS = re.compile(r"\d+")


def _strip_page_furniture(pages: list[list[str]]) -> None:
    """Remove page numbers and running headers/footers (lines repeated on many pages)."""
    if len(pages) < 3:
        for lines in pages:
            for pos in (0, -1):
                if lines and re.fullmatch(r"[\s\-–—]*\d{1,4}[\s\-–—]*", lines[pos]):
                    lines.pop(pos)
        return
    norm = lambda s: _DIGITS.sub("#", s.strip())  # noqa: E731
    count: Counter = Counter()
    for lines in pages:
        for l in lines[:2] + lines[-2:]:
            if l.strip() and len(l.strip()) <= 70:  # running headers are short; body lines are not
                count[norm(l)] += 1
    limit = max(3, int(len(pages) * 0.4))
    repeated = {k for k, v in count.items() if v >= limit}
    for lines in pages:
        while lines and (norm(lines[0]) in repeated or re.fullmatch(r"[\s\-–—]*#?[\s\-–—]*", norm(lines[0]))):
            lines.pop(0)
        while lines and (norm(lines[-1]) in repeated or re.fullmatch(r"[\s\-–—]*#?[\s\-–—]*", norm(lines[-1]))):
            lines.pop()


def read(book: Book, src: Source) -> None:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as e:  # pragma: no cover
        raise ConvertError("Для PDF нужен пакет pypdf (pip install pypdf)") from e

    try:
        reader = PdfReader(io.BytesIO(src.data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                pass
            if reader.is_encrypted:
                raise ConvertError("PDF защищён паролем")
        pages: list[list[str]] = []
        for page in reader.pages:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            pages.append([l for l in text.replace("\r", "").split("\n")])
        meta = reader.metadata
    except PdfReadError as e:
        raise ConvertError(f"Не удалось прочитать PDF: {e}") from e

    _strip_page_furniture(pages)
    text = "\n".join("\n".join(lines) for lines in pages)
    if len(re.sub(r"\s", "", text)) < 20:
        raise ConvertError("В PDF нет текстового слоя (похоже на скан). Нужно сначала распознать текст (OCR).")

    if meta is not None:
        if getattr(meta, "title", None):
            book.title = str(meta.title).strip()
        if getattr(meta, "author", None):
            book.author = str(meta.author).strip()
    paras = split_paragraphs(text, wrapped=True)
    book.chapters = chapters_from_paragraphs(paras, book.options.split_chapters)
