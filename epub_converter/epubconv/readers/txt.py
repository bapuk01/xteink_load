"""Plain text (any encoding)."""
from __future__ import annotations

from ..model import Book, Source
from ..textutil import chapters_from_paragraphs, decode_text, split_paragraphs


def read(book: Book, src: Source) -> None:
    text, _enc = decode_text(src.data, forced=book.options.encoding)
    paras = split_paragraphs(text)
    book.chapters = chapters_from_paragraphs(paras, book.options.split_chapters)
