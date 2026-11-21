"""HTML (and Markdown, via HTML) -> clean block list."""
from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, unquote_to_bytes

import lxml.html
from lxml import etree

from ..model import Book, Source
from ..structure import chapterize
from ..textutil import decode_text
from ..xb import add_text, clean, has_content, safe_id

_SKIP = {
    "script", "style", "head", "title", "meta", "link", "noscript", "iframe", "object", "embed", "svg",
    "math", "form", "button", "select", "textarea", "input", "template", "audio", "video", "canvas",
    "map", "nav",
}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_PARAGRAPHS = {"p", "dt", "dd", "caption", "figcaption", "address", "summary", "legend"}
_CONTAINERS = {
    "html", "body", "div", "section", "article", "main", "header", "footer", "aside", "figure",
    "center", "dl", "details", "fieldset", "thead", "tbody", "tfoot", "colgroup", "hgroup",
}
_INLINE = {
    "em": "em", "i": "em", "cite": "em", "dfn": "em", "var": "em",
    "strong": "strong", "b": "strong",
    "code": "code", "tt": "code", "kbd": "code", "samp": "code",
    "sup": "sup", "sub": "sub", "s": "s", "strike": "s", "del": "s",
}
_WS = re.compile(r"[ \t\r\n\f\v]+")


def _rstrip(e) -> None:
    """Strip trailing whitespace at the very end of an element."""
    while True:
        if len(e):
            last = e[-1]
            if last.tail:
                t = last.tail.rstrip(" \t\r\n\f\v")
                last.tail = t or None
                if t:
                    return
            if last.tag in ("br", "img"):
                return
            e = last
        else:
            if e.text:
                e.text = e.text.rstrip(" \t\r\n\f\v") or None
            return


def _unwrap_single_p(e) -> None:
    """<li><p>text</p></li> -> <li>text</li>"""
    if len(e) == 1 and e[0].tag == "p" and not (e.text or "").strip() and not (e[0].tail or "").strip():
        p = e[0]
        e.text = p.text
        for ch in list(p):
            e.append(ch)
        e.remove(p)


def load_image_bytes(src: str, base: Optional[Path]) -> Optional[bytes]:
    src = (src or "").strip()
    if not src:
        return None
    if src.startswith("data:"):
        m = re.match(r"data:[^,]*?(;base64)?,(.*)$", src, re.S)
        if not m:
            return None
        try:
            return base64.b64decode(m.group(2)) if m.group(1) else unquote_to_bytes(m.group(2))
        except Exception:
            return None
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:(?!\\)", src) and not re.match(r"^[a-zA-Z]:[\\/]", src):
        return None  # http:, ftp:, ... - never touch the network
    if base is None:
        return None
    try:
        path = (base / unquote(src.split("#")[0].split("?")[0])).resolve()
        if path.is_file() and path.stat().st_size <= 30_000_000:
            return path.read_bytes()
    except OSError:
        pass
    return None


class Walker:
    def __init__(self, book: Book, base: Optional[Path], refs: set[str]):
        self.book = book
        self.base = base
        self.refs = refs
        self.root = etree.Element("div")
        self.container = self.root
        self.cur = None  # open paragraph-like element
        self.inline = None  # element receiving inline content
        self.started = False
        self.pre = False

    # ---- block bookkeeping
    def flush(self) -> None:
        cur = self.cur
        if cur is None:
            return
        self.cur = self.inline = None
        if cur.tag != "pre":
            _rstrip(cur)
        if not has_content(cur):
            parent = cur.getparent()
            if parent is not None:
                parent.remove(cur)

    def start(self, tag: str):
        self.flush()
        parent = self.container
        if parent.tag in ("ul", "ol"):  # stray content directly inside a list
            parent = etree.SubElement(parent, "li")
        e = etree.SubElement(parent, tag)
        self.cur = self.inline = e
        self.started = self.pre
        return e

    def text(self, s: Optional[str]) -> None:
        if not s:
            return
        s = clean(s)
        if not self.pre:
            s = _WS.sub(" ", s)
        if self.cur is None:
            if not s.strip():
                return
            self.start("p")
        if not self.started:
            s = s.lstrip(" \t\r\n\f\v")
            if not s:
                return
            self.started = True
        add_text(self.inline, s)

    def anchor(self, raw_id: Optional[str]) -> Optional[str]:
        return safe_id(raw_id) if raw_id and raw_id in self.refs else None

    def drop_anchor(self, a: Optional[str]) -> None:
        if a:
            if self.cur is None:
                self.start("p")
            self.started = True
            etree.SubElement(self.inline, "span").set("id", a)

    # ---- traversal
    def children(self, n) -> None:
        self.text(n.text)
        for ch in n:
            self.node(ch)
            self.text(ch.tail)

    def switch(self, tag: str, **attrs):
        """Open a nested structural container (blockquote, ul, li, table...)."""
        self.flush()
        parent = self.container
        if parent.tag in ("ul", "ol") and tag != "li":
            parent = etree.SubElement(parent, "li")
        e = etree.SubElement(parent, tag)
        for k, v in attrs.items():
            e.set(k, v)
        saved, self.container = self.container, e
        return e, saved

    def node(self, n) -> None:
        tag = n.tag
        if not isinstance(tag, str):
            return
        tag = tag.lower()
        if tag in _SKIP:
            return
        anchor = self.anchor(n.get("id") or (n.get("name") if tag == "a" else None))

        if tag in _HEADINGS:
            e = self.start(tag)
            if anchor:
                e.set("id", anchor)
            self.children(n)
            self.flush()
        elif tag in _PARAGRAPHS:
            e = self.start("p")
            if anchor:
                e.set("id", anchor)
            self.children(n)
            self.flush()
        elif tag in _CONTAINERS:
            self.flush()
            self.drop_anchor(anchor)
            self.flush()
            self.children(n)
            self.flush()
        elif tag == "blockquote":
            e, saved = self.switch("blockquote")
            self.children(n)
            self.flush()
            self.container = saved
            if not has_content(e):
                e.getparent().remove(e)
        elif tag in ("ul", "ol"):
            e, saved = self.switch(tag)
            self.children(n)
            self.flush()
            self.container = saved
            if not len(e):
                e.getparent().remove(e)
        elif tag == "li":
            e, saved = self.switch("li")
            if anchor:
                e.set("id", anchor)
            self.children(n)
            self.flush()
            self.container = saved
            _unwrap_single_p(e)
            if not has_content(e):
                e.getparent().remove(e)
        elif tag == "table":
            e, saved = self.switch("table")
            self.children(n)
            self.flush()
            self.container = saved
            if not len(e):
                e.getparent().remove(e)
        elif tag == "tr":
            e, saved = self.switch("tr")
            self.children(n)
            self.container = saved
        elif tag in ("td", "th"):
            if self.container.tag != "tr":  # cell outside of a row: make a row
                row, saved_row = self.switch("tr")
                self.node_cell(n, tag)
                self.container = saved_row
            else:
                self.node_cell(n, tag)
        elif tag == "pre":
            e = self.start("pre")
            self.pre = True
            self.started = True
            self.children(n)
            self.pre = False
            if e.text and e.text.startswith("\n"):
                e.text = e.text[1:]
            self.flush()
        elif tag == "hr":
            self.flush()
            etree.SubElement(self.container, "hr")
        elif tag == "br":
            self.line_break()
        elif tag == "img":
            self.image(n)
        elif tag == "a":
            href = (n.get("href") or "").strip()
            self.drop_anchor(anchor if not href.startswith("#") else None)
            if href.startswith("#") and len(href) > 1:
                if self.cur is None:
                    self.start("p")
                self.started = True
                a = etree.SubElement(self.inline, "a")
                a.set("href", "#" + safe_id(href[1:]))
                if anchor:
                    a.set("id", anchor)
                saved_inline, self.inline = self.inline, a
                self.children(n)
                self.inline = saved_inline
            else:
                self.children(n)
        elif tag in _INLINE:
            self.drop_anchor(anchor)
            if self.cur is None:
                if not "".join(n.itertext()).strip() and not len(n):
                    return
                self.start("p")
            e = etree.SubElement(self.inline, _INLINE[tag])
            saved_inline, self.inline = self.inline, e
            self.children(n)
            self.inline = saved_inline
        else:  # span, font, u, small, unknown tags: keep the text only
            self.drop_anchor(anchor)
            self.children(n)

    def node_cell(self, n, tag: str) -> None:
        attrs = {}
        for k in ("colspan", "rowspan"):
            v = (n.get(k) or "").strip()
            if v.isdigit() and v != "1":
                attrs[k] = v
        e, saved = self.switch(tag, **attrs)
        self.children(n)
        self.flush()
        self.container = saved
        _unwrap_single_p(e)

    def line_break(self) -> None:
        if self.cur is None or self.inline is None:
            return
        # two <br> in a row = paragraph break, as old-school HTML uses them
        if len(self.inline) and self.inline[-1].tag == "br" and not (self.inline[-1].tail or "").strip():
            self.inline.remove(self.inline[-1])
            tag = self.cur.tag
            self.flush()
            if tag == "p":
                self.start("p")
            return
        etree.SubElement(self.inline, "br")

    def image(self, n) -> None:
        data = load_image_bytes(n.get("src"), self.base)
        name = self.book.add_image(data) if data else None
        if not name:
            return
        self.flush()
        parent = self.container
        if parent.tag in ("ul", "ol"):
            parent = etree.SubElement(parent, "li")
        p = etree.SubElement(parent, "p")
        p.set("class", "img")
        img = etree.SubElement(p, "img")
        img.set("src", f"../images/{name}")
        img.set("alt", clean(n.get("alt") or ""))


_XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>", re.I)
_CHARSET = re.compile(rb"charset\s*=\s*[\"']?\s*([\w.:-]+)", re.I)


def html_to_blocks(book: Book, html: str, base: Optional[Path]) -> tuple[list, dict]:
    """Convert an HTML string to blocks. Also returns {'title','author','lang'} found in <head>."""
    html = _XML_DECL.sub("", html.lstrip("﻿"))
    info = {"title": "", "author": "", "lang": ""}
    try:
        doc = lxml.html.document_fromstring(html)
    except (etree.ParserError, ValueError):
        return [], info
    t = doc.find(".//title")
    if t is not None and t.text:
        info["title"] = re.sub(r"\s+", " ", t.text).strip()
    for m in doc.iter("meta"):
        if (m.get("name") or "").lower() == "author" and m.get("content"):
            info["author"] = m.get("content").strip()
    info["lang"] = (doc.get("lang") or doc.get("{http://www.w3.org/XML/1998/namespace}lang") or "").strip()

    refs = set()
    for a in doc.iter("a"):
        h = a.get("href") or ""
        if h.startswith("#") and len(h) > 1:
            refs.add(h[1:])
    body = doc.find("body")
    w = Walker(book, base, refs)
    w.children(body if body is not None else doc)
    w.flush()
    blocks = list(w.root)
    for b in blocks:
        b.tail = None
    return blocks, info


def read(book: Book, src: Source) -> None:
    m = _CHARSET.search(src.data[:4096])
    hint = m.group(1).decode("ascii", "ignore") if m else None
    text, _enc = decode_text(src.data, forced=book.options.encoding, hint=hint)
    blocks, info = html_to_blocks(book, text, src.base_dir)
    book.title = info["title"]
    book.author = info["author"]
    if re.match(r"^[a-zA-Z]{2,3}(-[A-Za-z0-9]+)*$", info["lang"]):
        book.language = info["lang"]
    book.chapters = chapterize(blocks, book.options.split_chapters)
