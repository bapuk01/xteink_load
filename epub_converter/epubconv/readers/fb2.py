"""FictionBook 2 (.fb2)."""
from __future__ import annotations

import base64
import re
from typing import Optional

from lxml import etree

from ..model import Book, Chapter, ConvertError, Source
from ..textutil import decode_text
from ..xb import add_text, clean, el, safe_id, sub, text_of

_XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
_DECLARED = re.compile(rb"^\s*<\?xml[^>]*encoding=[\"']([\w.-]+)[\"']", re.I)


def _href(e) -> str:
    for k, v in e.attrib.items():
        if k.endswith("href"):
            return v
    return ""


def _text(e) -> str:
    return text_of(e) if e is not None else ""


class _Fb2:
    def __init__(self, book: Book, root):
        self.book = book
        self.root = root
        self.binaries: dict[str, bytes] = {}
        for b in root.iter("binary"):
            try:
                self.binaries[b.get("id", "")] = base64.b64decode("".join((b.text or "").split()))
            except Exception:
                pass
        self.refs = {_href(a)[1:] for a in root.iter("a") if _href(a).startswith("#")}
        self.chapters: list[Chapter] = []

    # ---- inline content
    def image_el(self, e) -> Optional[etree._Element]:
        data = self.binaries.get(_href(e).lstrip("#"))
        name = self.book.add_image(data) if data else None
        if not name:
            return None
        img = el("img", src=f"../images/{name}", alt=clean(e.get("alt") or ""))
        return img

    def inline(self, src, dst) -> None:
        add_text(dst, src.text)
        for ch in src:
            t = ch.tag if isinstance(ch.tag, str) else None
            if t in ("strong", "emphasis", "sub", "sup", "code", "strikethrough"):
                tag = {"emphasis": "em", "strikethrough": "s"}.get(t, t)
                child = sub(dst, tag)
                self.inline(ch, child)
            elif t == "a":
                href = _href(ch)
                if href.startswith("#") and len(href) > 1:
                    child = sub(dst, "a", href="#" + safe_id(href[1:]))
                    self.inline(ch, child)
                else:
                    self.inline(ch, dst)
            elif t == "image":
                img = self.image_el(ch)
                if img is not None:
                    dst.append(img)
            elif t is not None:  # style, unknown: keep the text
                self.inline(ch, dst)
            add_text(dst, ch.tail)

    def mark(self, src, dst) -> None:
        i = src.get("id")
        if i and i in self.refs:
            dst.set("id", safe_id(i))

    # ---- blocks
    def blocks(self, e, parent) -> None:
        t = e.tag if isinstance(e.tag, str) else None
        if t == "p":
            p = sub(parent, "p")
            self.mark(e, p)
            self.inline(e, p)
        elif t == "empty-line":
            sub(parent, "p", " ", cls="empty")
        elif t == "subtitle":
            p = sub(parent, "p", cls="subtitle")
            self.mark(e, p)
            self.inline(e, p)
        elif t == "text-author":
            p = sub(parent, "p", cls="author")
            self.inline(e, p)
        elif t in ("epigraph", "cite", "annotation"):
            bq = sub(parent, "blockquote", cls={"epigraph": "epigraph", "cite": "cite"}.get(t))
            for c in e:
                self.blocks(c, bq)
        elif t == "poem":
            poem = sub(parent, "div", cls="poem")
            for c in e:
                ct = c.tag if isinstance(c.tag, str) else None
                if ct == "title":
                    p = sub(poem, "p", cls="poem-title")
                    p.text = clean(_text(c))
                elif ct == "stanza":
                    st = sub(poem, "div", cls="stanza")
                    for v in c:
                        vt = v.tag if isinstance(v.tag, str) else None
                        if vt == "v":
                            self.inline(v, sub(st, "p"))
                        elif vt in ("title", "subtitle"):
                            sub(st, "p", clean(_text(v)), cls="subtitle")
                else:
                    self.blocks(c, poem)
        elif t == "table":
            table = sub(parent, "table")
            for tr in e.iter("tr"):
                row = sub(table, "tr")
                for td in tr:
                    if td.tag in ("td", "th"):
                        attrs = {k: td.get(k) for k in ("colspan", "rowspan") if (td.get(k) or "").isdigit()}
                        self.inline(td, sub(row, td.tag, **attrs))
        elif t == "image":
            img = self.image_el(e)
            if img is not None:
                sub(parent, "p", cls="img").append(img)
        elif t == "section":  # nested section inside a cite/epigraph: flatten
            for c in e:
                if c.tag != "title":
                    self.blocks(c, parent)

    def title_heading(self, title_el, level: int):
        h = el(f"h{min(level, 6)}")
        lines = 0
        for p in title_el:
            if p.tag != "p":
                continue
            if lines:
                etree.SubElement(h, "br")
            self.inline(p, h)
            lines += 1
        return h if "".join(h.itertext()).strip() else None

    # ---- sections
    def section(self, sec, depth: int) -> None:
        title_el = sec.find("title")
        h = self.title_heading(title_el, depth) if title_el is not None else None
        title = _text(title_el) if h is not None else ""
        holder = etree.Element("div")
        if sec.get("id") and sec.get("id") in self.refs:
            sub(holder, "p", id=safe_id(sec.get("id")))
        if h is not None:
            holder.append(h)
        cur = Chapter(title or "", list(holder), level=depth, in_toc=bool(title))
        self.chapters.append(cur)
        started = True
        for c in sec:
            t = c.tag if isinstance(c.tag, str) else None
            if t == "title":
                continue
            if t == "section":
                self.section(c, depth + 1)
                started = False
                continue
            if not started:  # content that follows a nested section
                cur = Chapter("", [], level=depth, in_toc=False)
                self.chapters.append(cur)
                started = True
            holder = etree.Element("div")
            self.blocks(c, holder)
            cur.blocks.extend(holder)

    def body(self, body) -> None:
        title_el = body.find("title")
        h = self.title_heading(title_el, 1) if title_el is not None else None
        holder = etree.Element("div")
        if h is not None:
            holder.append(h)
        for c in body:
            if c.tag in ("epigraph", "image"):
                self.blocks(c, holder)
        if len(holder):
            self.chapters.append(Chapter("", list(holder), level=1, in_toc=False))
        for c in body:
            if c.tag == "section":
                self.section(c, 1)

    def notes(self, body) -> Chapter:
        ru = (self.book.language or "ru").startswith(("ru", "uk", "be"))
        title = _text(body.find("title")) or ("Примечания" if ru else "Notes")
        blocks = [el("h1", title)]
        for sec in body.iter("section"):
            holder = etree.Element("div")
            for c in sec:
                if c.tag != "title" and c.tag != "section":
                    self.blocks(c, holder)
            label = _text(sec.find("title"))
            first = holder[0] if len(holder) else sub(holder, "p")
            if sec.get("id"):
                first.set("id", safe_id(sec.get("id")))
            if label:
                strong = el("strong", label + ". ")
                strong.tail = first.text
                first.text = None
                first.insert(0, strong)
            blocks.extend(holder)
        return Chapter(title, blocks, level=1)


def read(book: Book, src: Source) -> None:
    m = _DECLARED.match(src.data[:300])
    hint = m.group(1).decode("ascii") if m else None
    text, _enc = decode_text(src.data, forced=book.options.encoding, hint=hint)
    text = _XML_DECL.sub("", text.lstrip("﻿"))
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False, remove_blank_text=False)
    try:
        root = etree.fromstring(text.encode("utf-8"), parser)
    except etree.XMLSyntaxError as e:
        raise ConvertError(f"Не удалось разобрать FB2: {e}") from e
    if root is None:
        raise ConvertError("Файл не похож на FB2")
    for e in root.iter():
        if isinstance(e.tag, str) and "}" in e.tag:
            e.tag = e.tag.split("}", 1)[1]

    info = root.find("description/title-info")
    cover_id = ""
    if info is not None:
        book.title = _text(info.find("book-title"))
        authors = []
        for a in info.findall("author"):
            parts = [_text(a.find(k)) for k in ("first-name", "middle-name", "last-name")]
            name = " ".join(p for p in parts if p) or _text(a.find("nickname"))
            if name:
                authors.append(name)
        book.author = ", ".join(authors)
        book.language = (_text(info.find("lang")) or "").lower()
        book.description = _text(info.find("annotation"))
        cp = info.find("coverpage/image")
        if cp is not None:
            cover_id = _href(cp).lstrip("#")

    conv = _Fb2(book, root)
    notes_bodies = []
    for body in root.findall("body"):
        if (body.get("name") or "").lower() in ("notes", "comments"):
            notes_bodies.append(body)
        else:
            conv.body(body)
    book.chapters = conv.chapters
    for nb in notes_bodies:
        book.chapters.append(conv.notes(nb))

    if cover_id and conv.binaries.get(cover_id):
        book.set_cover(conv.binaries[cover_id])
