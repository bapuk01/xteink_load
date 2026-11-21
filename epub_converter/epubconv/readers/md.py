"""Markdown -> HTML (python-markdown) -> blocks."""
from __future__ import annotations

import re

from ..model import Book, ConvertError, Source
from ..structure import chapterize
from ..textutil import decode_text
from .html import html_to_blocks

_FRONT = re.compile(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.S)


def _front_matter(text: str) -> tuple[dict[str, str], str]:
    m = _FRONT.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() and not line.startswith((" ", "\t")):
            meta[k.strip().lower()] = v.strip().strip("\"'")
    return meta, text[m.end():]


def read(book: Book, src: Source) -> None:
    try:
        import markdown
    except ImportError as e:  # pragma: no cover - only when run from source without the dependency
        raise ConvertError("Для Markdown нужен пакет markdown (pip install markdown)") from e

    text, _enc = decode_text(src.data, forced=book.options.encoding)
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    meta, text = _front_matter(text)
    html = markdown.markdown(text, extensions=["extra", "sane_lists"], output_format="html")
    blocks, _info = html_to_blocks(book, f"<html><body>{html}</body></html>", src.base_dir)

    book.title = meta.get("title", "")
    book.author = meta.get("author") or meta.get("authors") or ""
    book.language = meta.get("lang") or meta.get("language") or ""
    book.description = meta.get("description") or meta.get("summary") or ""
    book.chapters = chapterize(blocks, book.options.split_chapters)
