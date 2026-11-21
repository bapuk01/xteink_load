"""OpenDocument text (.odt)."""
from __future__ import annotations

import io
import posixpath
import zipfile

from lxml import etree

from ..model import Book, ConvertError, Source
from ..structure import chapterize
from ..xb import add_text, el, has_content, sub

TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
STYLE = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
FO = "{urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0}"
DRAW = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
XLINK = "{http://www.w3.org/1999/xlink}"
META = "{urn:oasis:names:tc:opendocument:xmlns:meta:1.0}"
DC = "{http://purl.org/dc/elements/1.1/}"
OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"


class _Odt:
    def __init__(self, book: Book, z: zipfile.ZipFile, root):
        self.book = book
        self.z = z
        self.bold: set[str] = set()
        self.italic: set[str] = set()
        self.ordered: set[str] = set()
        for s in root.iter(STYLE + "style"):
            tp = s.find(STYLE + "text-properties")
            if tp is not None:
                name = s.get(STYLE + "name")
                if tp.get(FO + "font-weight") == "bold":
                    self.bold.add(name)
                if tp.get(FO + "font-style") == "italic":
                    self.italic.add(name)
        for s in root.iter(TEXT + "list-style"):
            if s.find(TEXT + "list-level-style-number") is not None:
                self.ordered.add(s.get(STYLE + "name"))

    def inline(self, src, dst) -> None:
        add_text(dst, src.text)
        for ch in src:
            tag = ch.tag
            if tag == TEXT + "span":
                name = ch.get(TEXT + "style-name")
                target = dst
                if name in self.bold:
                    target = sub(target, "strong")
                if name in self.italic:
                    target = sub(target, "em")
                self.inline(ch, target)
            elif tag == TEXT + "s":
                add_text(dst, " " * int(ch.get(TEXT + "c") or 1))
            elif tag == TEXT + "tab":
                add_text(dst, "    ")
            elif tag == TEXT + "line-break":
                etree.SubElement(dst, "br")
            elif tag in (TEXT + "a", TEXT + "bookmark-ref"):
                self.inline(ch, dst)
            elif tag == TEXT + "note":
                pass  # footnotes are not carried over
            elif tag == DRAW + "frame" or tag == DRAW + "image":
                pass  # images are handled at paragraph level
            elif tag in (TEXT + "bookmark", TEXT + "bookmark-start", TEXT + "bookmark-end"):
                pass
            else:
                self.inline(ch, dst)
            add_text(dst, ch.tail)

    def images(self, p) -> list:
        out = []
        for im in p.iter(DRAW + "image"):
            href = im.get(XLINK + "href") or ""
            try:
                data = self.z.read(posixpath.normpath(href))
            except KeyError:
                continue
            name = self.book.add_image(data)
            if name:
                holder = el("p", cls="img")
                sub(holder, "img", src=f"../images/{name}", alt="")
                out.append(holder)
        return out

    def paragraph(self, p, tag: str, out: list) -> None:
        blk = el(tag)
        self.inline(p, blk)
        if has_content(blk):
            out.append(blk)
        out.extend(self.images(p))

    def blocks(self, parent, out: list) -> None:
        for c in parent:
            tag = c.tag
            if tag == TEXT + "p":
                self.paragraph(c, "p", out)
            elif tag == TEXT + "h":
                level = c.get(TEXT + "outline-level") or "1"
                self.paragraph(c, f"h{min(int(level), 6)}" if level.isdigit() else "h1", out)
            elif tag == TEXT + "list":
                kind = "ol" if c.get(TEXT + "style-name") in self.ordered else "ul"
                out.append(self.list(c, kind))
            elif tag == TABLE + "table":
                out.append(self.table(c))
            elif tag in (TEXT + "section", TEXT + "index-body", TEXT + "table-of-content"):
                if tag != TEXT + "table-of-content":
                    self.blocks(c, out)

    def list(self, lst, kind: str):
        ul = el(kind)
        for item in lst:
            if item.tag not in (TEXT + "list-item", TEXT + "list-header"):
                continue
            li = sub(ul, "li")
            inner: list = []
            self.blocks(item, inner)
            for b in inner:
                if b.tag == "p" and b.get("class") is None:
                    if len(li) or li.text:
                        etree.SubElement(li, "br")
                    add_text(li, b.text)
                    for ch in list(b):
                        li.append(ch)
                else:
                    li.append(b)
        return ul

    def table(self, tbl):
        t = el("table")
        for row in tbl.iter(TABLE + "table-row"):
            tr = sub(t, "tr")
            for cell in row.findall(TABLE + "table-cell"):
                td = sub(tr, "td")
                span = cell.get(TABLE + "number-columns-spanned")
                if span and span.isdigit() and span != "1":
                    td.set("colspan", span)
                inner: list = []
                self.blocks(cell, inner)
                for b in inner:
                    if len(td) or td.text:
                        etree.SubElement(td, "br")
                    add_text(td, b.text)
                    for ch in list(b):
                        td.append(ch)
        return t


def read(book: Book, src: Source) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(src.data))
        content = etree.fromstring(z.read("content.xml"), etree.XMLParser(huge_tree=True, resolve_entities=False))
    except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError) as e:
        raise ConvertError("Файл повреждён или это не .odt") from e
    body = content.find(f"{OFFICE}body/{OFFICE}text")
    if body is None:
        raise ConvertError("В файле нет текста документа (это не .odt)")
    od = _Odt(book, z, content)
    blocks: list = []
    od.blocks(body, blocks)

    try:
        meta = etree.fromstring(z.read("meta.xml"))
        for e in meta.iter():
            if not isinstance(e.tag, str) or not (e.text or "").strip():
                continue
            if e.tag == DC + "title":
                book.title = e.text.strip()
            elif e.tag == DC + "creator" and not book.author:
                book.author = e.text.strip()
            elif e.tag == DC + "language":
                book.language = e.text.strip().split("-")[0].lower()
    except (KeyError, etree.XMLSyntaxError):
        pass
    book.chapters = chapterize(blocks, book.options.split_chapters)
